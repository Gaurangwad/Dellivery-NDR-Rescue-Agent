"""Conversation service: persistence and orchestration around the engine.

One customer message is handled start-to-finish under a per-conversation lock: store the
inbound message (raw text encrypted, masked copy in clear), run the engine (which may call
the TMS through the outbox), store the replies, events and new state, then return the
replies. The eval hook returns only after this completes, so TMS write-back is done (or
explicitly deferred to the drainer) by the time the grader looks.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.agent import pii
from app.agent.address import parse_address
from app.agent.brands import policy_for
from app.agent.engine import Engine, ShipmentInfo, Turn, flow_for
from app.agent.llm import AnthropicProvider, LlmProvider, LlmUsage, cost_inr
from app.config import Settings, get_settings
from app.db import awb_lock
from app.models import TERMINAL_STATES, Conversation, ConvState, Event, LlmCall, Message, Shipment
from app.tms.client import TmsClient, get_client
from app.tms.errors import TmsError
from app.tms.writes import WriteExecutor, WriteResult

log = logging.getLogger(__name__)

_current_conv: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_conv", default=None)

SCRIPT_FOR = {"hi": "devanagari", "ta": "tamil"}


class NotFound(Exception):
    pass


class UpstreamError(Exception):
    def __init__(self, code: str, message: str, status: int | None = None) -> None:
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status = code, message, status


@dataclass
class Reply:
    text: str
    source: str = "template"


class _TmsActions:
    def __init__(self, executor: WriteExecutor, client: TmsClient, awb: str, conversation_id: str) -> None:
        self.executor, self.client, self.awb, self.cid = executor, client, awb, conversation_id

    async def write(self, action: str, payload: dict[str, Any]) -> WriteResult:
        return await self.executor.execute(
            awb=self.awb, action=action, payload=payload, conversation_id=self.cid
        )

    async def check_pincode(self, pincode: str) -> dict[str, Any] | None:
        try:
            return await self.client.pincode(pincode, budget_s=6.0)
        except TmsError as exc:  # unknown -> let the write's own validation decide
            log.warning("pincode check failed: %s", type(exc).__name__)
            return None


class ConversationService:
    def __init__(
        self,
        sm: async_sessionmaker[AsyncSession],
        *,
        settings: Settings | None = None,
        llm: LlmProvider | None = None,
        client_factory: Callable[[str], TmsClient] = get_client,
    ) -> None:
        self.sm = sm
        self.settings = settings or get_settings()
        self.llm = llm
        self.client_factory = client_factory
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    # ------------------------------------------------------------------ setup

    @classmethod
    def from_settings(
        cls, sm: async_sessionmaker[AsyncSession], settings: Settings | None = None
    ) -> ConversationService:
        s = settings or get_settings()
        svc = cls(sm, settings=s)
        if s.llm_enabled and (s.anthropic_api_key or s.llm_use_profile):
            svc.llm = AnthropicProvider(
                s.anthropic_api_key or None,
                model_nlu=s.llm_model_nlu,
                model_nlg=s.llm_model_nlg,
                timeout_s=s.llm_timeout_s,
                sink=svc._record_llm,
                nlg_enabled=s.llm_nlg_enabled,
            )
        return svc

    async def _record_llm(self, u: LlmUsage) -> None:
        async with self.sm() as s:
            s.add(
                LlmCall(
                    conversation_id=_current_conv.get(),
                    purpose=u.purpose,
                    model=u.model,
                    tokens_in=u.tokens_in,
                    tokens_out=u.tokens_out,
                    cost_inr=cost_inr(u.model, u.tokens_in, u.tokens_out, self.settings.usd_inr),
                    latency_ms=u.latency_ms,
                    prompt_hash=u.prompt_hash,
                    ok=u.ok,
                    error=u.error,
                )
            )
            await s.commit()

    def _lock(self, key: str) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[key] = lock
        return lock

    # ------------------------------------------------------------------ start

    async def start(self, awb: str, api_key: str, *, source: str = "eval") -> tuple[str, list[Reply]]:
        awb = awb.strip()
        client = self.client_factory(api_key)
        async with awb_lock(f"start:{client.tenant_fp}:{awb}"):
            async with self.sm() as s:
                existing = (
                    await s.execute(
                        select(Conversation)
                        .where(Conversation.awb == awb, Conversation.tenant_fp == client.tenant_fp)
                        .order_by(Conversation.created_at.desc())
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if existing is not None and existing.state not in TERMINAL_STATES | {ConvState.HUMAN}:
                    msgs = await self._bot_messages(s, existing.id)
                    return existing.id, msgs
            try:
                ndr = await client.get_ndr(awb)
                shp = await client.get_shipment(awb)
            except TmsError as exc:
                status = getattr(exc, "status", None)
                if status == 404:
                    raise NotFound(awb) from exc
                raise UpstreamError(getattr(exc, "code", type(exc).__name__), str(exc), status) from exc
            if ndr is None:
                raise NotFound(awb)
            info = _shipment_info(ndr, shp)
            policy = policy_for(info.brand)
            info.display_brand = policy.display_name
            engine = Engine(info, policy, _NoActions(), now_ist=clock.now_ist())
            turn = engine.opening()
            async with self.sm() as s:
                shipment = (
                    await s.execute(
                        select(Shipment).where(Shipment.awb == awb, Shipment.ndr_id == str(ndr.get("ndr_id")))
                    )
                ).scalar_one_or_none()
                if shipment is None:
                    shipment = _shipment_row(ndr, shp, client.tenant_fp, source)
                    s.add(shipment)
                    await s.flush()
                conv = Conversation(
                    shipment_id=shipment.id,
                    awb=awb,
                    tenant_fp=client.tenant_fp,
                    tms_api_key_enc=api_key,
                    brand=info.brand,
                    flow=flow_for(info.reason_code, info.courier_remark),
                    state=turn.state,
                    language=turn.lang,
                    script=SCRIPT_FOR.get(turn.lang, "latin"),
                    context=turn.ctx,
                    last_bot_at=clock.now() if turn.replies else None,
                )
                if turn.state == ConvState.OPTED_OUT:
                    conv.outcome = "opted_out"
                s.add(conv)
                await s.flush()
                await self._persist_turn(s, conv, turn, engine, seq0=0)
                await s.commit()
                return conv.id, [Reply(t, src) for t, src in zip(turn.replies, turn.sources, strict=True)]

    # ------------------------------------------------------------------ message

    async def message(self, conversation_id: str, text: str) -> list[Reply]:
        async with self._lock(conversation_id):
            token = _current_conv.set(conversation_id)
            try:
                return await self._message(conversation_id, text)
            finally:
                _current_conv.reset(token)

    async def _message(self, conversation_id: str, text: str) -> list[Reply]:
        text = (text or "").strip()[:2000]
        async with self.sm() as s:
            conv = await s.get(Conversation, conversation_id)
            if conv is None:
                raise NotFound(conversation_id)
            shipment = await s.get(Shipment, conv.shipment_id)
            assert shipment is not None
            api_key = conv.tms_api_key_enc or self.settings.tms_api_key
            state, ctx, lang = conv.state, dict(conv.context or {}), conv.language
            awb = conv.awb
            info = _info_from_row(shipment)

        client = self.client_factory(api_key)
        policy = policy_for(info.brand)
        info.display_brand = policy.display_name
        executor = WriteExecutor(self.sm, client)
        engine = Engine(
            info,
            policy,
            _TmsActions(executor, client, awb, conversation_id),
            now_ist=clock.now_ist(),
            llm=self.llm,
            nlg=self.settings.llm_nlg_enabled,
        )
        masked = pii.mask(text, **_known_with_message(engine, ctx, text))
        async with self.sm() as s:
            conv = await s.get(Conversation, conversation_id)
            assert conv is not None
            seq = await self._next_seq(s, conversation_id)
            s.add(
                Message(
                    conversation_id=conversation_id,
                    seq=seq,
                    direction="in",
                    sender="customer",
                    text_enc=text,
                    masked_text=masked,
                )
            )
            conv.last_customer_at = clock.now()
            await s.commit()

        turn = await engine.handle(state, ctx, lang, text, masked)

        async with self.sm() as s:
            conv = await s.get(Conversation, conversation_id)
            assert conv is not None
            # re-mask the inbound copy with everything now known (e.g. the address it just gave)
            remasked = pii.mask(text, **_known_with_message(engine, turn.ctx, text))
            if remasked != masked:
                inbound = (
                    await s.execute(
                        select(Message)
                        .where(Message.conversation_id == conversation_id, Message.direction == "in")
                        .order_by(Message.seq.desc())
                        .limit(1)
                    )
                ).scalar_one()
                inbound.masked_text = remasked
            await self._persist_turn(s, conv, turn, engine, seq0=await self._next_seq(s, conversation_id))
            await s.commit()
        return [Reply(t, src) for t, src in zip(turn.replies, turn.sources, strict=True)]

    # ------------------------------------------------------------------ persistence

    async def _persist_turn(
        self, s: AsyncSession, conv: Conversation, turn: Turn, engine: Engine, *, seq0: int
    ) -> None:
        prev_state = conv.state
        for i, (reply, src) in enumerate(zip(turn.replies, turn.sources, strict=True)):
            s.add(
                Message(
                    conversation_id=conv.id,
                    seq=seq0 + i,
                    direction="out",
                    sender="bot",
                    text_enc=reply,
                    masked_text=pii.mask(reply, **engine.known_pii(turn.ctx)),
                    lang=turn.lang,
                    script=SCRIPT_FOR.get(turn.lang, "latin"),
                    source=src,
                )
            )
        if turn.replies:
            conv.last_bot_at = clock.now()
        for type_, payload in turn.events:
            s.add(Event(conversation_id=conv.id, awb=conv.awb, type=type_, payload=payload))
        if turn.state != prev_state:
            s.add(
                Event(
                    conversation_id=conv.id,
                    awb=conv.awb,
                    type="state.changed",
                    payload={"from": prev_state, "to": turn.state},
                )
            )
        conv.state = turn.state
        conv.context = turn.ctx
        conv.language = turn.lang
        conv.script = SCRIPT_FOR.get(turn.lang, "latin")
        if turn.outcome:
            conv.outcome = turn.outcome
            if turn.state in TERMINAL_STATES and conv.resolved_at is None:
                conv.resolved_at = clock.now()
        if turn.needs_human is not None:
            conv.needs_human = turn.needs_human
            conv.needs_human_reason = turn.human_reason if turn.needs_human else None
        conv.version = (conv.version or 0) + 1

    @staticmethod
    async def _next_seq(s: AsyncSession, conversation_id: str) -> int:
        cur = (
            await s.execute(select(func.max(Message.seq)).where(Message.conversation_id == conversation_id))
        ).scalar_one()
        return int(cur) + 1 if cur is not None else 0

    @staticmethod
    async def _bot_messages(s: AsyncSession, conversation_id: str) -> list[Reply]:
        rows = (
            await s.execute(
                select(Message)
                .where(Message.conversation_id == conversation_id, Message.direction == "out")
                .order_by(Message.seq)
            )
        ).scalars()
        return [Reply(m.text_enc, m.source or "template") for m in rows]


def _known_with_message(engine: Engine, ctx: dict[str, Any], text: str) -> dict[str, list[str]]:
    """Known PII plus any address in this very message (masked before the engine sees it)."""
    known = engine.known_pii(ctx)
    parts = parse_address(text, expecting=True)
    if parts is not None:
        if parts.line1:
            known["address_bits"].append(parts.line1)
        if parts.landmark:
            known["landmarks"].append(parts.landmark)
    return known


class _NoActions:
    async def write(self, action: str, payload: dict[str, Any]) -> WriteResult:  # pragma: no cover
        raise RuntimeError("no writes during the opening")

    async def check_pincode(self, pincode: str) -> dict[str, Any] | None:  # pragma: no cover
        return None


# ---------------------------------------------------------------------- mapping


def _shipment_info(ndr: dict[str, Any], shp: dict[str, Any]) -> ShipmentInfo:
    cust = ndr.get("customer") or {}
    addr = dict(ndr.get("address") or {})
    addr.update({k: v for k, v in (shp.get("address") or {}).items() if v})
    items = ndr.get("items") or [{}]
    return ShipmentInfo(
        awb=str(ndr.get("awb")),
        brand=str(ndr.get("brand") or ""),
        display_brand=str(ndr.get("brand") or ""),
        reason_code=str(ndr.get("reason_code") or ""),
        courier_remark=str(ndr.get("courier_remark") or ""),
        cod_amount=int(ndr.get("cod_amount") or shp.get("cod_amount") or 0),
        item=str(items[0].get("name") or ""),
        customer_name=str(cust.get("name") or ""),
        city=str(addr.get("city") or ""),
        pincode=str(addr.get("pincode") or ""),
        line1=str(addr.get("line1") or ""),
        landmark=addr.get("landmark") or None,
        phone=str(cust.get("phone") or ""),
        preferred_language=(
            str(cust["preferred_language"]).lower() if cust.get("preferred_language") else None
        ),
        opted_out=bool(shp.get("opted_out")),
        tms_status=str(shp.get("status") or "NDR"),
    )


def _shipment_row(ndr: dict[str, Any], shp: dict[str, Any], tenant_fp: str, source: str) -> Shipment:
    info = _shipment_info(ndr, shp)
    return Shipment(
        tenant_fp=tenant_fp,
        awb=info.awb,
        ndr_id=str(ndr.get("ndr_id") or ""),
        brand=info.brand,
        reason_code=info.reason_code,
        courier_remark=info.courier_remark,
        attempt_no=int(ndr.get("attempt_no") or 1),
        payment_mode=str(shp.get("payment_mode") or ndr.get("payment_mode") or "COD"),
        cod_amount=info.cod_amount,
        item_name=info.item,
        preferred_language=info.preferred_language,
        city=info.city,
        pincode=info.pincode,
        customer_name_enc=info.customer_name,
        phone_enc=info.phone,
        address_line1_enc=info.line1,
        landmark_enc=info.landmark,
        tms_status=info.tms_status,
        source=source,
    )


def _info_from_row(row: Shipment) -> ShipmentInfo:
    return ShipmentInfo(
        awb=row.awb,
        brand=row.brand,
        display_brand=row.brand,
        reason_code=row.reason_code,
        courier_remark=row.courier_remark,
        cod_amount=row.cod_amount,
        item=row.item_name,
        customer_name=row.customer_name_enc or "",
        city=row.city,
        pincode=row.pincode,
        line1=row.address_line1_enc or "",
        landmark=row.landmark_enc,
        phone=row.phone_enc or "",
        preferred_language=row.preferred_language,
        tms_status=row.tms_status,
    )
