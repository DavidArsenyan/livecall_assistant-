"""
Arbiter Agent
---------------
This is Milestone 4. Up to now, all three specialists wrote straight
to the websocket, so when two of them fired on the same moment (like
Knowledge + Sentiment both reacting to "second time this has
happened"), the human got both, unfiltered, at once.

The Arbiter sits between the specialists and the human. Specialists
now write to a shared `arbiter_queue` instead of the websocket
directly. The Arbiter:

  1. Collects suggestions that arrive close together in time (a short
     debounce window) into one batch, instead of reacting to each
     individually.
  2. Dedupes exact repeats within a batch.
  3. Prioritizes by urgency: compliance > sentiment > knowledge.
  4. Sends the batch to the human one at a time with a small pacing
     delay, instead of flooding the UI all at once.

This is fusion, not delegation — the Arbiter never tells a specialist
what to do (that would be the planner/worker pattern). It only
decides what of what already happened is worth surfacing, and how.
"""

import asyncio

# Lower number = higher priority = shown first when several suggestions
# land in the same window.
AGENT_PRIORITY = {
    "compliance": 0,
    "next_best_action": 1,
    "sentiment_watcher": 2,
    "knowledge_retrieval": 3,
}

DEBOUNCE_SECONDS = 1.0   # how long to wait for more suggestions before flushing a batch
PACING_SECONDS = 0.4     # delay between sending each item within a flushed batch


def _dedupe(items: list[dict]) -> list[dict]:
    """Drops exact repeat titles within the same batch, keeping the
    first (which, after sorting, is already the highest-priority one)."""
    seen_titles = set()
    deduped = []
    for item in items:
        if item["title"] in seen_titles:
            continue
        seen_titles.add(item["title"])
        deduped.append(item)
    return deduped


async def _flush(batch: list[dict], websocket, tracer=None):
    if not batch:
        return

    batch.sort(key=lambda item: AGENT_PRIORITY.get(item["agent"], 99))
    batch = _dedupe(batch)

    for i, item in enumerate(batch):
        await websocket.send_json({**item, "type": "agent_suggestion"})
        if tracer:
            await tracer.emit(
                agent=item["agent"],
                event="delivered",
                trigger_segment_id=item.get("trigger_segment_id"),
                title=item["title"],
            )
        if i < len(batch) - 1:
            await asyncio.sleep(PACING_SECONDS)


async def arbiter(arbiter_queue: "asyncio.Queue", websocket, num_agents: int, tracer=None):
    """
    Consumes suggestions from all specialists via one shared queue.
    Each specialist sends the string "AGENT_DONE" when it finishes
    processing the call, so the Arbiter knows when everyone's
    finished and it's safe to flush the final batch and exit.
    """
    finished_agents = 0
    buffer: list[dict] = []

    while finished_agents < num_agents:
        try:
            item = await asyncio.wait_for(arbiter_queue.get(), timeout=DEBOUNCE_SECONDS)
        except asyncio.TimeoutError:
            # Quiet period passed with nothing new arriving — flush
            # whatever's been collected so far.
            await _flush(buffer, websocket, tracer=tracer)
            buffer = []
            continue

        if item == "AGENT_DONE":
            finished_agents += 1
            continue

        buffer.append(item)

    # One last flush in case the final specialist's item arrived right
    # as the others were finishing, before the loop condition caught it.
    await _flush(buffer, websocket, tracer=tracer)