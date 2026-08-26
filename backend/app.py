"""
Live Call Replayer
-------------------
Simulates a live call by streaming an already-transcribed conversation
over a WebSocket, paced according to the original segment timestamps.

This is Milestone 1 of the Live Call Copilot project: prove that text
can arrive progressively, like a real conversation, before any agents
are added on top.

Run:
    pip install -r requirements.txt
    uvicorn app:app --reload

Then open http://localhost:8000 in a browser.
"""

import asyncio
import json
from pathlib import Path
from typing import List, Optional

from dotenv import load_dotenv
load_dotenv()  # reads .env in the project root, sets GROQ_API_KEY etc. before anything else imports

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent_knowledge import knowledge_retrieval_agent
from agent_sentiment import sentiment_escalation_agent
from agent_compliance import compliance_agent
from agent_nba import next_best_action_agent
from arbiter import arbiter
from tracer import Tracer
from red_team import run_red_team

app = FastAPI(title="Live Call Replayer")

TRANSCRIPT_PATH = Path(__file__).parent / "sample_transcript.json"


class Segment(BaseModel):
    id: int
    start: float
    end: float
    text: str
    speaker: Optional[str] = None


def load_transcript() -> List[Segment]:
    with open(TRANSCRIPT_PATH, "r") as f:
        raw = json.load(f)
    return [Segment(**seg) for seg in raw["segments"]]


@app.websocket("/ws/call")
async def stream_call(websocket: WebSocket):
    """
    Streams transcript segments to the client, sleeping between each
    one so the gap matches the real gap between when those words were
    originally spoken. A `speed` query param lets you fast-forward
    during development (e.g. ws://localhost:8000/ws/call?speed=4).
    """
    await websocket.accept()
    speed = float(websocket.query_params.get("speed", 1.0))

    # Each specialist agent gets its OWN input queue (see note below),
    # but they all now share ONE arbiter_queue to hand their finished
    # suggestions to. Nobody writes to the websocket directly anymore
    # except the Arbiter.
    knowledge_queue: asyncio.Queue = asyncio.Queue()
    sentiment_queue: asyncio.Queue = asyncio.Queue()
    compliance_queue: asyncio.Queue = asyncio.Queue()
    nba_queue: asyncio.Queue = asyncio.Queue()
    agent_queues = [knowledge_queue, sentiment_queue, compliance_queue, nba_queue]

    arbiter_queue: asyncio.Queue = asyncio.Queue()

    tracer = Tracer(websocket)

    specialist_tasks = [
        asyncio.create_task(
            knowledge_retrieval_agent(knowledge_queue, arbiter_queue, set(), tracer=tracer)
        ),
        asyncio.create_task(
            sentiment_escalation_agent(sentiment_queue, arbiter_queue, set(), tracer=tracer)
        ),
        asyncio.create_task(
            compliance_agent(compliance_queue, arbiter_queue, set(), tracer=tracer)
        ),
        asyncio.create_task(
            next_best_action_agent(nba_queue, arbiter_queue, set(), tracer=tracer)
        ),
    ]

    arbiter_task = asyncio.create_task(
        arbiter(arbiter_queue, websocket, num_agents=len(specialist_tasks), tracer=tracer)
    )

    try:
        segments = load_transcript()
        previous_start = 0.0

        await websocket.send_json({
            "type": "call_start",
            "total_segments": len(segments),
        })

        for segment in segments:
            wait_time = max(0.0, (segment.start - previous_start) / speed)
            await asyncio.sleep(wait_time)
            previous_start = segment.start

            chunk = {
                "type": "transcript_chunk",
                "id": segment.id,
                "start": segment.start,
                "end": segment.end,
                "speaker": segment.speaker,
                "text": segment.text,
                "t": tracer.elapsed(),
            }

            await websocket.send_json(chunk)
            # Broadcast to every specialist. None of them block the
            # replayer or each other — this is just three fast
            # queue inserts.
            for agent_queue in agent_queues:
                agent_queue.put_nowait(chunk)

        # Sentinel tells every specialist the call is over. Each one
        # will report "AGENT_DONE" to the Arbiter and exit.
        for agent_queue in agent_queues:
            agent_queue.put_nowait(None)
        await asyncio.gather(*specialist_tasks)

        # The Arbiter keeps running a little longer than the
        # specialists — it needs to flush any suggestions still
        # sitting in its debounce buffer before it's safe to say the
        # call is truly finished.
        await arbiter_task

        await websocket.send_json({"type": "call_end"})

    except WebSocketDisconnect:
        print("Client disconnected before call finished")
        for task in specialist_tasks:
            task.cancel()
        arbiter_task.cancel()


# Serve the minimal frontend from /static at the root path
@app.websocket("/ws/redteam")
async def stream_red_team(websocket: WebSocket):
    """
    Streams a live red-team run to the browser, one event at a time,
    using the exact same run_red_team() generator the CLI script uses.
    This is a completely separate session from /ws/call — it doesn't
    touch the replayer, the specialists, or the Arbiter at all.
    """
    await websocket.accept()
    try:
        async for event in run_red_team():
            await websocket.send_json(event)
        await websocket.close()
    except WebSocketDisconnect:
        print("Client disconnected during red-team run")


app.mount(
    "/",
    StaticFiles(directory=Path(__file__).parent / "static", html=True),
    name="static",
)