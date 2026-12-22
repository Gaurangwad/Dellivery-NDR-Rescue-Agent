"""Console metrics, defined as in docs/discovery.md ("Success metrics").

Counts and sums are aggregated in SQL. Per-conversation values (for medians and breakdowns) are
read as plain columns, never ORM rows, so nothing encrypted is decrypted. Related tables are
filtered with a subquery on the window, not an id list, so the query size does not grow with it.
"""

from __future__ import annotations

import collections
import datetime as dt
import statistics
from typing import Any

from sqlalchemy import distinct, func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.config import Settings
from app.models import Conversation, ConvState, Event, LlmCall, Message, Outbox

RESCUED = frozenset({"reattempt", "address_updated", "prepaid"})
RESOLVED = RESCUED | {"rto", "opted_out"}
RTO_COST_INR = 175.0  # mid-point RTO cost from the brief
ASSUMED_DELIVERY_RATE = 0.70  # pilot target for re-attempt success; replace with TMS data
_COUNTED_EVENTS = ("guard.no_promise", "guard.rejected", "human.takeover")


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
    return (clock.aware(b) - clock.aware(a)).total_seconds()


async def compute(
    sm: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    brand: str | None = None,
    days: float | None = None,
) -> dict[str, Any]:
    where = []
    if days:
        where.append(Conversation.created_at >= clock.now() - dt.timedelta(days=days))
    if brand:
        where.append(Conversation.brand == brand)
    in_window = select(Conversation.id).where(*where).scalar_subquery()

    async with sm() as s:
        # Plain columns, no ORM rows: nothing encrypted is read, and medians need per-row values.
        convs = (
            await s.execute(
                select(
                    Conversation.id,
                    Conversation.brand,
                    Conversation.language,
                    Conversation.flow,
                    Conversation.state,
                    Conversation.outcome,
                    Conversation.needs_human,
                    Conversation.needs_human_reason,
                    Conversation.created_at,
                    Conversation.resolved_at,
                    Conversation.last_customer_at,
                ).where(*where)
            )
        ).all()
        first_out: dict[str, dt.datetime] = {}
        out_msgs = 0
        for cid, first, count in await s.execute(
            select(Message.conversation_id, func.min(Message.created_at), func.count())
            .where(Message.conversation_id.in_(in_window), Message.direction == "out")
            .group_by(Message.conversation_id)
        ):
            first_out[cid] = first
            out_msgs += int(count)
        ev = {
            t: (int(n), int(convs_n))
            for t, n, convs_n in await s.execute(
                select(Event.type, func.count(), func.count(distinct(Event.conversation_id)))
                .where(Event.conversation_id.in_(in_window), Event.type.in_(_COUNTED_EVENTS))
                .group_by(Event.type)
            )
        }
        llm_calls, llm_failed, llm_cost = (
            await s.execute(
                select(
                    func.count(),
                    func.count().filter(LlmCall.ok.is_(False)),
                    func.coalesce(func.sum(LlmCall.cost_inr), 0.0),
                ).where(LlmCall.conversation_id.in_(in_window))
            )
        ).one()
        writes = {
            f"{a}:{st}": int(n)
            for a, st, n in await s.execute(
                select(Outbox.action, Outbox.status, func.count())
                .where(Outbox.conversation_id.in_(in_window))
                .group_by(Outbox.action, Outbox.status)
                .order_by(Outbox.action, Outbox.status)
            )
        }
        after_optout = await _messages_after_opt_out(s, where)

    llm_cost = round(float(llm_cost), 2)
    n = len(convs)
    outcomes = collections.Counter(c.outcome or "open" for c in convs)
    contacted = sum(1 for c in convs if c.id in first_out)
    replied = sum(1 for c in convs if c.last_customer_at is not None)
    rescued = sum(outcomes[o] for o in RESCUED)
    resolved = sum(outcomes[o] for o in RESOLVED)
    takeovers = ev.get("human.takeover", (0, 0))[1]
    channel_cost = round(out_msgs * settings.channel_cost_inr_per_message, 2)
    run_cost = llm_cost + channel_cost

    def breakdown(key: str) -> list[dict[str, Any]]:
        groups: dict[str, list[Any]] = collections.defaultdict(list)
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
            "llm_calls": int(llm_calls),
            "llm_failed": int(llm_failed),
            "per_rescued_inr": round(run_cost / rescued, 2) if rescued else None,
            "saved_inr_estimate": round(rescued * ASSUMED_DELIVERY_RATE * RTO_COST_INR - run_cost, 2),
            "assumptions": f"saved = rescued x {ASSUMED_DELIVERY_RATE:.0%} delivered x Rs {RTO_COST_INR:.0f} RTO cost - run cost",
        },
        "safety": {
            "messages_after_opt_out": after_optout,
            "promise_requests_refused": ev.get("guard.no_promise", (0, 0))[0],
            "llm_replies_rejected_by_guard": ev.get("guard.rejected", (0, 0))[0],
            "writes": writes,
        },
        "by_brand": breakdown("brand"),
        "by_language": breakdown("language"),
        "by_flow": breakdown("flow"),
    }


async def _messages_after_opt_out(s: AsyncSession, where: list[Any]) -> int:
    """Bot or desk messages sent after the customer opted out. Must stay 0.

    Two small queries over opted-out conversations only: when each opted out, and when each of
    their outbound messages was sent. Compared in Python (the opt-out time is in event JSON).
    """
    opted = select(Conversation.id).where(*where, Conversation.state == ConvState.OPTED_OUT).scalar_subquery()
    opted_at: dict[str, dt.datetime] = {}
    changes = await s.execute(
        select(Event.conversation_id, Event.ts, Event.payload)
        .where(Event.conversation_id.in_(opted), Event.type == "state.changed")
        .order_by(Event.ts)
    )
    for row in changes:
        cid, ts, payload = row.conversation_id, row.ts, row.payload
        if cid is not None and payload.get("to") == ConvState.OPTED_OUT and cid not in opted_at:
            opted_at[cid] = clock.aware(ts)
    if not opted_at:
        return 0
    sent = await s.execute(
        select(Message.conversation_id, Message.created_at).where(
            Message.conversation_id.in_(list(opted_at)), Message.direction == "out"
        )
    )
    return sum(1 for cid, at in sent if clock.aware(at) > opted_at[cid])
