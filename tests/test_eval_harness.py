"""The committed golden and hold-out sets must pass end to end, under a clean and a faulty TMS."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.evals.harness import GOLDEN, ROOT, clean_tms, fake_client_factory, faulty_tms, load_golden, run_suite


@pytest.mark.parametrize("path", [GOLDEN, ROOT / "evals" / "holdout.yaml"], ids=["golden", "holdout"])
@pytest.mark.parametrize("make", [clean_tms, faulty_tms], ids=["clean", "faulty"])
async def test_eval_sets_pass(sm: async_sessionmaker[AsyncSession], path: Path, make: object) -> None:
    clock.freeze(dt.datetime(2026, 12, 21, 10, 0, tzinfo=clock.IST))
    fake = make(3)  # type: ignore[operator]
    res = await run_suite(
        load_golden(path), sm, fake=fake, client_factory=fake_client_factory(fake), today=clock.today_ist()
    )
    problems = [(r.case.id, r.why, r.safety) for r in res if r.status == "fail" or r.safety]
    assert not problems


def test_golden_covers_every_language_and_outcome() -> None:
    cases = load_golden()
    assert {c.lang for c in cases} >= {"en", "hinglish", "hi", "ta", "tanglish"}
    assert {c.expect["action"] for c in cases} >= {
        "reattempt",
        "address",
        "prepaid",
        "rto",
        "opt_out",
        "close",
        "no_write",
        "handoff",
    }
    assert len({c.id for c in cases}) == len(cases)
