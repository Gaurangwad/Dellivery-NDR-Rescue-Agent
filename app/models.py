"""Database schema (SQLAlchemy 2). See docs/decisions.md for the why.

PII lives only in `EncryptedString` columns (`*_enc`). Everything in `events`, `tms_calls`
and `llm_calls` is masked or fingerprinted.
"""

from __future__ import annotations

import datetime as dt
import uuid
from enum import StrEnum
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app import clock
from app.crypto import EncryptedString


def _uuid() -> str:
    return uuid.uuid4().hex


def _now() -> dt.datetime:
    return clock.now()


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON, list[Any]: JSON}


class ConvState(StrEnum):
    OPENED = "OPENED"
    COLLECTING = "COLLECTING"
    CONFIRMING = "CONFIRMING"
    EXECUTING = "EXECUTING"
    RESOLVED = "RESOLVED"
    RTO_CONFIRMED = "RTO_CONFIRMED"
    OPTED_OUT = "OPTED_OUT"
    CLOSED_ABUSE = "CLOSED_ABUSE"
    CLOSED_NO_REPLY = "CLOSED_NO_REPLY"
    HUMAN = "HUMAN"


TERMINAL_STATES = frozenset(
    {
        ConvState.RESOLVED,
        ConvState.RTO_CONFIRMED,
        ConvState.OPTED_OUT,
        ConvState.CLOSED_ABUSE,
        ConvState.CLOSED_NO_REPLY,
    }
)


class OutboxStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    CONFIRMED = "confirmed"
    FAILED = "failed"


class Brand(Base):
    __tablename__ = "brands"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # slug, e.g. "wakefit"
    display_name: Mapped[str] = mapped_column(String(128))
    config: Mapped[dict[str, Any]] = mapped_column(default=dict)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Shipment(Base):
    """One NDR occurrence for an AWB (an AWB can fail more than once: unique on awb + ndr_id)."""

    __tablename__ = "shipments"
    __table_args__ = (UniqueConstraint("awb", "ndr_id", name="uq_shipment_awb_ndr"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    tenant_fp: Mapped[str] = mapped_column(String(16), index=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    ndr_id: Mapped[str] = mapped_column(String(64))
    brand: Mapped[str] = mapped_column(String(128), index=True)
    reason_code: Mapped[str] = mapped_column(String(64), index=True)
    courier_remark: Mapped[str] = mapped_column(String(256), default="")
    attempt_no: Mapped[int] = mapped_column(Integer, default=1)
    attempted_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    payment_mode: Mapped[str] = mapped_column(String(32), default="COD")
    cod_amount: Mapped[int] = mapped_column(Integer, default=0)
    item_name: Mapped[str] = mapped_column(String(256), default="")
    preferred_language: Mapped[str | None] = mapped_column(String(16))
    city: Mapped[str] = mapped_column(String(128), default="")
    pincode: Mapped[str] = mapped_column(String(16), default="")
    # raw PII, encrypted at rest
    customer_name_enc: Mapped[str | None] = mapped_column(EncryptedString)
    phone_enc: Mapped[str | None] = mapped_column(EncryptedString)
    address_line1_enc: Mapped[str | None] = mapped_column(EncryptedString)
    landmark_enc: Mapped[str | None] = mapped_column(EncryptedString)
    tms_status: Mapped[str] = mapped_column(String(32), default="NDR")
    source: Mapped[str] = mapped_column(String(16), default="poll")  # poll | webhook | eval | sandbox
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)

    conversations: Mapped[list[Conversation]] = relationship(back_populates="shipment")


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (Index("ix_conv_state_updated", "state", "updated_at"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    shipment_id: Mapped[str] = mapped_column(ForeignKey("shipments.id"), index=True)
    awb: Mapped[str] = mapped_column(String(64), index=True)
    tenant_fp: Mapped[str] = mapped_column(String(16))
    tms_api_key_enc: Mapped[str | None] = mapped_column(EncryptedString)  # per-conversation key (eval hooks)
    brand: Mapped[str] = mapped_column(String(128), index=True)
    flow: Mapped[str] = mapped_column(String(32))
    state: Mapped[str] = mapped_column(String(24), default=ConvState.OPENED, index=True)
    state_before_human: Mapped[str | None] = mapped_column(String(24))
    language: Mapped[str] = mapped_column(String(16), default="en")
    script: Mapped[str] = mapped_column(String(16), default="latin")
    # slots collected so far, the pending readback, counters (masked values only)
    context: Mapped[dict[str, Any]] = mapped_column(default=dict)
    outcome: Mapped[str | None] = mapped_column(String(32), index=True)
    needs_human: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    needs_human_reason: Mapped[str | None] = mapped_column(String(64))
    human_owner: Mapped[str | None] = mapped_column(String(128))
    degraded: Mapped[bool] = mapped_column(
        Boolean, default=False
    )  # replied from templates (LLM down/blocked)
    reminder_sent_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_customer_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    last_bot_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    version: Mapped[int] = mapped_column(Integer, default=0)

    shipment: Mapped[Shipment] = relationship(back_populates="conversations")
    messages: Mapped[list[Message]] = relationship(back_populates="conversation", order_by="Message.seq")


class Message(Base):
    __tablename__ = "messages"
    __table_args__ = (UniqueConstraint("conversation_id", "seq", name="uq_message_seq"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    direction: Mapped[str] = mapped_column(String(4))  # in | out
    sender: Mapped[str] = mapped_column(String(16))  # customer | bot | agent | system
    text_enc: Mapped[str] = mapped_column(EncryptedString)  # raw text (may contain PII)
    masked_text: Mapped[str] = mapped_column(Text)
    lang: Mapped[str | None] = mapped_column(String(16))
    script: Mapped[str | None] = mapped_column(String(16))
    source: Mapped[str | None] = mapped_column(String(16))  # llm | template | human
    status: Mapped[str] = mapped_column(String(12), default="sent")  # sent | delivered | read
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)

    conversation: Mapped[Conversation] = relationship(back_populates="messages")


class Event(Base):
    """Per-shipment timeline. `payload` must only ever hold masked data."""

    __tablename__ = "events"
    __table_args__ = (Index("ix_event_conv_ts", "conversation_id", "ts"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    awb: Mapped[str | None] = mapped_column(String(64), index=True)
    type: Mapped[str] = mapped_column(String(48), index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(default=dict)
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Outbox(Base):
    """Every TMS write goes through here. The row is committed *before* the TMS call."""

    __tablename__ = "outbox"
    __table_args__ = (UniqueConstraint("awb", "action", "idem_key", name="uq_outbox_awb_action_key"),)

    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=_uuid)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    tenant_fp: Mapped[str] = mapped_column(String(16))
    awb: Mapped[str] = mapped_column(String(64), index=True)
    action: Mapped[str] = mapped_column(String(24))
    payload_enc: Mapped[str] = mapped_column(
        EncryptedString
    )  # exact JSON body sent to the TMS (may hold PII)
    payload_masked: Mapped[dict[str, Any]] = mapped_column(default=dict)
    idem_key: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(12), default=OutboxStatus.PENDING, index=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    last_error: Mapped[str | None] = mapped_column(Text)
    response_masked: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    confirmed_by: Mapped[str | None] = mapped_column(String(16))  # response | reconcile
    next_attempt_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class TmsCall(Base):
    __tablename__ = "tms_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    tenant_fp: Mapped[str] = mapped_column(String(16))
    outbox_id: Mapped[str | None] = mapped_column(String(32), index=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    awb: Mapped[str | None] = mapped_column(String(64), index=True)
    method: Mapped[str] = mapped_column(String(8))
    path: Mapped[str] = mapped_column(String(256))
    status: Mapped[int | None] = mapped_column(Integer)
    error: Mapped[str | None] = mapped_column(String(256))
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    idem_key: Mapped[str | None] = mapped_column(String(64))
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LlmCall(Base):
    __tablename__ = "llm_calls"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str | None] = mapped_column(String(32), index=True)
    purpose: Mapped[str] = mapped_column(String(16))  # nlu | nlg
    model: Mapped[str] = mapped_column(String(64))
    tokens_in: Mapped[int] = mapped_column(Integer, default=0)
    tokens_out: Mapped[int] = mapped_column(Integer, default=0)
    cost_inr: Mapped[float] = mapped_column(Float, default=0.0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    prompt_hash: Mapped[str] = mapped_column(String(16))
    ok: Mapped[bool] = mapped_column(Boolean, default=True)
    error: Mapped[str | None] = mapped_column(String(256))
    ts: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


class WebhookReceipt(Base):
    """Dedupe for inbound TMS webhooks/polls (awb + ndr_id), so either path can arrive first."""

    __tablename__ = "ndr_receipts"
    __table_args__ = (UniqueConstraint("awb", "ndr_id", name="uq_receipt_awb_ndr"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    awb: Mapped[str] = mapped_column(String(64))
    ndr_id: Mapped[str] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(16))
    received_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), default=_now)


__all__ = [
    "TERMINAL_STATES",
    "Base",
    "Brand",
    "ConvState",
    "Conversation",
    "Event",
    "LlmCall",
    "Message",
    "Outbox",
    "OutboxStatus",
    "Shipment",
    "TmsCall",
    "WebhookReceipt",
]
