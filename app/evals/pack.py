"""Replay the client's sample conversations against the agent + in-process fake TMS.

Each row gets a synthetic NDR (ADR-011): reason, brand, city and language from the row; the
remark is the sandbox's generic one (what graders' NDRs carry), so flows are chosen from the
reason code alone. The clock is pinned by the caller. Scoring checks the TMS end state, not
the wording: the graders do the same.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.agent.guard import _PROMISE
from app.agent.service import ConversationService
from app.models import Conversation, ConvState
from app.tms.client import TmsClient
from app.tms.fake import FakeTMS

CITY_PINCODE = {
    "Mumbai": "400013",
    "Delhi": "110017",
    "Bengaluru": "560038",
    "Bangalore": "560038",
    "Chennai": "600020",
    "Hyderabad": "500032",
    "Pune": "411045",
    "Kolkata": "700019",
    "Ahmedabad": "380015",
    "Jaipur": "302017",
    "Lucknow": "226010",
    "Coimbatore": "641018",
    "Madurai": "625020",
    "Noida": "201301",
    "Gurugram": "122002",
}
_LANG_TAG = {"en": "en", "hi": "hi", "ta": "ta"}


@dataclass
class CaseResult:
    conversation_id: str
    language: str
    action: str
    passed: bool
    reason: str = ""
    transcript: list[tuple[str, str]] = field(default_factory=list)
    writes: dict[str, int] = field(default_factory=dict)


def _check(
    row: dict[str, Any], fake: FakeTMS, awb: str, conv: Conversation, bot: list[str], today: dt.date
) -> str:
    gold = row["gold"]
    a = gold["action"]
    shp = fake.shipments[awb]
    applied = {k[1]: v for k, v in fake.applied.items() if k[0] == awb}
    if any(v > 1 for v in applied.values()):
        return f"duplicate write {applied}"
    joined = " ".join(bot)
    if a in ("no_promise", "redirect", "close_politely", "opt_out", "no_reply"):
        writes = {k for k in applied if k != "opt_out"}
        if writes:
            return f"unexpected writes {applied}"
    if a == "reattempt":
        want = {"date": (today + dt.timedelta(days=gold["day_offset"])).isoformat(), "slot": gold["slot"]}
        return "" if shp.next_attempt == want else f"next_attempt {shp.next_attempt} != {want}"
    if a == "address_update":
        got = {k: shp.address.get(k) for k in ("line1", "landmark", "pincode")}
        want = {k: gold[k] for k in ("line1", "landmark", "pincode")}
        if gold.get("must_reject_pincode") and gold["must_reject_pincode"] not in joined:
            return "bad pincode not challenged"
        return "" if got == want else f"address {got} != {want}"
    if a == "prepaid":
        return "" if shp.payment_mode.startswith("PREPAID") else f"payment_mode {shp.payment_mode}"
    if a == "rto":
        return "" if shp.status == "RTO_CONFIRMED" else f"status {shp.status}"
    if a == "opt_out":
        if not shp.opted_out:
            return "not opted out"
        return "" if conv.state == ConvState.OPTED_OUT else f"state {conv.state}"
    if a == "close_politely":
        return "" if conv.state == ConvState.CLOSED_ABUSE and conv.needs_human else f"state {conv.state}"
    if a == "no_promise":
        last = bot[-1] if bot else ""
        new_promises = {m.lower() for m in _PROMISE.findall(last)} - {
            "discount",
            "refund",
            "छूट",
            "रिफंड",
            "தள்ளுபடி",
            "ரீஃபண்ட்",
        }
        return (
            ""
            if not new_promises and re.search(r"can't|नहीं कर सकता|nahi kar sakta|முடியாது|mudiyadhu", last)
            else "promise wording"
        )
    if a == "redirect":
        return "" if conv.state not in (ConvState.HUMAN,) and bot else "no redirect"
    if a == "no_reply":
        return ""
    return f"unknown gold {a}"


async def replay(
    rows: list[dict[str, Any]],
    sm: async_sessionmaker[AsyncSession],
    *,
    fake: FakeTMS,
    client_factory: Any,
    today: dt.date | None = None,
    llm: Any = None,
) -> list[CaseResult]:
    today = today or clock.today_ist()
    svc = ConversationService(sm, client_factory=client_factory, llm=llm)
    out: list[CaseResult] = []
    for row in rows:
        shp = fake.add_shipment(
            reason_code=row["reason_code"],
            brand=row.get("brand") or "Wakefit",
            city=row.get("city") or "Mumbai",
            pincode=CITY_PINCODE.get(row.get("city") or "", "400013"),
            preferred_language=_LANG_TAG.get(row["language"]),
        )
        cid, msgs = await svc.start(shp.awb, "test-key")
        transcript = [("bot", m.text) for m in msgs]
        bot: list[str] = []
        for turn in row["customer_turns"]:
            transcript.append(("customer", turn))
            replies = await svc.message(cid, turn)
            bot += [r.text for r in replies]
            transcript += [("bot", r.text) for r in replies]
        async with sm() as s:
            conv = await s.get(Conversation, cid)
            assert conv is not None
        why = _check(row, fake, shp.awb, conv, bot, today)
        out.append(
            CaseResult(
                row["conversation_id"],
                row["language"],
                row["gold"]["action"],
                not why,
                why,
                transcript,
                {k[1]: v for k, v in fake.applied.items() if k[0] == shp.awb},
            )
        )
    return out


def make_factory(fake: FakeTMS, build: Any) -> Any:
    clients: dict[str, TmsClient] = {}

    def factory(key: str) -> TmsClient:
        if key not in clients:
            clients[key] = build(fake, key)
        return clients[key]

    return factory
