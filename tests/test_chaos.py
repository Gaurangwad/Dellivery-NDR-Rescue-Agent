"""Chaos test: exactly one reschedule per AWB, whatever the TMS does.

Each of 500 runs draws a random TMS personality (500s, 429s, writes applied with the
response lost as a 500 or a timeout, idempotency honoured or NOT), delivers the same
confirmed reschedule 1-3 times concurrently (a grader retrying, a double-click, a webhook
racing the poller), and keeps draining the outbox until the write is confirmed.

Invariant: the TMS applied the reschedule exactly once, and its timeline shows exactly one
REATTEMPT_SCHEDULED event.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import random

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.tms.fake import FakeTMS
from app.tms.writes import WriteExecutor, WriteResult
from tests.conftest import VirtualTime, make_client

RUNS = 500


@pytest.mark.chaos
async def test_exactly_one_reschedule_per_awb_under_chaos(sm: async_sessionmaker[AsyncSession]) -> None:
    master = random.Random(20261221)
    stats = {"lost": 0, "500": 0, "429": 0, "deferred": 0, "reconciled": 0, "no_idem": 0}
    for run in range(RUNS):
        seed = master.randrange(1 << 30)
        rng = random.Random(seed)
        fake = FakeTMS(
            seed=seed,
            p_500=rng.uniform(0, 0.35),
            p_429=rng.uniform(0, 0.15),
            p_lost=rng.uniform(0, 0.6),
            lost_as_timeout=rng.random(),
            honour_idempotency=rng.random() < 0.5,
            retry_after_s=rng.randint(1, 8),
        )
        stats["no_idem"] += not fake.honour_idempotency
        vt = VirtualTime()
        client = make_client(fake, vt, key=f"chaos-{run}")
        client._rng = random.Random(seed)
        ex = WriteExecutor(sm, client, monotonic=vt.monotonic)
        shp = fake.add_shipment()
        day = clock.today_ist() + dt.timedelta(days=rng.choice([0, 1, 2, 3]))
        if day.weekday() == 6:
            day += dt.timedelta(days=1)
        payload = {
            "date": day.isoformat(),
            "slot": rng.choice(["morning", "afternoon", "evening"]),
            "note": "chaos",
        }

        dupes = rng.randint(1, 3)
        results: list[WriteResult] = list(
            await asyncio.gather(
                *[
                    ex.execute(awb=shp.awb, action="reattempt", payload=payload, budget_s=rng.choice([5, 25]))
                    for _ in range(dupes)
                ]
            )
        )
        # Background drainer: keep resuming until confirmed (the TMS eventually answers).
        for _ in range(200):
            if any(r.ok for r in results):
                break
            stats["deferred"] += 1
            results = [await ex.resume(results[0].outbox_id, budget_s=25)]
        assert any(r.ok for r in results), f"run {run} (seed {seed}) never confirmed: {results}"
        stats["reconciled"] += any(r.confirmed_by == "reconcile" for r in results)

        applied = fake.applied[(shp.awb, "reattempt")]
        events = fake.count(shp.awb, "REATTEMPT_SCHEDULED")
        assert applied == 1, f"run {run} (seed {seed}): reschedule applied {applied} times"
        assert events == 1, f"run {run} (seed {seed}): {events} REATTEMPT_SCHEDULED events"
        assert fake.shipments[shp.awb].next_attempt == {"date": payload["date"], "slot": payload["slot"]}
        for k in ("lost", "500", "429"):
            stats[k] += fake.faults[k]

    # The test is only meaningful if the faults actually happened.
    assert stats["lost"] > 100 and stats["500"] > 40 and stats["429"] > 30, stats
    assert stats["reconciled"] > 50 and stats["no_idem"] > 150, stats
    print("chaos stats:", stats)


@pytest.mark.chaos
async def test_every_action_is_applied_at_most_once_under_chaos(sm: async_sessionmaker[AsyncSession]) -> None:
    master = random.Random(7)
    payloads = {
        "reattempt": lambda: {
            "date": (clock.today_ist() + dt.timedelta(days=1)).isoformat(),
            "slot": "morning",
        },
        "address": lambda: {
            "line1": "Flat 302, Shanti Apartments",
            "landmark": "SBI ATM",
            "city": "Pune",
            "pincode": "411021",
        },
        "payment_mode": lambda: {"mode": "prepaid"},
        "rto": lambda: {"reason": "customer_not_ordered"},
        "opt_out": lambda: {},
    }
    for run in range(100):
        seed = master.randrange(1 << 30)
        fake = FakeTMS(seed=seed, p_500=0.3, p_429=0.1, p_lost=0.5, honour_idempotency=False, retry_after_s=2)
        vt = VirtualTime()
        ex = WriteExecutor(sm, make_client(fake, vt, key=f"all-{run}"), monotonic=vt.monotonic)
        shp = fake.add_shipment()
        action = list(payloads)[run % len(payloads)]
        res = await ex.execute(awb=shp.awb, action=action, payload=payloads[action]())
        for _ in range(200):
            if res.ok:
                break
            res = await ex.resume(res.outbox_id)
        assert res.ok
        assert fake.applied[(shp.awb, action)] == 1, (
            f"{action} applied {fake.applied[(shp.awb, action)]}x (seed {seed})"
        )
