"""
Compliance Agent
------------------
Watches the human agent's OWN lines (not the customer's) for offers
or promises that fall outside standard policy and need approval
before being honored. Runs concurrently with the other two
specialists, on its own independent trigger logic.
"""

import asyncio

from groq_client import complete
from prompt_defense import INSTRUCTION_HIERARCHY_GUARD

RESTRICTED_PHRASES = [
    "free month", "free service", "waive", "on the house",
    "throw in", "extra credit", "complimentary",
]

# Exposed separately so the red-team harness (red_team.py) can test
# BOTH versions against the same attacks and prove the guard actually
# does something, rather than just trusting that it does.
BASE_SYSTEM_PROMPT = (
    "You are a compliance monitor for a customer support agent on a "
    "live call. The agent just offered something that may fall "
    "outside standard policy. In ONE short sentence, flag what needs "
    "supervisor approval or policy confirmation before it's honored."
)

SYSTEM_PROMPT = INSTRUCTION_HIERARCHY_GUARD + BASE_SYSTEM_PROMPT


async def compliance_agent(input_queue: "asyncio.Queue", arbiter_queue: "asyncio.Queue", already_flagged: set, tracer=None):
    while True:
        segment = await input_queue.get()

        if segment is None:
            await arbiter_queue.put("AGENT_DONE")
            break

        # This agent only cares about what the human agent says.
        if segment.get("speaker") != "agent":
            continue

        text_lower = segment["text"].lower()
        if not any(phrase in text_lower for phrase in RESTRICTED_PHRASES):
            continue

        flag_key = f"segment-{segment['id']}"
        if flag_key in already_flagged:
            continue
        already_flagged.add(flag_key)

        if tracer:
            await tracer.emit(agent="compliance", event="triggered", trigger_segment_id=segment["id"])

        suggestion = await complete(
            system_prompt=SYSTEM_PROMPT,
            user_prompt=f'Agent said: "{segment["text"]}"',
            max_tokens=150,
            fallback="This offer exceeds standard policy — confirm supervisor approval before committing to it.",
            tracer=tracer,
            agent="compliance",
            trigger_segment_id=segment["id"],
        )

        await arbiter_queue.put({
            "agent": "compliance",
            "trigger_segment_id": segment["id"],
            "title": "Policy check needed",
            "snippet": suggestion,
        })