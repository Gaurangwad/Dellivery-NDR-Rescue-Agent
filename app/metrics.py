"""Console metrics, defined as in docs/discovery.md ("Success metrics").

Computed in Python over the window's conversations: at pilot scale (about 2,000 NDRs a day)
that is a few thousand rows, and it keeps every definition readable in one place.
"""

from __future__ import annotations

import collections
import datetime as dt
import statistics
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.config import Settings
from app.models import Conversation, Event, LlmCall, Message, Outbox

RESCUED = frozenset({"reattempt", "address_updated", "prepaid"})
RESOLVED = RESCUED | {"rto", "opted_out"}
RTO_COST_INR = 175.0  # mid-point RTO cost from the brief
ASSUMED_DELIVERY_RATE = 0.70  # pilot target for re-attempt success; replace with TMS data


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def _dist(values: list[float]) -> dict[str, float | None]:
    if not values:
        return {"median": None, "p90": None, "n": 0}
    v = sorted(values)
    return {
        "median": round(statistics.median(v), 1),
        "p90": round(v[min(len(v) - 1, int(len(v) * 0.9))], 1),
        "n": len(v),
    }


def _secs(a: dt.datetime | None, b: dt.datetime | None) -> float | None:
    if a is None or b is None:
        return None
    if a.tzinfo is None:
        a = a.replace(tzinfo=dt.UTC)
    if b.tzinfo is None:
        b = b.replace(tzinfo=dt.UTC)
    return (b - a).total_seconds()


async def compute(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    brand: str | None = None,
    days: float | None = None,
) -> dict[str, Any]:
    since = clock.now() - dt.timedelta(days=days) if days else None
    async with sm() as s:
        q = select(Conversation)
        if since is not None:
            q = q.where(Conversation.created_at >= since)
        if brand:
            q = q.where(Conversation.brand == brand)
        convs = (await s.execute(q)).scalars().all()
        ids = [c.id for c in convs]
        first_out: dict[str, dt.datetime] = {}
        out_msgs = 0
        events: list[Event] = []
        llm: list[LlmCall] = []
        outbox: list[Outbox] = []
        after_optout = 0
        if ids:
            rows = await s.execute(
                select(Message.conversation_id, func.min(Message.created_at), func.count())
                .where(Message.conversation_id.in_(ids), Message.direction == "out")
                .group_by(Message.conversation_id)
            )
            for cid, first, count in rows:
                first_out[cid] = first
                out_msgs += int(count)
            events = list(
                (await s.execute(select(Event).where(Event.conversation_id.in_(ids)))).scalars().all()
            )
            llm = list(
                (await s.execute(select(LlmCall).where(LlmCall.conversation_id.in_(ids)))).scalars().all()
            )
            outbox = list(
                (await s.execute(select(Outbox).where(Outbox.conversation_id.in_(ids)))).scalars().all()
            )
            optout_at = {
                e.conversation_id: e.ts
                for e in events
                if e.type == "state.changed" and e.payload.get("to") == "OPTED_OUT"
            }
            for ocid, ts in optout_at.items():
                after_optout += (
                    await s.execute(
                        select(func.count()).where(
                            Message.conversation_id == ocid,
                            Message.direction == "out",
                            Message.created_at > ts,
                        )
                    )
                ).scalar_one()

    n = len(convs)
    outcomes = collections.Counter(c.outcome or "open" for c in convs)
    contacted = sum(1 for c in convs if c.id in first_out)
    replied = sum(1 for c in convs if c.last_customer_at is not None)
    rescued = sum(outcomes[o] for o in RESCUED)
    resolved = sum(outcomes[o] for o in RESOLVED)
    ev_types = collections.Counter(e.type for e in events)
    takeovers = len({e.conversation_id for e in events if e.type == "human.takeover"})
    llm_cost = round(sum(c.cost_inr for c in llm), 2)
    channel_cost = round(out_msgs * settings.channel_cost_inr_per_message, 2)
    run_cost = llm_cost + channel_cost

    def breakdown(key: str) -> list[dict[str, Any]]:
        groups: dict[str, list[Conversation]] = collections.defaultdict(list)
        for c in convs:
            groups[str(getattr(c, key) or "-")].append(c)
        out = []
        for k, cs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            r = sum(1 for c in cs if c.outcome in RESCUED)
            out.append(
                {
                    "key": k,
                    "conversations": len(cs),
                    "rescued": r,
                    "rto": sum(1 for c in cs if c.outcome == "rto"),
                    "rescue_rate": _rate(r, len(cs)),
                }
            )
        return out

    writes = collections.Counter((o.action, o.status) for o in outbox)
    return {
        "window": {"brand": brand, "days": days, "conversations": n},
        "funnel": {
            "ndrs": n,
            "contacted": contacted,
            "replied": replied,
            "resolved": resolved,
            "rescued": rescued,
            "contact_rate": _rate(contacted, n),
            "reply_rate": _rate(replied, contacted),
            "resolution_rate": _rate(resolved, replied),
            "rescue_rate": _rate(rescued, n),
        },
        "outcomes": dict(outcomes),
        "rates": {
            "rto_rate": _rate(outcomes["rto"], n),
            "opt_out_rate": _rate(outcomes["opted_out"], contacted),
            "takeover_rate": _rate(takeovers, n),
            "no_reply_rate": _rate(outcomes["no_reply"], contacted),
        },
        "queue": {
            "needs_human": sum(1 for c in convs if c.needs_human),
            "with_human": sum(1 for c in convs if c.state == "HUMAN"),
            "reasons": dict(collections.Counter(c.needs_human_reason for c in convs if c.needs_human)),
        },
        "timing_s": {
            "first_contact": _dist(
                [v for c in convs if (v := _secs(c.created_at, first_out.get(c.id))) is not None]
            ),
            "resolve": _dist(
                [
                    v
                    for c in convs
                    if c.outcome in RESOLVED and (v := _secs(c.created_at, c.resolved_at)) is not None
                ]
            ),
        },
        "cost": {
            "llm_inr": llm_cost,
            "channel_inr": channel_cost,
            "llm_calls": len(llm),
            "llm_failed": sum(1 for c in llm if not c.ok),
            "per_rescued_inr": round(run_cost / rescued, 2) if rescued else None,
            "saved_inr_estimate": round(rescued * ASSUMED_DELIVERY_RATE * RTO_COST_INR - run_cost, 2),
            "assumptions": f"saved = rescued x {ASSUMED_DELIVERY_RATE:.0%} delivered x Rs {RTO_COST_INR:.0f} RTO cost - run cost",
        },
        "safety": {
            "messages_after_opt_out": after_optout,
            "promise_requests_refused": ev_types["guard.no_promise"],
            "llm_replies_rejected_by_guard": ev_types["guard.rejected"],
            "writes": {f"{a}:{st}": c for (a, st), c in sorted(writes.items())},
        },
        "by_brand": breakdown("brand"),
        "by_language": breakdown("language"),
        "by_flow": breakdown("flow"),
    }
