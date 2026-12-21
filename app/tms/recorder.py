"""Persist every TMS attempt to `tms_calls` and the shipment timeline (masked; no keys)."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Event, TmsCall
from app.tms.client import CallRecord, Observer


def db_observer(sm: async_sessionmaker[AsyncSession]) -> Observer:
    async def record(rec: CallRecord) -> None:
        ctx = rec.ctx or {}
        async with sm() as s:
            s.add(
                TmsCall(
                    tenant_fp=rec.tenant_fp,
                    outbox_id=ctx.get("outbox_id"),
                    conversation_id=ctx.get("conversation_id"),
                    awb=ctx.get("awb"),
                    method=rec.method,
                    path=rec.path,
                    status=rec.status,
                    error=rec.error,
                    latency_ms=rec.latency_ms,
                    attempt=rec.attempt,
                    idem_key=rec.idem_key,
                )
            )
            if ctx.get("awb") or ctx.get("conversation_id"):
                kind = (
                    "tms.response"
                    if rec.status and rec.status < 300
                    else ("tms.retry" if rec.retry_in_s is not None else "tms.error")
                )
                s.add(
                    Event(
                        conversation_id=ctx.get("conversation_id"),
                        awb=ctx.get("awb"),
                        type=kind,
                        payload={
                            "method": rec.method,
                            "path": rec.path,
                            "status": rec.status,
                            "error": rec.error,
                            "attempt": rec.attempt,
                            "latency_ms": rec.latency_ms,
                            "retry_in_s": round(rec.retry_in_s, 2) if rec.retry_in_s is not None else None,
                            "idem_key": rec.idem_key[:12] if rec.idem_key else None,
                            "purpose": ctx.get("purpose"),
                        },
                    )
                )
            await s.commit()

    return record
