from __future__ import annotations

import random

import httpx
import pytest

from app.tms.client import CallRecord, TmsClient
from app.tms.errors import BudgetExceeded, TmsAmbiguous, TmsHttpError, TmsUnavailable
from app.tms.fake import FakeTMS
from app.tms.ratelimit import TokenBucket
from tests.conftest import VirtualTime, make_client

# ---------------------------------------------------------------- token bucket


async def test_bucket_never_exceeds_30_in_any_rolling_minute(vt: VirtualTime) -> None:
    bucket = TokenBucket(25, 5, monotonic=vt.monotonic, sleep=vt.sleep)
    sent: list[float] = []
    for _ in range(200):
        await bucket.acquire()
        sent.append(vt.t)
    for i, start in enumerate(sent):
        in_window = sum(1 for t in sent[i:] if t < start + 60)
        assert in_window <= 30, f"{in_window} requests in a 60 s window starting at {start}"
    # and it sustains ~25/min
    assert 25 * (sent[-1] - sent[0]) / 60 >= 190


async def test_bucket_block_for_retry_after(vt: VirtualTime) -> None:
    bucket = TokenBucket(25, 5, monotonic=vt.monotonic, sleep=vt.sleep)
    bucket.block_for(37)
    start = vt.t
    await bucket.acquire()
    assert vt.t - start >= 37


async def test_bucket_raises_instead_of_waiting_past_deadline(vt: VirtualTime) -> None:
    bucket = TokenBucket(25, 1, monotonic=vt.monotonic, sleep=vt.sleep)
    await bucket.acquire()
    with pytest.raises(BudgetExceeded):
        await bucket.acquire(deadline=vt.t + 0.5)


# ---------------------------------------------------------------- retries


def scripted(responses: list[httpx.Response | Exception]) -> tuple[httpx.MockTransport, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    return httpx.MockTransport(handler), seen


def client_with(transport: httpx.MockTransport, vt: VirtualTime, **kw: object) -> TmsClient:
    return TmsClient(
        "k",
        base_url="https://tms.test",
        transport=transport,
        sleep=vt.sleep,
        monotonic=vt.monotonic,
        rng=random.Random(0),
        **kw,
    )  # type: ignore[arg-type]


async def test_retries_5xx_and_timeouts_then_succeeds(vt: VirtualTime) -> None:
    t, seen = scripted(
        [
            httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}}),
            httpx.ReadTimeout("slow"),
            httpx.Response(200, json={"ok": True}),
        ]
    )
    c = client_with(t, vt)
    assert await c.request("GET", "/v1/shipments/X") == {"ok": True}
    assert len(seen) == 3


async def test_429_honours_retry_after(vt: VirtualTime) -> None:
    t, seen = scripted(
        [
            httpx.Response(
                429, headers={"Retry-After": "37"}, json={"error": {"code": "RATE_LIMITED", "message": "x"}}
            ),
            httpx.Response(200, json={"ok": 1}),
        ]
    )
    c = client_with(t, vt)
    start = vt.t
    await c.request("GET", "/v1/ndr", budget_s=120)
    assert vt.t - start >= 37
    assert len(seen) == 2


async def test_429_longer_than_budget_raises_budget_exceeded(vt: VirtualTime) -> None:
    t, _ = scripted([httpx.Response(429, headers={"Retry-After": "60"}, json={})])
    c = client_with(t, vt)
    with pytest.raises(BudgetExceeded):
        await c.request("GET", "/v1/ndr", budget_s=25)


async def test_4xx_is_never_retried(vt: VirtualTime) -> None:
    t, seen = scripted(
        [httpx.Response(422, json={"error": {"code": "BAD_DATE", "message": "date must be between"}})]
    )
    c = client_with(t, vt)
    with pytest.raises(TmsHttpError) as exc:
        await c.request("POST", "/v1/shipments/X/reattempt", json={})
    assert exc.value.code == "BAD_DATE" and exc.value.status == 422
    assert len(seen) == 1


async def test_write_mode_raises_ambiguous_without_retrying(vt: VirtualTime) -> None:
    t, seen = scripted(
        [httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}})]
    )
    c = client_with(t, vt)
    with pytest.raises(TmsAmbiguous):
        await c.request("POST", "/v1/shipments/X/rto", json={}, retry_ambiguous=False)
    assert len(seen) == 1


async def test_gives_up_after_max_attempts(vt: VirtualTime) -> None:
    t, seen = scripted([httpx.Response(503, json={}) for _ in range(10)])
    c = client_with(t, vt, max_attempts=4)
    with pytest.raises(TmsUnavailable) as exc:
        await c.request("GET", "/v1/ndr", budget_s=1000)
    assert exc.value.ambiguous
    assert len(seen) == 4


async def test_backoff_is_full_jitter_and_capped(vt: VirtualTime) -> None:
    c = client_with(scripted([])[0], vt)
    for attempt in range(1, 12):
        d = c.backoff(attempt)
        assert 0 <= d <= min(8.0, 0.5 * 2 ** (attempt - 1))


async def test_total_budget_bounds_retries(vt: VirtualTime) -> None:
    t, _ = scripted([httpx.Response(500, json={}) for _ in range(100)])
    c = client_with(t, vt, max_attempts=100)
    start = vt.t
    with pytest.raises(TmsUnavailable):
        await c.request("GET", "/v1/ndr", budget_s=25)
    assert vt.t - start <= 25


async def test_observer_sees_every_attempt_without_the_key(vt: VirtualTime) -> None:
    records: list[CallRecord] = []

    async def obs(r: CallRecord) -> None:
        records.append(r)

    t, _ = scripted([httpx.Response(500, json={}), httpx.Response(200, json={})])
    c = client_with(t, vt, observer=obs)
    await c.request("GET", "/v1/ndr")
    assert [r.status for r in records] == [500, 200]
    assert [r.attempt for r in records] == [1, 2]
    assert all("k" != r.tenant_fp and len(r.tenant_fp) == 12 for r in records)


# ---------------------------------------------------------------- pagination & per-key


async def test_pagination_follows_next_page_until_null(fake: FakeTMS, vt: VirtualTime) -> None:
    for _ in range(123):
        fake.add_shipment()
    c = make_client(fake, vt)
    got = [n async for n in c.iter_ndrs(per_page=200)]  # server caps at 50
    assert len(got) == 123
    assert len({n["awb"] for n in got}) == 123
    assert sum(1 for m, p in fake.requests if p == "/v1/ndr") == 3


async def test_pagination_survives_flaky_pages(vt: VirtualTime) -> None:
    fake = FakeTMS(seed=3, p_500=0.3)
    for _ in range(120):
        fake.add_shipment()
    c = make_client(fake, vt)
    got = [n async for n in c.iter_ndrs(budget_s=600)]
    assert len(got) == 120


async def test_get_ndr_finds_closed_after_reattempt(fake: FakeTMS, vt: VirtualTime) -> None:
    shp = fake.add_shipment()
    shp.closed = True
    c = make_client(fake, vt)
    ndr = await c.get_ndr(shp.awb)
    assert ndr is not None and ndr["awb"] == shp.awb


async def test_each_key_gets_its_own_bucket(fake: FakeTMS, vt: VirtualTime) -> None:
    a = make_client(fake, vt, key="key-a", bucket_capacity=1)
    b = make_client(fake, vt, key="key-b", bucket_capacity=1)
    shp = fake.add_shipment()
    start = vt.t
    await a.get_shipment(shp.awb)
    await b.get_shipment(shp.awb)  # would wait ~2.4 s if buckets were shared
    assert vt.t == start
    assert a.bucket is not b.bucket
