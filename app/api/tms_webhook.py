"""Inbound TMS webhook (`ndr.created`). The poller remains the source of truth; this only makes
new NDRs arrive sooner. The TMS does not sign webhooks, so the URL carries a secret token."""

from __future__ import annotations

import hmac
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request

from app.agent.service import ConversationService
from app.config import get_settings
from app.ingest import from_webhook
from app.security import webhook_calls

router = APIRouter(prefix="/api/tms", tags=["tms"])


@router.post("/webhook/{token}", status_code=202)
async def webhook(token: str, request: Request, background: BackgroundTasks) -> dict[str, Any]:
    webhook_calls.check("tms")
    s = get_settings()
    if not s.tms_webhook_token or not hmac.compare_digest(token.encode(), s.tms_webhook_token.encode()):
        raise HTTPException(404, "not found")
    if not s.tms_api_key:
        raise HTTPException(503, "TMS_API_KEY is not configured")
    try:
        body = await request.json()
    except ValueError as exc:
        raise HTTPException(400, "body must be JSON") from exc
    svc: ConversationService = request.app.state.service
    background.add_task(from_webhook, svc, body, s.tms_api_key)  # answer fast; ingest after
    return {"accepted": True}
