"""Shared request helpers for the API routers."""

from __future__ import annotations

from fastapi import Request

from app.agent.service import ConversationService


def service(request: Request) -> ConversationService:
    """The app's one ConversationService (installed at startup, or by a test)."""
    svc: ConversationService = request.app.state.service
    return svc
