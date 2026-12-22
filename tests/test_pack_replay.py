"""Replays the client's 300 sample conversations (pack/ is git-ignored: skipped in CI)."""

from __future__ import annotations

import collections
import datetime as dt

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.evals.harness import PACK, clean_tms, fake_client_factory, faulty_tms, load_pack, run_suite

pytestmark = pytest.mark.skipif(not PACK.exists(), reason="client pack not present (git-ignored)")


@pytest.mark.parametrize("make", [clean_tms, faulty_tms], ids=["clean", "faulty"])
async def test_pack_replay(sm: async_sessionmaker[AsyncSession], make: object) -> None:
    clock.freeze(dt.datetime(2026, 12, 21, 10, 0, tzinfo=clock.IST))
    fake = make(11)  # type: ignore[operator]
    res = await run_suite(
        load_pack(), sm, fake=fake, client_factory=fake_client_factory(fake), today=clock.today_ist()
    )
    scored = [r for r in res if r.status != "skip"]
    failed = collections.Counter(r.case.expect["action"] for r in scored if r.status == "fail")
    assert not any("duplicate" in r.why for r in scored)
    assert not [r.case.id for r in scored if r.safety]
    assert sum(r.status == "pass" for r in scored) / len(scored) >= 0.97, failed
