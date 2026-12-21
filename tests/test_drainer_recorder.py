from __future__ import annotations

import datetime as dt

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.models import Event, Outbox, OutboxStatus, TmsCall
from app.tms.drainer import drain_once
from app.tms.fake import FakeTMS
from app.tms.recorder import db_observer
from app.tms.writes import WriteExecutor
from tests.conftest import MONDAY_10_IST, VirtualTime, make_client


async def test_drainer_completes_deferred_write_once(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    fake = FakeTMS(seed=0, p_lost=1.0, honour_idempotency=False, faults_on_reads=False)
    shp = fake.add_shipment()
    inner = fake.handler
    up = {"reads": False}

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and not up["reads"]:
            return httpx.Response(503, json={})
        return await inner(request)

    fake.handler = handler  # type: ignore[method-assign]
    client = make_client(fake, vt)
    payload = {"date": (clock.today_ist() + dt.timedelta(days=2)).isoformat(), "slot": "afternoon"}
    res = await WriteExecutor(sm, client, monotonic=vt.monotonic).execute(
        awb=shp.awb, action="reattempt", payload=payload, budget_s=20
    )
    assert res.status == "deferred"

    up["reads"] = True
    fake.p_lost = 0.0
    clock.freeze(MONDAY_10_IST + dt.timedelta(minutes=5))

    async def resolve(_: Outbox) -> str:
        return "test-key"

    done = await drain_once(sm, resolve, client_factory=lambda _k: client)
    assert [r.status for r in done] == ["confirmed"]
    assert fake.applied[(shp.awb, "reattempt")] == 1
    async with sm() as s:
        row = (await s.execute(select(Outbox))).scalar_one()
        assert row.status == OutboxStatus.CONFIRMED and row.confirmed_by == "reconcile"


async def test_recorder_writes_tms_calls_and_timeline_without_secrets(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    fake = FakeTMS(seed=2)
    shp = fake.add_shipment()
    client = make_client(fake, vt, key="tms_supersecretkey123456", observer=db_observer(sm))
    await WriteExecutor(sm, client, monotonic=vt.monotonic).execute(
        awb=shp.awb,
        action="address",
        payload={
            "line1": "Flat 302, Shanti Apartments",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "411021",
        },
        conversation_id="conv1",
    )
    async with sm() as s:
        calls = (await s.execute(select(TmsCall))).scalars().all()
        events = (await s.execute(select(Event))).scalars().all()
    assert calls and all(c.awb == shp.awb and c.idem_key for c in calls)
    blob = repr([(c.__dict__) for c in calls]) + repr([e.payload for e in events])
    assert "supersecret" not in blob
    assert "Shanti" not in blob and "SBI ATM" not in blob
    assert {"tms.write.queued", "tms.response", "tms.write.confirmed"} <= {e.type for e in events}
