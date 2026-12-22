"""Customer-facing web chat (the WhatsApp stand-in).

The conversation id is a random 128-bit value and works as the link's secret; a production
channel would sign it. The customer sees their own words unmasked: it is their conversation.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select

from app.agent.brands import policy_for
from app.agent.service import ConversationService, NotFound
from app.api.sse import stream
from app.bus import conv_topic
from app.models import Conversation, ConvState, Message, Shipment

router = APIRouter(prefix="/api/chat", tags=["chat"])


class SendIn(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


def _svc(request: Request) -> ConversationService:
    svc: ConversationService = request.app.state.service
    return svc


def _msg(m: Message) -> dict[str, Any]:
    return {
        "id": m.id,
        "seq": m.seq,
        "from": m.sender,  # customer | bot | agent
        "text": m.text_enc,
        "ts": m.created_at.isoformat(),
    }


@router.get("/{conversation_id}")
async def get_chat(conversation_id: str, request: Request) -> dict[str, Any]:
    svc = _svc(request)
    async with svc.sm() as s:
        conv = await s.get(Conversation, conversation_id)
        if conv is None:
            raise HTTPException(404, "conversation not found")
        shp = await s.get(Shipment, conv.shipment_id)
        assert shp is not None
        msgs = (
            (
                await s.execute(
                    select(Message).where(Message.conversation_id == conversation_id).order_by(Message.seq)
                )
            )
            .scalars()
            .all()
        )
        changed = False
        for m in msgs:  # the page shows them: mark our messages read
            if m.direction == "out" and m.status != "read":
                m.status, changed = "read", True
        if changed:
            await s.commit()
        return {
            "id": conv.id,
            "brand": policy_for(conv.brand).display_name,
            "item": shp.item_name,
            "amount": shp.cod_amount,
            "awb": conv.awb,
            "language": conv.language,
            "state": conv.state,
            "with_human": conv.state == ConvState.HUMAN,
            "opted_out": conv.state == ConvState.OPTED_OUT,
            "messages": [_msg(m) for m in msgs],
        }


@router.post("/{conversation_id}/messages")
async def send(conversation_id: str, body: SendIn, request: Request) -> dict[str, Any]:
    try:
        replies = await _svc(request).message(conversation_id, body.text)
    except NotFound as exc:
        raise HTTPException(404, "conversation not found") from exc
    return {"messages": [{"text": r.text} for r in replies]}


@router.get("/{conversation_id}/events")
async def events(conversation_id: str, request: Request) -> StreamingResponse:
    svc = _svc(request)
    async with svc.sm() as s:
        if await s.get(Conversation, conversation_id) is None:
            raise HTTPException(404, "conversation not found")
    return stream(request, svc.bus, conv_topic(conversation_id))
