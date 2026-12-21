from __future__ import annotations

import asyncio
import datetime as dt

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.models import Event, Outbox, OutboxStatus
from app.tms.fake import FakeTMS
from app.tms.writes import WriteExecutor, make_idem_key, mask_payload, state_shows
from tests.conftest import VirtualTime, make_client

TOMORROW = (clock.today_ist() + dt.timedelta(days=1)).isoformat()


def reattempt(date: str = "", slot: str = "evening") -> dict[str, str]:
    return {"date": date or (clock.today_ist() + dt.timedelta(days=1)).isoformat(), "slot": slot}


async def test_happy_path_confirms_from_response(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    res = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt())
    assert res.ok and res.confirmed_by == "response"
    assert fake.applied[(shp.awb, "reattempt")] == 1
    async with sm() as s:
        row = (await s.execute(select(Outbox))).scalar_one()
        assert row.status == OutboxStatus.CONFIRMED and row.attempts == 1
        types = [e.type for e in (await s.execute(select(Event).order_by(Event.id))).scalars()]
    assert types == ["tms.write.queued", "tms.write.confirmed"]


async def test_same_intent_twice_sends_once(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    first = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt())
    second = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt())
    assert first.ok and second.ok and second.already
    assert first.idem_key == second.idem_key
    assert fake.applied[(shp.awb, "reattempt")] == 1
    assert sum(1 for m, p in fake.requests if m == "POST") == 1


async def test_lost_response_is_reconciled_not_resent(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    # The write is applied, then the response is lost; the fake ignores Idempotency-Key, so a
    # blind resend WOULD double-book. Reconcile must catch it.
    fake = FakeTMS(seed=0, p_lost=1.0, honour_idempotency=False)
    shp = fake.add_shipment()
    client = make_client(fake, vt)
    ex = WriteExecutor(sm, client, monotonic=vt.monotonic)
    fake.p_lost = 1.0
    res = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt())
    assert res.ok and res.confirmed_by == "reconcile"
    assert fake.applied[(shp.awb, "reattempt")] == 1
    assert fake.count(shp.awb, "REATTEMPT_SCHEDULED") == 1


async def test_500_before_apply_is_resent_with_same_key(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    keys: list[str | None] = []
    fake = FakeTMS(seed=0)
    shp = fake.add_shipment()
    inner = fake.handler
    calls = {"n": 0}

    async def flaky(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            keys.append(request.headers.get("Idempotency-Key"))
            calls["n"] += 1
            if calls["n"] == 1:
                return httpx.Response(
                    500, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
                )
        return await inner(request)

    fake.handler = flaky  # type: ignore[method-assign]
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    res = await ex.execute(awb=shp.awb, action="rto", payload={"reason": "customer_refused"})
    assert res.ok
    assert len(keys) == 2 and keys[0] == keys[1]
    assert fake.applied[(shp.awb, "rto")] == 1


async def test_business_error_fails_and_is_not_resent(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    sunday = (clock.today_ist() + dt.timedelta(days=6)).isoformat()
    res = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt(sunday))
    assert res.status == "failed" and res.error_code == "BAD_DATE"
    again = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt(sunday))
    assert again.status == "failed"
    assert sum(1 for m, p in fake.requests if m == "POST") == 1


async def test_not_serviceable_address_fails_cleanly(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    res = await ex.execute(
        awb=shp.awb,
        action="address",
        payload={"line1": "1 A St", "landmark": "x", "city": "Delhi", "pincode": "110001"},
    )
    assert res.error_code == "NOT_SERVICEABLE"
    assert fake.shipments[shp.awb].address["pincode"] == "400013"


async def test_budget_exhaustion_defers_then_drainer_finishes_once(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    fake = FakeTMS(seed=0, p_lost=1.0, honour_idempotency=False, faults_on_reads=False)
    shp = fake.add_shipment()
    # Lose the write response AND make every read fail: the request must give up inside its budget.
    inner = fake.handler
    reads_ok = {"v": False}

    async def reads_down(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and not reads_ok["v"]:
            return httpx.Response(500, json={"error": {"code": "INTERNAL", "message": "Upstream timeout"}})
        return await inner(request)

    fake.handler = reads_down  # type: ignore[method-assign]
    client = make_client(fake, vt)
    ex = WriteExecutor(sm, client, monotonic=vt.monotonic)
    start = vt.t
    res = await ex.execute(awb=shp.awb, action="reattempt", payload=reattempt(), budget_s=25)
    assert res.status == "deferred"
    assert vt.t - start <= 25
    assert fake.applied[(shp.awb, "reattempt")] == 1  # it did land
    async with sm() as s:
        row = (await s.execute(select(Outbox))).scalar_one()
        assert row.status == OutboxStatus.SENT
        n_deferred = (
            await s.execute(select(func.count()).select_from(Event).where(Event.type == "outbox.deferred"))
        ).scalar()
        assert n_deferred == 1
    # TMS recovers; the background drainer resumes: reconcile first, no second write.
    reads_ok["v"] = True
    fake.p_lost = 0.0
    res2 = await ex.resume(row.id)
    assert res2.ok and res2.confirmed_by == "reconcile"
    assert fake.applied[(shp.awb, "reattempt")] == 1


async def test_concurrent_duplicate_confirms_write_once(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    fake = FakeTMS(seed=5, p_lost=0.5, honour_idempotency=False)
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    results = await asyncio.gather(
        *[ex.execute(awb=shp.awb, action="reattempt", payload=reattempt()) for _ in range(8)]
    )
    assert all(r.ok for r in results)
    assert fake.applied[(shp.awb, "reattempt")] == 1
    async with sm() as s:
        assert (await s.execute(select(func.count()).select_from(Outbox))).scalar() == 1


async def test_change_of_mind_is_a_new_write_and_state_based_reconcile(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    shp = fake.add_shipment()
    ex = WriteExecutor(sm, make_client(fake, vt), monotonic=vt.monotonic)
    a, b = reattempt(slot="morning"), reattempt(slot="evening")
    r1 = await ex.execute(awb=shp.awb, action="reattempt", payload=a)
    r2 = await ex.execute(awb=shp.awb, action="reattempt", payload=b)
    assert r1.ok and r2.ok and r1.idem_key != r2.idem_key
    assert fake.shipments[shp.awb].next_attempt == {"date": b["date"], "slot": "evening"}
    # A is NOT shown by the current state any more: a reconcile for A must not claim it applied.
    assert not state_shows("reattempt", a, fake.shipments[shp.awb].full())


async def test_stale_replay_from_reused_key_is_not_trusted(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    # Observed in the sandbox: a reused key returns the ORIGINAL response, even for another AWB.
    a, b = fake.add_shipment(), fake.add_shipment()
    client = make_client(fake, vt)
    ex = WriteExecutor(sm, client, monotonic=vt.monotonic)
    await ex.execute(awb=a.awb, action="reattempt", payload=reattempt())
    key_a = make_idem_key(client.tenant_fp, a.awb, "reattempt", reattempt())
    # Simulate a key collision for b by planting a's stored response under b's key.
    key_b = make_idem_key(client.tenant_fp, b.awb, "reattempt", reattempt())
    fake.idem[key_b] = fake.idem[key_a]
    res = await ex.execute(awb=b.awb, action="reattempt", payload=reattempt())
    assert res.status == "failed" and res.error_code == "VERIFY_MISMATCH"


def test_idem_key_is_deterministic_and_payload_sensitive() -> None:
    p = {"date": "2026-12-22", "slot": "evening"}
    assert make_idem_key("t", "A", "reattempt", p) == make_idem_key(
        "t", "A", "reattempt", dict(reversed(list(p.items())))
    )
    assert make_idem_key("t", "A", "reattempt", p) != make_idem_key(
        "t", "A", "reattempt", {**p, "slot": "morning"}
    )
    assert make_idem_key("t", "A", "reattempt", p) != make_idem_key("t", "B", "reattempt", p)
    assert make_idem_key("t", "A", "reattempt", p) != make_idem_key("u", "A", "reattempt", p)


def test_outbox_masks_address_pii() -> None:
    m = mask_payload(
        {"line1": "Flat 302, Shanti Apartments", "landmark": "SBI ATM", "city": "Pune", "pincode": "411021"}
    )
    assert m == {"line1": "<ADDRESS_LINE>", "landmark": "<LANDMARK>", "city": "Pune", "pincode": "411021"}
