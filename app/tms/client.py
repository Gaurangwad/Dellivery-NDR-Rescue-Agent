"""Async TMS client: one instance (and one token bucket) per API key.

Behaviour is taken from docs/tms_observed.md, not the docs page:
- retry 429 (honour Retry-After, seconds), 5xx, timeouts and transport errors;
- never retry other 4xx (deterministic business errors);
- exponential backoff with full jitter, capped by attempts *and* an overall time budget;
- pagination follows `next_page` until null (per_page is capped at 50 server-side);
- writes are single-attempt here (`retry_ambiguous=False`): an ambiguous failure is raised
  so the outbox executor can reconcile before deciding to resend (app/tms/writes.py).
"""

from __future__ import annotations

import asyncio
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx

from app.config import get_settings
from app.crypto import fingerprint
from app.tms.errors import BudgetExceeded, TmsAmbiguous, TmsHttpError, TmsUnavailable
from app.tms.ratelimit import Monotonic, Sleep, TokenBucket


@dataclass
class CallRecord:
    """One HTTP attempt, for the tms_calls table and the timeline. Holds no PII or keys."""

    tenant_fp: str
    method: str
    path: str
    attempt: int
    status: int | None
    error: str | None
    latency_ms: int
    idem_key: str | None
    retry_in_s: float | None = None
    ctx: dict[str, Any] = field(default_factory=dict)


Observer = Callable[[CallRecord], Awaitable[None]]


class TmsClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_per_minute: float | None = None,
        bucket_capacity: int | None = None,
        request_timeout_s: float | None = None,
        max_attempts: int | None = None,
        default_budget_s: float | None = None,
        sleep: Sleep = asyncio.sleep,
        monotonic: Monotonic = time.monotonic,
        rng: random.Random | None = None,
        observer: Observer | None = None,
        backoff_base_s: float = 0.5,
        backoff_cap_s: float = 8.0,
    ) -> None:
        s = get_settings()
        self.api_key = api_key
        self.tenant_fp = fingerprint(api_key)
        self.base_url = (base_url or s.tms_base_url).rstrip("/")
        self.request_timeout_s = request_timeout_s or s.tms_request_timeout_s
        self.max_attempts = max_attempts or s.tms_max_attempts
        self.default_budget_s = default_budget_s or s.tms_write_budget_s
        self.bucket = TokenBucket(
            rate_per_minute or s.tms_rate_per_minute,
            bucket_capacity or s.tms_bucket_capacity,
            monotonic=monotonic,
            sleep=sleep,
        )
        self._sleep = sleep
        self._monotonic = monotonic
        self._rng = rng or random.Random()
        self.observer = observer
        self.backoff_base_s = backoff_base_s
        self.backoff_cap_s = backoff_cap_s
        self._http = httpx.AsyncClient(
            base_url=self.base_url,
            transport=transport,
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "ndr-rescue/0.1"},
            timeout=self.request_timeout_s,
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    # ------------------------------------------------------------------ core

    def monotonic(self) -> float:
        """The client's clock; anything that budgets time around this client must use it."""
        return self._monotonic()

    async def sleep(self, seconds: float) -> None:
        await self._sleep(seconds)

    def backoff(self, attempt: int) -> float:
        """Full jitter: uniform(0, min(cap, base * 2**(attempt-1)))."""
        return self._rng.uniform(0, min(self.backoff_cap_s, self.backoff_base_s * 2 ** (attempt - 1)))

    async def _observe(self, rec: CallRecord) -> None:
        if self.observer is not None:
            try:
                await self.observer(rec)
            except Exception:  # observability must never break the call path
                pass

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, Any] | None = None,
        idem_key: str | None = None,
        deadline: float | None = None,
        budget_s: float | None = None,
        max_attempts: int | None = None,
        retry_ambiguous: bool = True,
        ctx: dict[str, Any] | None = None,
    ) -> Any:
        """Send a request; return the decoded JSON body of a 2xx.

        Raises TmsHttpError (4xx), TmsAmbiguous (5xx/timeout when retry_ambiguous=False),
        TmsUnavailable/BudgetExceeded when attempts or time run out.
        """
        if deadline is None:
            deadline = self._monotonic() + (budget_s if budget_s is not None else self.default_budget_s)
        attempts_allowed = max_attempts or self.max_attempts
        headers = {"Idempotency-Key": idem_key} if idem_key else {}
        ambiguous_seen = False
        last_detail = "no attempt made"
        attempt = 0
        while attempt < attempts_allowed:
            attempt += 1
            await self.bucket.acquire(deadline)
            remaining = deadline - self._monotonic()
            if remaining <= 0:
                raise BudgetExceeded(f"budget spent before attempt {attempt}", ambiguous=ambiguous_seen)
            started = self._monotonic()
            status: int | None = None
            error: str | None = None
            resp: httpx.Response | None = None
            try:
                resp = await self._http.request(
                    method,
                    path,
                    json=json,
                    params=params,
                    headers=headers,
                    timeout=min(self.request_timeout_s, remaining),
                )
                status = resp.status_code
            except httpx.TimeoutException as exc:
                error = f"timeout: {type(exc).__name__}"
            except httpx.TransportError as exc:
                error = f"transport: {type(exc).__name__}"
            latency_ms = int((self._monotonic() - started) * 1000)

            # ---- success
            if resp is not None and 200 <= resp.status_code < 300:
                await self._observe(
                    CallRecord(
                        self.tenant_fp,
                        method,
                        path,
                        attempt,
                        status,
                        None,
                        latency_ms,
                        idem_key,
                        ctx=ctx or {},
                    )
                )
                try:
                    return resp.json()
                except ValueError:
                    return resp.text

            # ---- 429: not applied; wait Retry-After (shared by everyone on this key)
            if resp is not None and resp.status_code == 429:
                retry_after = _retry_after(resp)
                self.bucket.block_for(retry_after)
                await self._observe(
                    CallRecord(
                        self.tenant_fp,
                        method,
                        path,
                        attempt,
                        429,
                        "RATE_LIMITED",
                        latency_ms,
                        idem_key,
                        retry_after,
                        ctx or {},
                    )
                )
                last_detail = "429 rate limited"
                attempt -= 1  # a 429 is not a failed attempt; the budget still bounds it
                if self._monotonic() + retry_after > deadline:
                    raise BudgetExceeded(
                        f"Retry-After {retry_after:.0f}s exceeds the time budget", ambiguous=ambiguous_seen
                    )
                continue

            # ---- other 4xx: deterministic, never retried
            if resp is not None and 400 <= resp.status_code < 500:
                code, message, body = _error_parts(resp)
                await self._observe(
                    CallRecord(
                        self.tenant_fp,
                        method,
                        path,
                        attempt,
                        status,
                        code,
                        latency_ms,
                        idem_key,
                        ctx=ctx or {},
                    )
                )
                raise TmsHttpError(resp.status_code, code, message, body)

            # ---- 5xx / timeout / transport: ambiguous for writes
            if resp is not None:
                code, message, _ = _error_parts(resp)
                error = f"{resp.status_code} {code}"
                last_detail = f"{resp.status_code} {code}: {message}"
            else:
                last_detail = error or "unknown transport failure"
            ambiguous_seen = True
            delay = self.backoff(attempt) if attempt < attempts_allowed else None
            await self._observe(
                CallRecord(
                    self.tenant_fp,
                    method,
                    path,
                    attempt,
                    status,
                    error,
                    latency_ms,
                    idem_key,
                    delay,
                    ctx or {},
                )
            )
            if not retry_ambiguous:
                raise TmsAmbiguous(last_detail, status)
            if delay is None:
                break
            if self._monotonic() + delay >= deadline:
                raise BudgetExceeded(
                    f"backoff {delay:.1f}s exceeds the time budget ({last_detail})", ambiguous=True
                )
            await self._sleep(delay)
        raise TmsUnavailable(
            f"gave up after {attempts_allowed} attempts ({last_detail})", ambiguous=ambiguous_seen
        )

    # ------------------------------------------------------------------ reads

    async def iter_ndrs(
        self, status: str = "open", per_page: int = 50, **kw: Any
    ) -> AsyncIterator[dict[str, Any]]:
        """Yield every NDR, following next_page until it is null. Never assumes a page count."""
        page: int | None = 1
        seen_pages: set[int] = set()
        while page is not None:
            if page in seen_pages:  # defensive: a server that loops would otherwise spin forever
                break
            seen_pages.add(page)
            body = await self.request(
                "GET", "/v1/ndr", params={"status": status, "page": page, "per_page": per_page}, **kw
            )
            for item in body.get("data", []):
                yield item
            nxt = body.get("next_page")
            page = int(nxt) if nxt is not None else None

    async def get_ndr(self, awb: str, **kw: Any) -> dict[str, Any] | None:
        """The NDR for one AWB, open or closed (an NDR moves to closed once re-attempted)."""
        for status in ("open", "closed"):
            body = await self.request("GET", "/v1/ndr", params={"status": status, "awb": awb}, **kw)
            data = body.get("data") or []
            if data:
                return dict(data[0])
        return None

    async def get_shipment(self, awb: str, **kw: Any) -> dict[str, Any]:
        return dict(await self.request("GET", f"/v1/shipments/{awb}", **kw))

    async def pincode(self, pincode: str, **kw: Any) -> dict[str, Any]:
        return dict(await self.request("GET", f"/v1/pincodes/{pincode}", **kw))

    async def register_webhook(self, url: str, **kw: Any) -> Any:
        return await self.request("POST", "/v1/webhooks", json={"url": url}, **kw)

    async def create_sandbox_ndr(
        self, reason_code: str, language: str, customer_name: str, **kw: Any
    ) -> dict[str, Any]:
        body = {"reason_code": reason_code, "language": language, "customer_name": customer_name}
        return dict(await self.request("POST", "/v1/sandbox/ndr", json=body, **kw))


def _retry_after(resp: httpx.Response) -> float:
    raw = resp.headers.get("Retry-After", "")
    try:
        return max(0.0, float(raw))
    except ValueError:
        return 5.0


def _error_parts(resp: httpx.Response) -> tuple[str, str, Any]:
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP_{resp.status_code}", resp.text[:200], resp.text[:200]
    err = body.get("error") if isinstance(body, dict) else None
    if isinstance(err, dict):
        return str(err.get("code", f"HTTP_{resp.status_code}")), str(err.get("message", "")), body
    return f"HTTP_{resp.status_code}", str(body)[:200], body


# ---------------------------------------------------------------------- registry

TransportFactory = Callable[[str], httpx.AsyncBaseTransport | None]

_clients: dict[str, TmsClient] = {}
_transport_factory: TransportFactory | None = None
_default_observer: Observer | None = None


def set_transport_factory(factory: TransportFactory | None) -> None:
    """Tests route every key to a fake TMS by installing a transport factory."""
    global _transport_factory
    _transport_factory = factory
    _clients.clear()


def set_default_observer(observer: Observer | None) -> None:
    global _default_observer
    _default_observer = observer
    for c in _clients.values():
        c.observer = observer


def get_client(api_key: str) -> TmsClient:
    """One client (and one token bucket) per API key, reused across requests."""
    fp = fingerprint(api_key)
    client = _clients.get(fp)
    if client is None:
        transport = _transport_factory(api_key) if _transport_factory else None
        client = TmsClient(api_key, transport=transport, observer=_default_observer)
        _clients[fp] = client
    return client


async def close_all() -> None:
    for c in list(_clients.values()):
        await c.aclose()
    _clients.clear()
