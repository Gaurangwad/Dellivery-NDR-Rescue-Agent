"""In-process pub/sub for live updates (SSE to the chat page and the console).

Messages carry ids only, never content: a subscriber re-reads what changed through the normal
API, so masking and access rules live in one place. Single process only; with more than one
instance this would move to Postgres LISTEN/NOTIFY or Redis (see ADR-020).
"""

from __future__ import annotations

import asyncio
import contextlib
from collections import defaultdict
from collections.abc import AsyncIterator
from typing import Any

CONSOLE = "console"


def conv_topic(conversation_id: str) -> str:
    return f"conv:{conversation_id}"


class Bus:
    def __init__(self, maxsize: int = 100) -> None:
        self._subs: dict[str, set[asyncio.Queue[dict[str, Any]]]] = defaultdict(set)
        self._maxsize = maxsize

    def publish(self, topic: str, data: dict[str, Any]) -> None:
        for q in list(self._subs.get(topic, ())):
            with contextlib.suppress(asyncio.QueueFull):  # a stuck client just misses a nudge
                q.put_nowait(data)

    def conversation_changed(self, conversation_id: str, kind: str = "updated") -> None:
        data = {"type": f"conversation.{kind}", "id": conversation_id}
        self.publish(conv_topic(conversation_id), data)
        self.publish(CONSOLE, data)

    @contextlib.asynccontextmanager
    async def subscribe(self, topic: str) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(self._maxsize)
        self._subs[topic].add(q)
        try:
            yield q
        finally:
            self._subs[topic].discard(q)
            if not self._subs[topic]:
                del self._subs[topic]

    def subscribers(self, topic: str) -> int:
        return len(self._subs.get(topic, ()))
