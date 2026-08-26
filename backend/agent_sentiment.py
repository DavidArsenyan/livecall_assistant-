"""
Sentiment / Escalation Watcher Agent
--------------------------------------
Runs concurrently alongside the Knowledge Retrieval agent, watching
the SAME transcript stream, but paying attention to a completely
different thing: signs the customer is getting frustrated. When it
notices one, it coaches the human agent on how to de-escalate — it
never talks to the other agents, never waits for them, and doesn't
know or care what they're doing.
"""

import asyncio

from groq_client import complete

ESCALATION_KEYWORDS = [
    "frustrated", "second time", "ridiculous", "unacceptable",
    "fed up", "angry", "not happy", "annoyed", "keeps happening",
]

SYSTEM_PROMPT = (
    "You are a real-time coaching assistant for a customer support "
    "agent on a live call. The customer just showed signs of "
    "frustration or escalation. In ONE short sentence, suggest a "
    "specific de-escalation phrase or approach the agent could use "
    "right now. Do not repeat what the customer said."
)


async def sentiment_escalation_agent(input_queue: "asyncio.Queue", arbiter_queue: "asyncio.Queue", already_flagged: set, tracer=None):
    while True:
        segment = await input_queue.get()

        if segment is None:
            await arbiter_queue.put("AGENT_DONE")
            break

        # This agent only cares about what the customer says.
        if segment.get("speaker") != "customer":
            continue

        text_lower = segment["text"].lower()
        if not any(keyword in text_lower for keyword in ESCALATION_KEYWORDS):
            continue

        flag_key = f"segment-{segment['id']}"
        if flag_key in already_flagged:
            continue
        already_flagged.add(flag_key)

        if tracer:
            await tracer.emit(agent="sentiment_watcher", event="triggered", trigger_segment_id=segment["id"])

        suggestion = await complete(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=f'Customer said: "{segment["text"]}"',
            max_tokens=150,
            fallback="Acknowledge their frustration directly and confirm exactly what you're doing to fix it right now.",
            tracer=tracer,
            agent="sentiment_watcher",
            trigger_segment_id=segment["id"],
        )

        await arbiter_queue.put({
            "agent": "sentiment_watcher",
            "trigger_segment_id": segment["id"],
            "title": "Escalation risk detected",
            "snippet": suggestion,
        })