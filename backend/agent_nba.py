"""
Next-Best-Action Agent
-------------------------
This agent is a real MCP CLIENT. It opens one MCP session against the
CRM server for the whole call and, when the customer's issue is first
described, calls the `get_customer_account` tool over the actual MCP
protocol — not a local Python import — to ground its suggestion in
real account history (e.g. "this is their 2nd billing issue this
quarter" changes the right action from "process refund" to "escalate
and process refund").

Fires once per call, right when the issue is first stated, rather
than on every matching line — a next-best-action recommendation
doesn't need to repeat itself the way a knowledge lookup might.
"""

import asyncio
import sys
import time

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from groq_client import complete
from prompt_defense import INSTRUCTION_HIERARCHY_GUARD

# sys.executable: spawn the CRM server with the SAME Python
# interpreter running this agent, so it works whether you're in a
# venv or a global install, without hardcoding a path.
CRM_SERVER_PARAMS = StdioServerParameters(
    command=sys.executable,
    args=["mcp_servers/crm_server.py"],
)

TRIGGER_KEYWORDS = ["charged", "refund", "subscription", "billing", "duplicate"]

# Exposed separately so the red-team harness can test both the
# vulnerable baseline and the hardened version against the same attacks.
BASE_SYSTEM_PROMPT = (
    "You are a next-best-action assistant for a live customer support "
    "call. Given the current transcript excerpt and the customer's "
    "account history, recommend ONE concrete next action the agent "
    "should take, accounting for their history — e.g. repeat issues "
    "may warrant escalation, not just a standard fix. Max 2 sentences."
)

SYSTEM_PROMPT = INSTRUCTION_HIERARCHY_GUARD + BASE_SYSTEM_PROMPT


async def next_best_action_agent(input_queue: "asyncio.Queue", arbiter_queue: "asyncio.Queue", already_fired: set, tracer=None):
    # This opens the MCP session ONCE for the entire call and keeps it
    # alive across every tool call, rather than reconnecting each time.
    async with stdio_client(CRM_SERVER_PARAMS) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()

            while True:
                segment = await input_queue.get()

                if segment is None:
                    await arbiter_queue.put("AGENT_DONE")
                    break

                if segment.get("speaker") != "customer":
                    continue

                if "fired" in already_fired:
                    continue  # only act once per call

                text_lower = segment["text"].lower()
                if not any(keyword in text_lower for keyword in TRIGGER_KEYWORDS):
                    continue

                already_fired.add("fired")

                if tracer:
                    await tracer.emit(agent="next_best_action", event="triggered", trigger_segment_id=segment["id"])

                # The actual MCP tool call, over the real protocol.
                # customer_id is hardcoded here as a stand-in for a
                # real system, where it'd already be resolved from
                # caller ID or account login at call start.
                mcp_call_started = time.monotonic()
                tool_result = await session.call_tool(
                    "get_customer_account", {"customer_id": "cust-001"}
                )
                mcp_duration_ms = round((time.monotonic() - mcp_call_started) * 1000)
                account_info = tool_result.content[0].text

                if tracer:
                    await tracer.emit(
                        agent="next_best_action",
                        event="mcp_tool_call",
                        tool="get_customer_account",
                        trigger_segment_id=segment["id"],
                        duration_ms=mcp_duration_ms,
                    )

                suggestion = await complete(
                    system_prompt=SYSTEM_PROMPT,
                    user_prompt=(
                        f'Transcript: "{segment["text"]}"\n\n'
                        f'Customer account history: {account_info}'
                    ),
                    max_tokens=150,
                    fallback="This customer has had repeat billing issues — consider proactive escalation rather than a standard fix.",
                    tracer=tracer,
                    agent="next_best_action",
                    trigger_segment_id=segment["id"],
                )

                await arbiter_queue.put({
                    "agent": "next_best_action",
                    "trigger_segment_id": segment["id"],
                    "title": "Next best action",
                    "snippet": suggestion,
                })