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
import datetime as dt
import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app import clock, followup
from app.agent import pii
from app.agent.address import parse_address
from app.agent.brands import policy_for
from app.agent.engine import Engine, ShipmentInfo, Turn, flow_for
from app.agent.llm import LlmProvider, LlmUsage, build_provider, cost_inr
from app.agent.text import script_for
from app.bus import Bus
from app.config import Settings, get_settings
from app.db import awb_lock
from app.models import TERMINAL_STATES, Conversation, ConvState, Event, LlmCall, Message, Shipment
from app.tms.client import TmsClient, get_client
from app.tms.errors import TmsError
from app.tms.writes import WriteExecutor, WriteResult

log = logging.getLogger(__name__)

_current_conv: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_conv", default=None)


class NotFound(Exception):
    pass


class Conflict(Exception):
    """The request does not fit the conversation's state (e.g. messaging an opted-out customer)."""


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
        bus: Bus | None = None,
    ) -> None:
        self.sm = sm
        self.settings = settings or get_settings()
        self.llm = llm
        self.client_factory = client_factory
        self.bus = bus or Bus()
        self._locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()

    # ------------------------------------------------------------------ setup

    @classmethod
    def from_settings(
        cls, sm: async_sessionmaker[AsyncSession], settings: Settings | None = None
    ) -> ConversationService:
        s = settings or get_settings()
        svc = cls(sm, settings=s)
        if (llm := build_provider(s, sink=svc._record_llm)) is not None:
            svc.llm = llm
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
                    cost_inr=cost_inr(
                        u.model,
                        u.tokens_in,
                        u.tokens_out,
                        self.settings.usd_inr,
                        (self.settings.llm_price_usd_in, self.settings.llm_price_usd_out),
                    ),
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
        """Open (or return) the conversation for an AWB, reading the NDR from the TMS."""
        awb = awb.strip()
        client = self.client_factory(api_key)
        async with awb_lock(f"start:{client.tenant_fp}:{awb}"):
            if (found := await self._existing(client.tenant_fp, awb)) is not None:
                return found
            try:
                ndr = await client.get_ndr(awb)
                shp = await client.get_shipment(awb)
            except TmsError as exc:
                raise _upstream(exc) from exc
            if ndr is None:
                raise NotFound(awb)
            return await self._open(ndr, shp, client, api_key, source)

    async def start_from_ndr(
        self, ndr: dict[str, Any], api_key: str, *, source: str
    ) -> tuple[str, list[Reply]]:
        """Open a conversation for an NDR we already hold (poller, webhook, sandbox button)."""
        awb = str(ndr.get("awb") or "").strip()
        if not awb:
            raise NotFound("NDR without an AWB")
        client = self.client_factory(api_key)
        async with awb_lock(f"start:{client.tenant_fp}:{awb}"):
            if (found := await self._existing(client.tenant_fp, awb)) is not None:
                return found
            try:
                shp = await client.get_shipment(awb)
            except TmsError as exc:
                raise _upstream(exc) from exc
            return await self._open(ndr, shp, client, api_key, source)

    async def _existing(self, tenant_fp: str, awb: str) -> tuple[str, list[Reply]] | None:
        async with self.sm() as s:
            existing = (
                await s.execute(
                    select(Conversation)
                    .where(Conversation.awb == awb, Conversation.tenant_fp == tenant_fp)
                    .order_by(Conversation.created_at.desc())
                    .limit(1)
                )
            ).scalar_one_or_none()
            if existing is not None and existing.state not in TERMINAL_STATES | {ConvState.HUMAN}:
                return existing.id, await self._bot_messages(s, existing.id)
        return None

    async def _open(
        self, ndr: dict[str, Any], shp: dict[str, Any], client: TmsClient, api_key: str, source: str
    ) -> tuple[str, list[Reply]]:
        awb = str(ndr.get("awb")).strip()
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
                script=script_for(turn.lang),
                context=turn.ctx,
                last_bot_at=clock.now() if turn.replies else None,
            )
            if turn.state == ConvState.OPTED_OUT:
                conv.outcome = "opted_out"
            s.add(conv)
            await s.flush()
            await self._persist_turn(s, conv, turn, engine, seq0=0)
            await s.commit()
            cid = conv.id
        self.bus.conversation_changed(cid, "created")
        return cid, [Reply(t, src) for t, src in zip(turn.replies, turn.sources, strict=True)]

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
            conv, shipment = await self._load(s, conversation_id)
            state, ctx, lang = conv.state, dict(conv.context or {}), conv.language
            engine = self._build_engine(_info_from_row(shipment), conv, llm=self.llm)
        masked = pii.mask(text, **_known_with_message(engine, ctx, text))
        inbound_id = await self._store_inbound(conversation_id, text, masked)
        turn = await engine.handle(state, ctx, lang, text, masked)
        # re-mask the inbound copy with everything now known (e.g. the address it just gave)
        remasked = pii.mask(text, **_known_with_message(engine, turn.ctx, text))
        await self._store_turn(
            conversation_id, turn, engine, remask=(inbound_id, remasked) if remasked != masked else None
        )
        return [Reply(t, src) for t, src in zip(turn.replies, turn.sources, strict=True)]

    async def _store_inbound(self, conversation_id: str, text: str, masked: str) -> str:
        async with self.sm() as s:
            conv = await self._get(s, conversation_id)
            msg = Message(
                conversation_id=conversation_id,
                seq=await self._next_seq(s, conversation_id),
                direction="in",
                sender="customer",
                text_enc=text,
                masked_text=masked,
            )
            s.add(msg)
            conv.last_customer_at = clock.now()
            if conv.needs_human_reason == "no_reply":  # they came back: off the desk queue
                conv.needs_human, conv.needs_human_reason = False, None
            await s.commit()
            msg_id = msg.id
        self.bus.conversation_changed(conversation_id)
        return msg_id

    async def _store_turn(
        self, conversation_id: str, turn: Turn, engine: Engine, *, remask: tuple[str, str] | None = None
    ) -> None:
        async with self.sm() as s:
            conv = await self._get(s, conversation_id)
            if remask is not None:
                inbound = await s.get(Message, remask[0])
                if inbound is not None:
                    inbound.masked_text = remask[1]
            await self._persist_turn(s, conv, turn, engine, seq0=await self._next_seq(s, conversation_id))
            await s.commit()
        self.bus.conversation_changed(conversation_id)

    # ------------------------------------------------------------------ scheduler

    async def remind(self, conversation_id: str, cutoff: dt.datetime) -> bool:
        """Send the single reminder if the conversation still qualifies. Returns True if sent."""
        async with self._lock(conversation_id):
            async with self.sm() as s:
                conv, shipment = await self._load(s, conversation_id)
                if not followup.reminder_due(conv, cutoff):
                    return False
                engine = self._build_engine(_info_from_row(shipment), conv)
                turn = engine.reminder(conv.state, dict(conv.context or {}), conv.language)
                await self._persist_turn(s, conv, turn, engine, seq0=await self._next_seq(s, conversation_id))
                conv.reminder_sent_at = clock.now()
                await s.commit()
        self.bus.conversation_changed(conversation_id)
        return True

    async def close_no_reply(self, conversation_id: str, cutoff: dt.datetime) -> bool:
        """No answer after the reminder: close and put it on the desk queue (never silently)."""
        async with self._lock(conversation_id):
            async with self.sm() as s:
                conv = await self._get(s, conversation_id)
                if not followup.silent(conv, cutoff):
                    return False
                s.add(_event(conv, "state.changed", {"from": conv.state, "to": ConvState.CLOSED_NO_REPLY}))
                s.add(_event(conv, "handoff", {"reason": "no_reply"}))
                conv.state = ConvState.CLOSED_NO_REPLY
                conv.outcome = conv.outcome or "no_reply"
                conv.needs_human, conv.needs_human_reason = True, "no_reply"
                conv.version = (conv.version or 0) + 1
                await s.commit()
        self.bus.conversation_changed(conversation_id)
        return True

    # ------------------------------------------------------------------ deferred writes

    async def resume(self, conversation_id: str) -> bool:
        """The drainer finished a deferred write: tell the customer and close the turn.
        Re-running the steps is safe: every confirmed step returns `already` without a request."""
        async with self._lock(conversation_id):
            token = _current_conv.set(conversation_id)
            try:
                async with self.sm() as s:
                    conv, shipment = await self._load(s, conversation_id)
                    if conv.state != ConvState.EXECUTING:
                        return False
                    state, ctx, lang = conv.state, dict(conv.context or {}), conv.language
                    engine = self._build_engine(_info_from_row(shipment), conv)
                turn = await engine.resume(state, ctx, lang)
                if turn.state == ConvState.EXECUTING:
                    return False  # not settled yet; the drainer will call again
                await self._store_turn(conversation_id, turn, engine)
                return True
            finally:
                _current_conv.reset(token)

    # ------------------------------------------------------------------ desk

    async def takeover(self, conversation_id: str, agent: str) -> None:
        async with self._lock(conversation_id):
            async with self.sm() as s:
                conv = await self._get(s, conversation_id)
                if conv.state == ConvState.HUMAN:
                    if conv.human_owner != agent:
                        s.add(
                            _event(conv, "human.takeover", {"agent": agent, "from_agent": conv.human_owner})
                        )
                        conv.human_owner = agent
                        await s.commit()
                else:
                    s.add(_event(conv, "human.takeover", {"agent": agent, "from_state": conv.state}))
                    s.add(_event(conv, "state.changed", {"from": conv.state, "to": ConvState.HUMAN}))
                    conv.state_before_human, conv.state = conv.state, ConvState.HUMAN
                    conv.human_owner = agent
                    conv.needs_human, conv.needs_human_reason = False, None
                    conv.version = (conv.version or 0) + 1
                    await s.commit()
        self.bus.conversation_changed(conversation_id)

    async def handback(self, conversation_id: str, agent: str) -> None:
        async with self._lock(conversation_id):
            async with self.sm() as s:
                conv = await self._get(s, conversation_id)
                if conv.state != ConvState.HUMAN:
                    raise Conflict("not in human hands")
                # EXECUTING goes back as is: its pending writes are re-driven on the next message
                back = conv.state_before_human or ConvState.COLLECTING
                s.add(_event(conv, "human.handback", {"agent": agent, "to_state": back}))
                s.add(_event(conv, "state.changed", {"from": ConvState.HUMAN, "to": back}))
                conv.state, conv.state_before_human, conv.human_owner = back, None, None
                conv.version = (conv.version or 0) + 1
                await s.commit()
        self.bus.conversation_changed(conversation_id)

    async def agent_message(self, conversation_id: str, text: str, agent: str) -> None:
        text = (text or "").strip()[:2000]
        if not text:
            raise Conflict("empty message")
        async with self._lock(conversation_id):
            async with self.sm() as s:
                conv, _ = await self._load(s, conversation_id)
                if conv.state == ConvState.OPTED_OUT or (conv.state_before_human == ConvState.OPTED_OUT):
                    raise Conflict("customer opted out: no more messages")
                if conv.state != ConvState.HUMAN or conv.human_owner != agent:
                    raise Conflict("take over the conversation first")
                engine = self._build_engine(_info_from_row(conv.shipment), conv)
                s.add(
                    Message(
                        conversation_id=conv.id,
                        seq=await self._next_seq(s, conversation_id),
                        direction="out",
                        sender="agent",
                        text_enc=text,
                        masked_text=pii.mask(text, **engine.known_pii(dict(conv.context or {}))),
                        lang=conv.language,
                        script=conv.script,
                        source="human",
                    )
                )
                s.add(_event(conv, "human.message", {"agent": agent}))
                conv.last_bot_at = clock.now()
                await s.commit()
        self.bus.conversation_changed(conversation_id)

    @staticmethod
    async def _get(s: AsyncSession, conversation_id: str) -> Conversation:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise NotFound(conversation_id)
        return conv

    @staticmethod
    async def _load(s: AsyncSession, conversation_id: str) -> tuple[Conversation, Shipment]:
        """The conversation and its shipment, in one query."""
        conv = await s.get(Conversation, conversation_id, options=[joinedload(Conversation.shipment)])
        if conv is None:
            raise NotFound(conversation_id)
        return conv, conv.shipment

    def _build_engine(
        self, info: ShipmentInfo, conv: Conversation, *, llm: LlmProvider | None = None
    ) -> Engine:
        """llm=None for work outside a customer message (reminders, resumes, masking desk text)."""
        client = self.client_factory(conv.tms_api_key_enc or self.settings.tms_api_key)
        policy = policy_for(info.brand)
        info.display_brand = policy.display_name
        return Engine(
            info,
            policy,
            _TmsActions(WriteExecutor(self.sm, client), client, conv.awb, conv.id),
            now_ist=clock.now_ist(),
            llm=llm,
            nlg=self.settings.llm_nlg_enabled,
        )

    # ------------------------------------------------------------------ persistence

    async def _persist_turn(
        self, s: AsyncSession, conv: Conversation, turn: Turn, engine: Engine, *, seq0: int
    ) -> None:
        prev_state = conv.state
        known = engine.known_pii(turn.ctx)
        for i, (reply, src) in enumerate(zip(turn.replies, turn.sources, strict=True)):
            s.add(
                Message(
                    conversation_id=conv.id,
                    seq=seq0 + i,
                    direction="out",
                    sender="bot",
                    text_enc=reply,
                    masked_text=pii.mask(reply, **known),
                    lang=turn.lang,
                    script=script_for(turn.lang),
                    source=src,
                )
            )
        if turn.replies:
            conv.last_bot_at = clock.now()
        for type_, payload in turn.events:
            s.add(_event(conv, type_, payload))
        if turn.state != prev_state:
            s.add(_event(conv, "state.changed", {"from": prev_state, "to": turn.state}))
        conv.state = turn.state
        conv.context = turn.ctx
        conv.language = turn.lang
        conv.script = script_for(turn.lang)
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


def _event(conv: Conversation, type_: str, payload: dict[str, Any]) -> Event:
    return Event(conversation_id=conv.id, awb=conv.awb, type=type_, payload=payload)


def _upstream(exc: TmsError) -> Exception:
    status = getattr(exc, "status", None)
    if status == 404:
        return NotFound(str(exc))
    return UpstreamError(getattr(exc, "code", type(exc).__name__), str(exc), status)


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
