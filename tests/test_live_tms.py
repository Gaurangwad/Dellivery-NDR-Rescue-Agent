"""Live checks against the real TMS sandbox. Opt-in: RUN_LIVE_TMS=1 pytest -m live."""

from __future__ import annotations

import datetime as dt
import os

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.tms.client import TmsClient
from app.tms.writes import WriteExecutor

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(os.getenv("RUN_LIVE_TMS") != "1", reason="set RUN_LIVE_TMS=1"),
]
BASE = "https://d2fx6o52qv8n2b.cloudfront.net"


@pytest.fixture(autouse=True)
def real_clock() -> None:
    clock.freeze(None)  # the sandbox validates dates against the real IST day


async def test_live_client_and_outbox(sm: async_sessionmaker[AsyncSession]) -> None:
    async with httpx.AsyncClient() as h:
        key = (await h.post(f"{BASE}/v1/sandbox/tenants", json={"name": "ndr-rescue-live-test"})).json()[
            "api_key"
        ]
    c = TmsClient(key, base_url=BASE)
    ndr = await c.create_sandbox_ndr("CUSTOMER_NOT_REACHABLE", "hi", "Live Test")
    awb = ndr["awb"]
    assert (await c.get_ndr(awb))["awb"] == awb
    first_page = [n async for n in _take(c.iter_ndrs(), 60)]
    assert len(first_page) == 60  # crossed a page boundary (per_page capped at 50)
    assert (await c.pincode("400013"))["serviceable"] is True

    day = clock.today_ist() + dt.timedelta(days=1)
    if day.weekday() == 6:
        day += dt.timedelta(days=1)
    payload = {"date": day.isoformat(), "slot": "evening"}
    ex = WriteExecutor(sm, c)
    r1 = await ex.execute(awb=awb, action="reattempt", payload=payload)
    r2 = await ex.execute(awb=awb, action="reattempt", payload=payload)
    assert r1.ok and r2.ok and r2.already
    shp = await c.get_shipment(awb)
    assert sum(1 for t in shp["timeline"] if t["event"] == "REATTEMPT_SCHEDULED") == 1
    await c.aclose()


async def _take(it, n):  # type: ignore[no-untyped-def]
    i = 0
    async for x in it:
        yield x
        i += 1
        if i >= n:
            return


async def test_live_conversation(sm: async_sessionmaker[AsyncSession]) -> None:
    """One Hinglish re-attempt conversation through the service against the real sandbox."""
    from app.agent.service import ConversationService

    async with httpx.AsyncClient() as h:
        key = (await h.post(f"{BASE}/v1/sandbox/tenants", json={"name": "ndr-rescue-live-conv"})).json()[
            "api_key"
        ]
    c = TmsClient(key, base_url=BASE)
    ndr = await c.create_sandbox_ndr("CUSTOMER_NOT_REACHABLE", "hinglish", "Live Test")
    svc = ConversationService(sm, client_factory=lambda k: c)
    cid, opening = await svc.start(ndr["awb"], key)
    assert opening
    day = clock.today_ist() + dt.timedelta(days=1)
    word = "kal"
    if day.weekday() == 6:
        day, word = day + dt.timedelta(days=1), "parso"
    await svc.message(cid, f"{word} shaam ko bhej do")
    replies = await svc.message(cid, "haan sahi hai")
    assert "✅" in replies[0].text
    shp = await c.get_shipment(ndr["awb"])
    assert shp["next_attempt"] == {"date": day.isoformat(), "slot": "evening"}
    assert sum(1 for t in shp["timeline"] if t["event"] == "REATTEMPT_SCHEDULED") == 1
    await c.aclose()
