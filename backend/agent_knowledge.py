"""
Knowledge Retrieval Agent
--------------------------
Milestone 2's core piece: a specialist agent that runs as its own
concurrent asyncio task, independently watching the same live
transcript stream the replayer is producing, and pushing suggestions
to the frontend the moment it notices something relevant.

It does NOT wait to be asked, and it does NOT report to a central
planner — it reacts to the stream on its own. That's what makes this
architecture different from the planner/worker pattern.

Retrieval stays deliberately simple (keyword match against a small
local knowledge base) — this project isn't trying to re-prove RAG,
that's Project 1's job. What's real here is the LLM call: each match
is phrased into a concrete suggestion by a live Groq call, using the
native async client, so it never blocks the event loop or any other
concurrent agent.
"""

import asyncio

from groq_client import complete
from knowledge_base import find_relevant_articles

SYSTEM_PROMPT = (
    "You are a knowledge-retrieval assistant helping a live customer "
    "support agent during an active call. Given a short transcript "
    "excerpt and a matched policy article, write ONE concise, "
    "actionable suggestion (max 2 sentences) the agent could act on "
    "right now. Do not repeat the transcript back. Be direct."
)


async def phrase_suggestion(transcript_excerpt: str, article: dict, tracer=None, trigger_segment_id=None) -> str:
    return await complete(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=(
            f'Transcript: "{transcript_excerpt}"\n\n'
            f'Matched policy: {article["title"]} — {article["snippet"]}'
        ),
        max_tokens=120,
        fallback=article["snippet"],
        tracer=tracer,
        agent="knowledge_retrieval",
        trigger_segment_id=trigger_segment_id,
    )


async def knowledge_retrieval_agent(input_queue: "asyncio.Queue", arbiter_queue: "asyncio.Queue", already_suggested: set, tracer=None):
    """
    Consumes transcript segments from `input_queue` as they arrive
    (pushed by the replayer in app.py) and, whenever a segment matches
    something in the knowledge base, calls Groq to phrase a concrete
    suggestion and hands it to the Arbiter — NOT the websocket
    directly anymore. The Arbiter decides when and whether it actually
    reaches the human.

    `already_suggested` prevents the same article from being pushed
    twice during one call.
    """
    while True:
        segment = await input_queue.get()

        if segment is None:
            # Sentinel value the replayer sends when the call ends.
            # Tell the Arbiter this specialist is done, then exit.
            await arbiter_queue.put("AGENT_DONE")
            break

        matches = find_relevant_articles(segment["text"])

        for article in matches:
            if article["id"] in already_suggested:
                continue
            already_suggested.add(article["id"])

            if tracer:
                await tracer.emit(agent="knowledge_retrieval", event="triggered", trigger_segment_id=segment["id"])

            suggestion_text = await phrase_suggestion(segment["text"], article, tracer=tracer, trigger_segment_id=segment["id"])

            await arbiter_queue.put({
                "agent": "knowledge_retrieval",
                "trigger_segment_id": segment["id"],
                "title": article["title"],
                "snippet": suggestion_text,
            })