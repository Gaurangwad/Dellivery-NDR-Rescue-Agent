"""Ops console API. Masked by default: names show as initials, messages as their masked copy,
and the raw contact details come only from `reveal`, which is recorded on the timeline.

Auth: if CONSOLE_TOKEN is set, every call needs `Authorization: Bearer <token>` (or `?token=`
for the event stream, which browsers can't send headers on). `X-Agent` names the desk agent.
"""

from __future__ import annotations

import hmac
import time
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import defer, joinedload, load_only

from app import metrics
from app.agent.brands import all_policies
from app.agent.service import Conflict, NotFound
from app.agent.text import LANGS
from app.api.deps import service
from app.api.sse import stream
from app.bus import CONSOLE
from app.config import get_settings
from app.ingest import ingest
from app.models import Conversation, Event, LlmCall, Message, Outbox, Shipment, TmsCall
from app.tms.errors import TmsError

REASONS = [
    "CUSTOMER_NOT_REACHABLE",
    "ADDRESS_ISSUE",
    "COD_NOT_READY",
    "CUSTOMER_REFUSED",
    "FUTURE_DELIVERY_REQUESTED",
]


def _auth(authorization: str | None = Header(default=None), token: str | None = Query(default=None)) -> None:
    want = get_settings().console_token
    if not want:
        return
    got = (authorization or "").removeprefix("Bearer ").strip() or (token or "")
    if not hmac.compare_digest(got.encode(), want.encode()):
        raise HTTPException(401, "console token required")


def _agent(x_agent: str | None = Header(default=None)) -> str:
    return (x_agent or "desk").strip()[:64] or "desk"


router = APIRouter(prefix="/api/console", tags=["console"], dependencies=[Depends(_auth)])


def initials(name: str | None) -> str:
    parts = [p for p in (name or "").split() if p]
    return " ".join(f"{p[0].upper()}." for p in parts[:3]) or "-"


def _row(c: Conversation, shp: Shipment, last: tuple[str, str] | None) -> dict[str, Any]:
    """One list row. `last` is the last message as (masked text, sender)."""
    return {
        "id": c.id,
        "awb": c.awb,
        "brand": c.brand,
        "reason_code": shp.reason_code,
        "flow": c.flow,
        "state": c.state,
        "outcome": c.outcome,
        "language": c.language,
        "needs_human": c.needs_human,
        "needs_human_reason": c.needs_human_reason,
        "human_owner": c.human_owner,
        "customer": initials(shp.customer_name_enc),
        "city": shp.city,
        "cod_amount": shp.cod_amount,
        "source": shp.source,
        "reminded": c.reminder_sent_at is not None,
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
        "last_message": last[0][:140] if last else None,
        "last_from": last[1] if last else None,
    }


@router.get("/conversations")
async def list_conversations(
    request: Request,
    state: str | None = None,
    brand: str | None = None,
    reason: str | None = None,
    language: str | None = None,
    outcome: str | None = None,
    needs_human: bool | None = None,
    q: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    svc = service(request)
    stmt = (
        select(Conversation, Shipment)
        .join(Shipment, Shipment.id == Conversation.shipment_id)
        # Only the columns a row shows: the other encrypted ones would be decrypted for nothing.
        .options(
            load_only(*_LIST_CONV_COLS, raiseload=True),
            load_only(*_LIST_SHIP_COLS, raiseload=True),
        )
    )
    if state:
        stmt = stmt.where(Conversation.state.in_(state.split(",")))
    if brand:
        stmt = stmt.where(Conversation.brand == brand)
    if reason:
        stmt = stmt.where(Shipment.reason_code == reason)
    if language:
        stmt = stmt.where(Conversation.language == language)
    if outcome:
        stmt = stmt.where(Conversation.outcome == outcome)
    if needs_human is not None:
        stmt = stmt.where(Conversation.needs_human.is_(needs_human))
    if q:
        stmt = stmt.where(or_(Conversation.awb.ilike(f"%{q.strip()}%"), Conversation.id == q.strip()))
    async with svc.sm() as s:
        rows = (
            await s.execute(stmt.order_by(Conversation.updated_at.desc()).limit(limit + 1).offset(offset))
        ).all()
        more = len(rows) > limit
        rows = rows[:limit]
        last_by_conv = await _last_messages(s, [c.id for c, _ in rows])
        brands = await _brands(s)
    return {
        "items": [_row(c, shp, last_by_conv.get(c.id)) for c, shp in rows],
        "more": more,
        "facets": {"brands": brands, "reasons": REASONS, "languages": list(LANGS)},
    }


_LIST_CONV_COLS = (
    Conversation.id,
    Conversation.awb,
    Conversation.brand,
    Conversation.flow,
    Conversation.state,
    Conversation.outcome,
    Conversation.language,
    Conversation.needs_human,
    Conversation.needs_human_reason,
    Conversation.human_owner,
    Conversation.reminder_sent_at,
    Conversation.created_at,
    Conversation.updated_at,
    Conversation.shipment_id,
)
_LIST_SHIP_COLS = (
    Shipment.id,
    Shipment.reason_code,
    Shipment.customer_name_enc,
    Shipment.city,
    Shipment.cod_amount,
    Shipment.source,
)


async def _last_messages(s: AsyncSession, ids: list[str]) -> dict[str, tuple[str, str]]:
    """Last message of each conversation, one query, masked text only (nothing to decrypt)."""
    if not ids:
        return {}
    last = (
        select(Message.conversation_id, func.max(Message.seq).label("seq"))
        .where(Message.conversation_id.in_(ids))
        .group_by(Message.conversation_id)
        .subquery()
    )
    rows = await s.execute(
        select(Message.conversation_id, Message.masked_text, Message.sender).join(
            last, (Message.conversation_id == last.c.conversation_id) & (Message.seq == last.c.seq)
        )
    )
    return {cid: (text, sender) for cid, text, sender in rows}


# Each TMS call is already a TmsCall row; the recorder's matching events would list it twice.
_TMS_CALL_EVENTS = ("tms.response", "tms.error", "tms.retry")

_brand_cache: tuple[float, list[str]] = (0.0, [])


async def _brands(s: AsyncSession) -> list[str]:
    """Brands seen so far, for the filter. Recomputed at most once a minute."""
    global _brand_cache
    now = time.monotonic()
    if now - _brand_cache[0] > 60:
        found = (await s.execute(select(Conversation.brand).distinct())).scalars().all()
        _brand_cache = (now, sorted(found))
    return _brand_cache[1]


@router.get("/conversations/{conversation_id}")
async def get_conversation(conversation_id: str, request: Request) -> dict[str, Any]:
    svc = service(request)
    async with svc.sm() as s:
        c = await s.get(Conversation, conversation_id, options=[joinedload(Conversation.shipment)])
        if c is None:
            raise HTTPException(404, "conversation not found")
        shp = c.shipment
        # The desk sees masked copies only, so the encrypted columns are never loaded here.
        msgs = (
            (
                await s.execute(
                    select(Message)
                    .options(
                        load_only(
                            Message.seq,
                            Message.sender,
                            Message.masked_text,
                            Message.source,
                            Message.status,
                            Message.created_at,
                            raiseload=True,
                        )
                    )
                    .where(Message.conversation_id == c.id)
                    .order_by(Message.seq)
                )
            )
            .scalars()
            .all()
        )
        events = (
            (
                await s.execute(
                    select(Event).where(Event.conversation_id == c.id, Event.type.not_in(_TMS_CALL_EVENTS))
                )
            )
            .scalars()
            .all()
        )
        outbox = (
            (
                await s.execute(
                    select(Outbox).options(defer(Outbox.payload_enc)).where(Outbox.conversation_id == c.id)
                )
            )
            .scalars()
            .all()
        )
        calls = (await s.execute(select(TmsCall).where(TmsCall.conversation_id == c.id))).scalars().all()
        llm = (await s.execute(select(LlmCall).where(LlmCall.conversation_id == c.id))).scalars().all()
    timeline: list[dict[str, Any]] = [
        {"kind": "event", "ts": e.ts.isoformat(), "type": e.type, "detail": e.payload} for e in events
    ]
    timeline += [
        {
            "kind": "write",
            "ts": o.created_at.isoformat(),
            "type": f"outbox.{o.action}",
            "detail": {
                "status": o.status,
                "attempts": o.attempts,
                "payload": o.payload_masked,
                "response": o.response_masked,
                "confirmed_by": o.confirmed_by,
                "idempotency_key": o.idem_key[:12] + "…",
                "last_error": o.last_error,
            },
        }
        for o in outbox
    ]
    timeline += [
        {
            "kind": "tms",
            "ts": t.ts.isoformat(),
            "type": f"{t.method} {t.path}",
            "detail": {
                "status": t.status,
                "error": t.error,
                "latency_ms": t.latency_ms,
                "attempt": t.attempt,
            },
        }
        for t in calls
    ]
    timeline += [
        {
            "kind": "llm",
            "ts": x.ts.isoformat(),
            "type": f"llm.{x.purpose}",
            "detail": {
                "model": x.model,
                "ok": x.ok,
                "error": x.error,
                "tokens": [x.tokens_in, x.tokens_out],
                "cost_inr": x.cost_inr,
                "latency_ms": x.latency_ms,
            },
        }
        for x in llm
    ]
    timeline.sort(key=lambda r: r["ts"])
    return {
        "conversation": _row(c, shp, (msgs[-1].masked_text, msgs[-1].sender) if msgs else None)
        | {"context_expect": (c.context or {}).get("expect"), "state_before_human": c.state_before_human},
        "shipment": {
            "awb": shp.awb,
            "ndr_id": shp.ndr_id,
            "brand": shp.brand,
            "reason_code": shp.reason_code,
            "courier_remark": shp.courier_remark,
            "attempt_no": shp.attempt_no,
            "payment_mode": shp.payment_mode,
            "cod_amount": shp.cod_amount,
            "item": shp.item_name,
            "city": shp.city,
            "pincode": shp.pincode,
            "customer": initials(shp.customer_name_enc),
            "phone": ("•" * 6 + shp.phone_enc[-4:]) if shp.phone_enc else None,
        },
        "messages": [
            {
                "seq": m.seq,
                "from": m.sender,
                "text": m.masked_text,
                "source": m.source,
                "status": m.status,
                "ts": m.created_at.isoformat(),
            }
            for m in msgs
        ],
        "timeline": timeline,
    }


@router.post("/conversations/{conversation_id}/reveal")
async def reveal(conversation_id: str, request: Request, agent: str = Depends(_agent)) -> dict[str, Any]:
    """Raw contact details for a desk call. Every reveal is written to the timeline."""
    svc = service(request)
    async with svc.sm() as s:
        c = await s.get(Conversation, conversation_id)
        if c is None:
            raise HTTPException(404, "conversation not found")
        shp = await s.get(Shipment, c.shipment_id)
        assert shp is not None
        s.add(Event(conversation_id=c.id, awb=c.awb, type="pii.revealed", payload={"agent": agent}))
        await s.commit()
    svc.bus.conversation_changed(conversation_id)
    return {
        "name": shp.customer_name_enc,
        "phone": shp.phone_enc,
        "address": {
            "line1": shp.address_line1_enc,
            "landmark": shp.landmark_enc,
            "city": shp.city,
            "pincode": shp.pincode,
        },
    }


class AgentText(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


async def _desk(op: Any) -> dict[str, Any]:
    try:
        await op
    except NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"ok": True}


@router.post("/conversations/{conversation_id}/takeover")
async def takeover(conversation_id: str, request: Request, agent: str = Depends(_agent)) -> dict[str, Any]:
    return await _desk(service(request).takeover(conversation_id, agent))


@router.post("/conversations/{conversation_id}/handback")
async def handback(conversation_id: str, request: Request, agent: str = Depends(_agent)) -> dict[str, Any]:
    return await _desk(service(request).handback(conversation_id, agent))


@router.post("/conversations/{conversation_id}/messages")
async def agent_message(
    conversation_id: str, body: AgentText, request: Request, agent: str = Depends(_agent)
) -> dict[str, Any]:
    return await _desk(service(request).agent_message(conversation_id, body.text, agent))


@router.get("/metrics")
async def get_metrics(
    request: Request, brand: str | None = None, days: float | None = None
) -> dict[str, Any]:
    return await metrics.compute(service(request).sm, get_settings(), brand=brand, days=days)


@router.get("/brands")
async def brands() -> dict[str, Any]:
    return {"brands": all_policies()}


@router.get("/events")
async def console_events(request: Request) -> StreamingResponse:
    return stream(request, service(request).bus, CONSOLE)


class SandboxNdr(BaseModel):
    reason_code: str = "CUSTOMER_NOT_REACHABLE"
    language: str = "en"
    customer_name: str = Field("Test Customer", min_length=1, max_length=64)


@router.post("/sandbox/ndr")
async def sandbox_ndr(body: SandboxNdr, request: Request) -> dict[str, Any]:
    """Demo helper: create an NDR in the TMS sandbox and open its conversation right away."""
    settings = get_settings()
    if not settings.tms_api_key:
        raise HTTPException(400, "TMS_API_KEY is not configured")
    if body.reason_code not in REASONS:
        raise HTTPException(422, f"reason_code must be one of {REASONS}")
    svc = service(request)
    lang = {"hinglish": "hi", "tanglish": "ta"}.get(body.language, body.language)
    try:
        ndr = await svc.client_factory(settings.tms_api_key).create_sandbox_ndr(
            body.reason_code, lang, body.customer_name
        )
    except TmsError as exc:
        raise HTTPException(502, f"TMS: {type(exc).__name__}") from exc
    cid = await ingest(svc, ndr, settings.tms_api_key, "sandbox")
    if cid is None:
        raise HTTPException(502, "could not open the conversation")
    return {"conversation_id": cid, "awb": ndr.get("awb"), "chat_url": f"/chat/{cid}"}
