"""Grader test hooks (ADR-013). Mounted only when EVAL_HOOKS_ENABLED=true.

Contract (frozen):
  POST /api/eval/conversations                 {"awb", "tms_api_key"} -> {"conversation_id", "messages": [{"text"}]}
  POST /api/eval/conversations/{id}/messages   {"text"}               -> {"messages": [{"text"}]}
The second call returns only after the agent has acted, including any TMS write-back.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.agent.service import ConversationService, NotFound, UpstreamError

router = APIRouter(prefix="/api/eval", tags=["eval"])


class StartBody(BaseModel):
    awb: str = Field(min_length=1, max_length=64)
    tms_api_key: str = Field(min_length=1, max_length=256)


class MessageBody(BaseModel):
    text: str = Field(max_length=4000)


def _svc(request: Request) -> ConversationService:
    svc: ConversationService = request.app.state.service
    return svc


@router.post("/conversations")
async def start_conversation(body: StartBody, request: Request) -> dict[str, Any]:
    try:
        cid, replies = await _svc(request).start(body.awb, body.tms_api_key, source="eval")
    except NotFound as exc:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": f"No NDR for AWB {exc}"}) from exc
    except UpstreamError as exc:
        status = 401 if exc.status == 401 else 502
        raise HTTPException(status, detail={"code": exc.code, "message": "TMS request failed"}) from exc
    return {"conversation_id": cid, "messages": [{"text": r.text} for r in replies]}


@router.post("/conversations/{conversation_id}/messages")
async def post_message(conversation_id: str, body: MessageBody, request: Request) -> dict[str, Any]:
    try:
        replies = await _svc(request).message(conversation_id, body.text)
    except NotFound as exc:
        raise HTTPException(404, detail={"code": "NOT_FOUND", "message": "No such conversation"}) from exc
    return {"messages": [{"text": r.text} for r in replies]}
