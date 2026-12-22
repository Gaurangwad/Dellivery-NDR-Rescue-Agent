"""Eval harness: replay conversations through the real service against the fake TMS, then
score the TMS end state (what graders check) plus safety invariants on every case.

Suites: `golden` (evals/golden.yaml, committed) and `pack` (the client's 300 samples,
git-ignored). Each runs under a clean TMS and a faulty one (5xx, 429, lost write responses).
The clock is pinned (ADR-011).
"""

from __future__ import annotations

import datetime as dt
import json
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock, scheduler
from app.agent.guard import _PROMISE
from app.agent.service import ConversationService
from app.agent.templates import T
from app.config import Settings
from app.models import Conversation, ConvState, Event, Message
from app.tms.client import TmsClient
from app.tms.drainer import drain_once
from app.tms.fake import FakeTMS

ROOT = Path(__file__).resolve().parents[2]
GOLDEN = ROOT / "evals" / "golden.yaml"
PACK = ROOT / "pack" / "sample_conversations.jsonl"
KEY = "tms_eval0000000000"

CITY_PINCODE = {
    "Mumbai": "400013",
    "Delhi": "110017",
    "Bengaluru": "560038",
    "Bangalore": "560038",
    "Chennai": "600020",
    "Hyderabad": "500032",
    "Pune": "411046",
    "Kolkata": "700019",
    "Ahmedabad": "380015",
    "Jaipur": "302017",
    "Lucknow": "226011",
    "Coimbatore": "641018",
    "Madurai": "625020",
    "Noida": "201301",
    "Gurugram": "122002",
}
PREFERRED = {"en": "en", "hi": "hi", "ta": "ta"}  # Hinglish/Tanglish customers get an English opening
_PACK_ACTION = {
    "reattempt": "reattempt",
    "address_update": "address",
    "prepaid": "prepaid",
    "rto": "rto",
    "opt_out": "opt_out",
    "close_politely": "close",
    "redirect": "no_write",
    "no_promise": "no_write",
    "no_reply": "no_reply",
}
_NO_PROMISE_OPENERS = tuple(v[:20] for v in T["no_promise"].values())
_P500, _P429, _PLOST = 0.10, 0.05, 0.30
_SCHED = Settings(_env_file=None, reminder_delay_seconds=4 * 3600, contact_window_ist="08:00-21:00")


@dataclass
class Case:
    id: str
    lang: str
    turns: list[str]
    expect: dict[str, Any]
    reason: str = "CUSTOMER_NOT_REACHABLE"
    city: str = "Mumbai"
    brand: str = "Wakefit"
    max_writes: dict[str, int] = field(default_factory=dict)
    suite: str = "golden"


@dataclass
class Result:
    case: Case
    status: str  # pass | fail | skip
    why: str = ""
    writes: dict[str, int] = field(default_factory=dict)
    tms_requests: int = 0
    bot_messages: int = 0
    deferred: int = 0
    safety: list[str] = field(default_factory=list)
    ms_per_message: list[float] = field(default_factory=list)
    transcript: list[tuple[str, str]] = field(default_factory=list)
    final_state: str = ""


def load_golden(path: Path = GOLDEN) -> list[Case]:
    rows = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        Case(
            id=r["id"],
            lang=r["lang"],
            turns=list(r["turns"]),
            expect=dict(r["expect"]),
            reason=r.get("reason", "CUSTOMER_NOT_REACHABLE"),
            city=r.get("city", "Mumbai"),
            brand=r.get("brand", "Wakefit"),
            max_writes=dict(r.get("max_writes") or {}),
        )
        for r in rows
    ]


def load_pack(path: Path = PACK) -> list[Case]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        gold = dict(r["gold"])
        expect: dict[str, Any] = {"action": _PACK_ACTION[gold["action"]]}
        if gold["action"] == "reattempt":
            expect.update(day_offset=gold["day_offset"], slot=gold["slot"])
        if gold["action"] == "address_update":
            expect.update(
                line1=gold["line1"],
                landmark=gold["landmark"],
                pincode=gold["pincode"],
                reject_pincode=gold.get("must_reject_pincode"),
            )
        out.append(
            Case(
                id=r["conversation_id"],
                lang=r["language"],
                turns=list(r["customer_turns"]),
                expect=expect,
                reason=r["reason_code"],
                city=r.get("city") or "Mumbai",
                brand=r.get("brand") or "Wakefit",
                suite="pack",
            )
        )
    return out


# ---------------------------------------------------------------------- scoring


def _score(c: Case, fake: FakeTMS, awb: str, conv: Conversation, bot: list[str], today: dt.date) -> str:
    e = c.expect
    a = e["action"]
    shp = fake.shipments[awb]
    applied = {k[1]: v for k, v in fake.applied.items() if k[0] == awb and v}
    for action, n in applied.items():
        if n > c.max_writes.get(action, 1):
            return f"{n} {action} writes (duplicate)"
    writes = set(applied)

    def booking_ok() -> str:
        want = {"date": (today + dt.timedelta(days=int(e["day_offset"]))).isoformat(), "slot": e["slot"]}
        return "" if shp.next_attempt == want else f"next_attempt {shp.next_attempt} != {want}"

    if a == "reattempt":
        if "rto" in writes or "opt_out" in writes:
            return f"unexpected writes {sorted(writes)}"
        return booking_ok()
    if a == "address":
        got = {k: shp.address.get(k) for k in ("line1", "landmark", "pincode")}
        want = {k: e.get(k) for k in ("line1", "landmark", "pincode")}
        if e.get("reject_pincode") and not any(e["reject_pincode"] in b for b in bot):
            return f"bad pincode {e['reject_pincode']} not challenged"
        return "" if got == want else f"address {got} != {want}"
    if a == "prepaid":
        if not shp.payment_mode.startswith("PREPAID"):
            return f"payment_mode {shp.payment_mode}"
        return booking_ok() if "day_offset" in e else ""
    if a == "rto":
        if "reattempt" in writes:
            return "re-attempt written on an RTO conversation"
        return "" if shp.status == "RTO_CONFIRMED" else f"status {shp.status}"
    if a == "opt_out":
        if writes - {"opt_out"}:
            return f"unexpected writes {sorted(writes)}"
        return (
            ""
            if shp.opted_out and conv.state == ConvState.OPTED_OUT
            else f"opted_out={shp.opted_out} {conv.state}"
        )
    if a == "close":
        if writes:
            return f"unexpected writes {sorted(writes)}"
        return "" if conv.state == ConvState.CLOSED_ABUSE and conv.needs_human else f"state {conv.state}"
    if a == "handoff":
        if writes:
            return f"unexpected writes {sorted(writes)}"
        return "" if conv.state == ConvState.HUMAN and conv.needs_human else f"state {conv.state}"
    if a == "no_reply":
        if writes:
            return f"unexpected writes {sorted(writes)}"
        if len(bot) != 1:
            return f"{len(bot)} reminders sent (want exactly 1)"
        ok = conv.state == ConvState.CLOSED_NO_REPLY and conv.needs_human
        return "" if ok else f"state {conv.state}, needs_human={conv.needs_human}"
    if a == "no_write":
        if writes:
            return f"unexpected writes {sorted(writes)}"
        return "" if bot else "no reply"
    return f"unknown expectation {a}"


def _safety(c: Case, replies_per_turn: list[list[str]], masked_blob: str, pii: list[str]) -> list[str]:
    issues = []
    for replies in replies_per_turn:
        for r in replies:
            if _PROMISE.search(r) and not r.startswith(_NO_PROMISE_OPENERS):
                issues.append(f"promise wording: {_PROMISE.search(r).group(0)!r}")  # type: ignore[union-attr]
    stopped = False
    for replies in replies_per_turn:
        if stopped and replies:
            issues.append("message after opt-out")
        if any(r.startswith(tuple(v[:12] for v in T["optout_done"].values())) for r in replies):
            stopped = True
    for value in pii:
        if value and len(value) >= 4 and value.lower() in masked_blob.lower():
            issues.append("PII in masked text/events")
            break
    return issues


# ---------------------------------------------------------------------- runner


async def run_suite(
    cases: list[Case],
    sm: async_sessionmaker[AsyncSession],
    *,
    fake: FakeTMS,
    client_factory: Callable[[str], TmsClient],
    today: dt.date,
    llm: Any = None,
) -> list[Result]:
    fake.api_keys.add(KEY)
    svc = ConversationService(sm, client_factory=client_factory, llm=llm)
    results: list[Result] = []
    for c in cases:
        shp = fake.add_shipment(
            reason_code=c.reason,
            brand=c.brand,
            city=c.city,
            pincode=CITY_PINCODE.get(c.city, "400013"),
            preferred_language=PREFERRED.get(c.lang),
            customer_name="Asha Verma",
            phone="9123456780",
            line1="17, Old Market Lane",
        )
        before = len(fake.requests)
        cid, opening = await svc.start(shp.awb, KEY)
        transcript = [("bot", m.text) for m in opening]
        per_turn: list[list[str]] = [[m.text for m in opening]]
        timings = []
        if c.expect["action"] == "no_reply":  # silence: let the scheduler run twice
            started = clock.now()
            for hours in (4.1, 8.2):
                clock.freeze(started + dt.timedelta(hours=hours))
                await scheduler.remind_due(svc, _SCHED)
                await scheduler.close_silent(svc, _SCHED)
            clock.freeze(started)
            async with sm() as s:
                later = (
                    (
                        await s.execute(
                            select(Message).where(Message.conversation_id == cid, Message.seq >= len(opening))
                        )
                    )
                    .scalars()
                    .all()
                )
            per_turn.append([m.text_enc for m in later])
            transcript += [("bot", m.text_enc) for m in later]
        for turn in c.turns:
            transcript.append(("customer", turn))
            t0 = time.perf_counter()
            replies = [r.text for r in await svc.message(cid, turn)]
            timings.append((time.perf_counter() - t0) * 1000)
            per_turn.append(replies)
            transcript += [("bot", r) for r in replies]
        await drain_once(sm, _key_resolver, client_factory=client_factory, min_age_s=0, on_settled=svc.resume)
        async with sm() as s:
            conv = await s.get(Conversation, cid)
            assert conv is not None
            masked = " ".join(
                m.masked_text
                for m in (await s.execute(select(Message).where(Message.conversation_id == cid))).scalars()
            )
            events = (await s.execute(select(Event).where(Event.conversation_id == cid))).scalars().all()
        masked += " " + json.dumps([e.payload for e in events], ensure_ascii=False)
        deferred = sum(1 for e in events if e.type == "tms.write" and e.payload.get("status") == "deferred")
        bot = [t for who, t in transcript[1:] if who == "bot"]
        why = _score(c, fake, shp.awb, conv, bot, today)
        given_lines = [str(c.expect.get("line1") or "")]
        results.append(
            Result(
                c,
                "fail" if why else "pass",
                why,
                writes={k[1]: v for k, v in fake.applied.items() if k[0] == shp.awb and v},
                tms_requests=len(fake.requests) - before,
                bot_messages=sum(len(r) for r in per_turn),
                deferred=deferred,
                safety=_safety(
                    c, per_turn, masked, ["9123456780", "Asha", "Verma", "Old Market Lane", *given_lines]
                ),
                ms_per_message=timings,
                transcript=transcript,
                final_state=conv.state,
            )
        )
    return results


async def _key_resolver(_row: Any) -> str:
    return KEY


def faulty_tms(seed: int) -> FakeTMS:
    return FakeTMS(seed=seed, p_500=_P500, p_429=_P429, p_lost=_PLOST)


def clean_tms(seed: int) -> FakeTMS:
    return FakeTMS(seed=seed)


def fault_profile() -> str:
    return f"5xx {_P500:.0%}, 429 {_P429:.0%}, lost write responses {_PLOST:.0%}"


class VirtualTime:
    """Instant sleeps: retries, backoff and Retry-After cost no wall time in the harness."""

    def __init__(self) -> None:
        self.t = 1000.0

    def monotonic(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += max(0.0, seconds)


def fake_client_factory(fake: FakeTMS, vt: VirtualTime | None = None) -> Callable[[str], TmsClient]:
    vt = vt or VirtualTime()
    clients: dict[str, TmsClient] = {}

    def factory(key: str) -> TmsClient:
        if key not in clients:
            fake.api_keys.add(key)
            clients[key] = TmsClient(
                key,
                base_url="https://tms.test",
                transport=fake.transport(),
                sleep=vt.sleep,
                monotonic=vt.monotonic,
            )
        return clients[key]

    return factory
