"""
Tracer
--------
This is Milestone 6. Up to now, the only way to see what the four
concurrent agents were doing was to read server logs. The Tracer
turns that into structured, timestamped events streamed to the
client in real time, so concurrent activity becomes something you
can actually SEE, not just infer happened.

Every event carries `t`: seconds elapsed since the call started, so
the frontend can plot everything on one shared timeline regardless of
which agent or process it came from.

This is intentionally a plain custom tracer rather than pulling in
OpenTelemetry/Langfuse — the concept (structured, timestamped,
streamed spans) is the same one those tools formalize, and this
avoids adding a second heavy dependency after the mcp version
conflict. Swapping this for real OTel later is a natural next step,
not a rewrite: the event shape below maps directly onto OTel spans
(agent = span name, t = start time, duration_ms = span duration).
"""

import time


class Tracer:
    def __init__(self, websocket):
        self.websocket = websocket
        self.call_start = time.monotonic()

    def elapsed(self) -> float:
        return round(time.monotonic() - self.call_start, 2)

    async def emit(self, **fields):
        await self.websocket.send_json({
            "type": "trace_event",
            "t": self.elapsed(),
            **fields,
        })