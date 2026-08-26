"""
Shared Groq client + completion helper, used by all specialist agents.
Centralizing this in one place means each agent file only needs to
define its own trigger logic and prompt, not its own client setup.
"""

import os
import time

from groq import AsyncGroq

GROQ_MODEL = "openai/gpt-oss-20b"

_api_key = os.environ.get("GROQ_API_KEY")
client = AsyncGroq(api_key=_api_key) if _api_key else None

print(f"[groq_client] GROQ_API_KEY detected: {_api_key is not None}")
if _api_key:
    print(f"[groq_client] Key starts with: {_api_key[:6]}...")


async def complete(
    system_prompt: str,
    user_prompt: str,
    max_tokens: int = 250,
    temperature: float = 0.3,
    fallback: str = "",
    tracer=None,
    agent: str = None,
    trigger_segment_id=None,
) -> str:
    """
    Calls Groq if a key is configured; otherwise returns `fallback` so
    every agent stays testable without credentials.

    If a `tracer` is passed, this emits one "llm_call" trace event per
    call with its duration and whether it hit the real model or the
    fallback path — this is what makes every specialist's latency
    visible on the timeline, without instrumenting each agent file
    individually.
    """
    call_started = time.monotonic()

    if client is None:
        result = fallback
        used_fallback = True
    else:
        response = await client.chat.completions.create(
            model=GROQ_MODEL,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            max_completion_tokens=max_tokens,
            temperature=temperature,
            reasoning_effort="low",
        )
        content = (response.choices[0].message.content or "").strip()
        result = content if content else fallback
        used_fallback = not content

    duration_ms = round((time.monotonic() - call_started) * 1000)

    if tracer is not None:
        await tracer.emit(
            agent=agent,
            event="llm_call",
            trigger_segment_id=trigger_segment_id,
            duration_ms=duration_ms,
            used_fallback=used_fallback,
        )

    return result