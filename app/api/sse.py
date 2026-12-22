"""Server-sent events: forward bus nudges to the browser, with keep-alives."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator

from fastapi import Request
from fastapi.responses import StreamingResponse

from app.bus import Bus

KEEPALIVE_S = 15.0


def stream(request: Request, bus: Bus, topic: str) -> StreamingResponse:
    async def events() -> AsyncIterator[str]:
        async with bus.subscribe(topic) as q:
            yield "event: ready\ndata: {}\n\n"
            while True:
                if await request.is_disconnected():
                    return
                try:
                    data = await asyncio.wait_for(q.get(), KEEPALIVE_S)
                except TimeoutError:
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(data)}\n\n"

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
