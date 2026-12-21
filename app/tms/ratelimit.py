"""Per-key token bucket.

The TMS allows 30 requests per rolling 60 s per key and answers 429 + Retry-After beyond
that (observed: the window is rolling, not fixed). A bucket refilling at 25/min with a
burst capacity of 5 can emit at most 5 + 25 = 30 requests in any 60 s window, so it stays
under the limit even in the worst case. A 429 additionally blocks the bucket for
Retry-After seconds (other requests on the same key would hit the same wall).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable

from app.tms.errors import BudgetExceeded

Sleep = Callable[[float], Awaitable[None]]
Monotonic = Callable[[], float]
_EPS = 1e-6  # float slack: never spin on a sub-microsecond wait


class TokenBucket:
    def __init__(
        self,
        rate_per_minute: float = 25.0,
        capacity: int = 5,
        *,
        monotonic: Monotonic = time.monotonic,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        if rate_per_minute <= 0 or capacity < 1:
            raise ValueError("rate and capacity must be positive")
        self.rate = rate_per_minute / 60.0
        self.capacity = float(capacity)
        self.tokens = float(capacity)
        self._monotonic = monotonic
        self._sleep = sleep
        self._updated = monotonic()
        self._blocked_until = 0.0
        self._lock = asyncio.Lock()

    def _refill(self) -> float:
        now = self._monotonic()
        self.tokens = min(self.capacity, self.tokens + (now - self._updated) * self.rate)
        self._updated = now
        return now

    def wait_time(self) -> float:
        """Seconds until a token can be taken (0 = now)."""
        now = self._refill()
        blocked = max(0.0, self._blocked_until - now)
        if self.tokens >= 1.0 - _EPS:
            return blocked if blocked > _EPS else 0.0
        return max(blocked, (1.0 - self.tokens) / self.rate)

    async def acquire(self, deadline: float | None = None) -> float:
        """Take one token, waiting if needed. Returns the seconds waited.

        Raises BudgetExceeded instead of waiting past `deadline` (a monotonic timestamp).
        Waiters are served in arrival order (the lock is held while sleeping).
        """
        waited = 0.0
        async with self._lock:
            while True:
                wait = self.wait_time()
                if wait <= 0:
                    self.tokens = max(0.0, self.tokens - 1.0)
                    return waited
                if deadline is not None and self._monotonic() + wait > deadline:
                    raise BudgetExceeded(f"rate-limit wait {wait:.1f}s exceeds the time budget")
                await self._sleep(wait)
                waited += wait

    def block_for(self, seconds: float) -> None:
        """Called on a 429: nobody on this key sends until Retry-After has passed."""
        now = self._refill()
        self._blocked_until = max(self._blocked_until, now + max(0.0, seconds))
        self.tokens = 0.0
