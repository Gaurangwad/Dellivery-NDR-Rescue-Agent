"""HTTP hardening: security headers on every response and small in-memory rate limits for the
public (unauthenticated) endpoints. Single-instance, like the bus and the per-AWB lock."""

from __future__ import annotations

import time
from collections import OrderedDict
from collections.abc import Callable

from fastapi import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# The chat link's path is its secret, so it must never leak in a Referer header.
CSP = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
)
BASE_HEADERS = [
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"no-referrer"),
    (b"x-frame-options", b"DENY"),
    (b"content-security-policy", CSP.encode()),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
]
HSTS = (b"strict-transport-security", b"max-age=31536000; includeSubDomains")


class SecurityHeaders:
    """Pure ASGI (not BaseHTTPMiddleware), so server-sent event streams are not buffered."""

    def __init__(self, app: ASGIApp, *, hsts: bool) -> None:
        self.app = app
        self.headers = [*BASE_HEADERS, HSTS] if hsts else BASE_HEADERS

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message.get("headers", [])}
                message.setdefault("headers", [])
                message["headers"] += [(k, v) for k, v in self.headers if k not in present]
            await send(message)

        await self.app(scope, receive, with_headers)


class RateLimiter:
    """Token bucket per key; the least recently used keys are dropped past `max_keys`."""

    def __init__(
        self,
        rate_per_min: float,
        burst: int,
        *,
        max_keys: int = 10_000,
        now: Callable[[], float] = time.monotonic,
    ) -> None:
        self.rate = rate_per_min / 60.0
        self.burst = float(burst)
        self.max_keys = max_keys
        self.now = now
        self.buckets: OrderedDict[str, tuple[float, float]] = OrderedDict()

    def allow(self, key: str) -> bool:
        t = self.now()
        tokens, last = self.buckets.pop(key, (self.burst, t))
        tokens = min(self.burst, tokens + (t - last) * self.rate)
        ok = tokens >= 1.0
        self.buckets[key] = (tokens - 1.0 if ok else tokens, t)
        while len(self.buckets) > self.max_keys:
            self.buckets.popitem(last=False)
        return ok

    def check(self, key: str) -> None:
        if not self.allow(key):
            raise HTTPException(429, "too many messages, please wait a moment", headers={"Retry-After": "10"})


# A person types a few messages a minute; this only stops scripts (and protects the LLM quota).
chat_messages = RateLimiter(rate_per_min=12, burst=6)
webhook_calls = RateLimiter(rate_per_min=120, burst=30)
