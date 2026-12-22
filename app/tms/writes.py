"""Idempotent TMS write-back through an outbox (the part that must not fail).

For every write:
1. Derive a deterministic Idempotency-Key = sha256(tenant | awb | action | canonical payload)
   (ADR-010: the TMS scopes keys per tenant and silently replays stale results on reuse).
2. Insert (or find) the outbox row and COMMIT it before any TMS call. A unique constraint on
   (awb, action, idem_key) plus a per-AWB lock means the app itself can't double-execute.
3. Mark the row `sent` (= in flight) and POST once.
4. 2xx → verify the response really reflects this payload → `confirmed`.
   4xx → `failed` with the TMS error code (business outcome; never resent).
   5xx / timeout / lost response → RECONCILE: GET the shipment; if its state already shows
   the action, mark `confirmed` and do NOT resend; otherwise back off and resend with the
   same key.
5. If the time budget runs out, return `deferred`: the row stays `sent`/`pending` and the
   background drainer finishes it later (reconcile first, same key).
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.db import awb_lock, pg_awb_lock
from app.models import Event, Outbox, OutboxStatus
from app.tms.client import TmsClient
from app.tms.errors import BudgetExceeded, TmsAmbiguous, TmsError, TmsHttpError, TmsUnavailable

ACTION_PATHS: dict[str, str] = {
    "reattempt": "reattempt",
    "address": "address",
    "payment_mode": "payment-mode",
    "rto": "rto",
    "opt_out": "opt-out",
}

PII_PAYLOAD_FIELDS = {
    "line1": "<ADDRESS_LINE>",
    "landmark": "<LANDMARK>",
    "note": "<NOTE>",
    "reason": "<REASON>",
}


def canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def make_idem_key(tenant_fp: str, awb: str, action: str, payload: dict[str, Any]) -> str:
    return hashlib.sha256(f"{tenant_fp}|{awb}|{action}|{canonical(payload)}".encode()).hexdigest()


def mask_payload(payload: dict[str, Any]) -> dict[str, Any]:
    return {k: (PII_PAYLOAD_FIELDS[k] if k in PII_PAYLOAD_FIELDS and v else v) for k, v in payload.items()}


def mask_shipment(body: Any) -> dict[str, Any] | None:
    """Keep only non-PII state from a TMS shipment/write response."""
    if not isinstance(body, dict):
        return None
    addr = body.get("address") or {}
    return {
        "awb": body.get("awb"),
        "status": body.get("status"),
        "next_attempt": body.get("next_attempt"),
        "payment_mode": body.get("payment_mode"),
        "opted_out": body.get("opted_out"),
        "payment_link": body.get("payment_link"),  # not PII: a per-AWB pay URL
        "address": {"city": addr.get("city"), "pincode": addr.get("pincode")} if addr else None,
        "timeline_events": [t.get("event") for t in body.get("timeline", [])] if "timeline" in body else None,
    }


def state_shows(action: str, payload: dict[str, Any], shipment: dict[str, Any]) -> bool:
    """Does this shipment state (a write response or GET /shipments) reflect the write?

    State-based, not timeline-count-based: a change of mind A -> B -> A must not count the
    first A as proof that the third write happened.
    """
    if action == "reattempt":
        nxt = shipment.get("next_attempt") or {}
        return bool(nxt) and nxt.get("date") == payload.get("date") and nxt.get("slot") == payload.get("slot")
    if action == "address":
        addr = shipment.get("address") or {}
        return all(
            (addr.get(k) or None) == (payload.get(k) or None)
            for k in ("line1", "city", "pincode", "landmark")
            if k in payload
        )
    if action == "payment_mode":
        return str(shipment.get("payment_mode", "")).upper().startswith("PREPAID")
    if action == "rto":
        return shipment.get("status") == "RTO_CONFIRMED"
    if action == "opt_out":
        return shipment.get("opted_out") is True
    raise ValueError(f"unknown action {action}")


@dataclass
class WriteResult:
    status: str  # confirmed | failed | deferred
    outbox_id: str
    idem_key: str
    already: bool = False  # this exact intent was confirmed earlier: nothing sent
    confirmed_by: str | None = None  # response | reconcile
    error_code: str | None = None
    error_message: str | None = None
    response: dict[str, Any] | None = None
    events: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.status == "confirmed"


EventSink = Callable[[str, dict[str, Any]], Awaitable[None]]


class WriteExecutor:
    def __init__(
        self,
        sm: async_sessionmaker[AsyncSession],
        client: TmsClient,
        *,
        monotonic: Callable[[], float] | None = None,
    ) -> None:
        self.sm = sm
        self.client = client
        # Deadlines are compared inside the client, so default to the client's own clock.
        self._monotonic = monotonic or client.monotonic

    async def _event(self, s: AsyncSession, row: Outbox, type_: str, payload: dict[str, Any]) -> None:
        s.add(Event(conversation_id=row.conversation_id, awb=row.awb, type=type_, payload=payload))

    async def _load_or_create(
        self, tenant_fp: str, awb: str, action: str, payload: dict[str, Any], conversation_id: str | None
    ) -> tuple[str, bool]:
        """Return (outbox_id, created). Safe under concurrent callers (unique constraint)."""
        key = make_idem_key(tenant_fp, awb, action, payload)
        async with self.sm() as s:
            await pg_awb_lock(s, awb)
            existing = (
                await s.execute(
                    select(Outbox).where(Outbox.awb == awb, Outbox.action == action, Outbox.idem_key == key)
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing.id, False
            row = Outbox(
                conversation_id=conversation_id,
                tenant_fp=tenant_fp,
                awb=awb,
                action=action,
                payload_enc=canonical(payload),
                payload_masked=mask_payload(payload),
                idem_key=key,
                status=OutboxStatus.PENDING,
            )
            s.add(row)
            await self._event(
                s,
                row,
                "tms.write.queued",
                {"action": action, "payload": mask_payload(payload), "idem_key": key[:12]},
            )
            try:
                await s.commit()
            except IntegrityError:
                await s.rollback()
                existing = (
                    await s.execute(
                        select(Outbox).where(
                            Outbox.awb == awb, Outbox.action == action, Outbox.idem_key == key
                        )
                    )
                ).scalar_one()
                return existing.id, False
            return row.id, True

    async def execute(
        self,
        *,
        awb: str,
        action: str,
        payload: dict[str, Any],
        conversation_id: str | None = None,
        budget_s: float | None = None,
    ) -> WriteResult:
        if action not in ACTION_PATHS:
            raise ValueError(f"unknown action {action}")
        deadline = self._monotonic() + (budget_s if budget_s is not None else self.client.default_budget_s)
        async with awb_lock(awb):
            outbox_id, _created = await self._load_or_create(
                self.client.tenant_fp, awb, action, payload, conversation_id
            )
            return await self._drive(outbox_id, deadline)

    async def resume(self, outbox_id: str, budget_s: float | None = None) -> WriteResult:
        """Background drainer entry point for a pending/sent row."""
        deadline = self._monotonic() + (budget_s if budget_s is not None else self.client.default_budget_s)
        async with self.sm() as s:
            row = await s.get(Outbox, outbox_id)
            if row is None:
                raise KeyError(outbox_id)
            awb = row.awb
        async with awb_lock(awb):
            return await self._drive(outbox_id, deadline)

    async def _drive(self, outbox_id: str, deadline: float) -> WriteResult:
        async with self.sm() as s:
            row = await s.get(Outbox, outbox_id)
            assert row is not None
            payload: dict[str, Any] = json.loads(row.payload_enc)
            ctx = {"outbox_id": row.id, "conversation_id": row.conversation_id, "awb": row.awb}
            path = f"/v1/shipments/{row.awb}/{ACTION_PATHS[row.action]}"

            if row.status == OutboxStatus.CONFIRMED:
                return WriteResult(
                    "confirmed",
                    row.id,
                    row.idem_key,
                    already=True,
                    confirmed_by=row.confirmed_by,
                    response=row.response_masked,
                )
            if row.status == OutboxStatus.FAILED:
                code = (row.last_error or "").split(":", 1)[0] or None
                return WriteResult(
                    "failed", row.id, row.idem_key, error_code=code, error_message=row.last_error
                )

            backoff_attempt = 0
            while True:
                # A previous attempt may have been applied with its response lost: check first.
                if row.status == OutboxStatus.SENT:
                    try:
                        shp = await self.client.get_shipment(
                            row.awb, deadline=deadline, ctx={**ctx, "purpose": "reconcile"}
                        )
                    except TmsUnavailable as exc:
                        return await self._defer(s, row, f"reconcile unavailable: {exc}")
                    except TmsHttpError as exc:
                        return await self._fail(s, row, exc.code, exc.message)
                    applied = state_shows(row.action, payload, shp)
                    await self._event(
                        s,
                        row,
                        "tms.reconcile",
                        {"action": row.action, "applied": applied, "state": mask_shipment(shp)},
                    )
                    if applied:
                        return await self._confirm(s, row, shp, by="reconcile")
                    await s.commit()

                row.status = OutboxStatus.SENT
                row.attempts += 1
                await s.commit()  # in flight is durable before the call
                try:
                    resp = await self.client.request(
                        "POST",
                        path,
                        json=payload,
                        idem_key=row.idem_key,
                        deadline=deadline,
                        retry_ambiguous=False,
                        ctx=ctx,
                    )
                except TmsHttpError as exc:
                    if exc.status == 401:
                        return await self._defer(s, row, f"{exc.code}: {exc.message}")
                    return await self._fail(s, row, exc.code, exc.message)
                except BudgetExceeded as exc:
                    return await self._defer(s, row, str(exc))
                except TmsAmbiguous as exc:
                    row.last_error = f"AMBIGUOUS: {exc}"
                    await self._event(
                        s,
                        row,
                        "tms.write.retry",
                        {"action": row.action, "attempt": row.attempts, "error": str(exc)},
                    )
                    await s.commit()
                    backoff_attempt += 1
                    delay = self.client.backoff(backoff_attempt)
                    if self._monotonic() + delay >= deadline:
                        return await self._defer(s, row, f"budget exhausted after ambiguous failure: {exc}")
                    await self.client.sleep(delay)
                    continue  # loop: reconcile, then resend with the SAME key if not applied
                except TmsError as exc:
                    return await self._defer(s, row, str(exc))

                if (
                    isinstance(resp, dict)
                    and resp.get("awb") == row.awb
                    and state_shows(row.action, payload, resp)
                ):
                    return await self._confirm(s, row, resp, by="response")
                # 2xx that does not reflect our payload: a stale idempotent replay or a TMS
                # oddity. Never call it confirmed on faith; check the real state.
                await self._event(
                    s,
                    row,
                    "tms.write.verify_mismatch",
                    {"action": row.action, "response": mask_shipment(resp)},
                )
                try:
                    shp = await self.client.get_shipment(
                        row.awb, deadline=deadline, ctx={**ctx, "purpose": "verify"}
                    )
                except TmsUnavailable as exc:
                    return await self._defer(s, row, f"verify unavailable: {exc}")
                if state_shows(row.action, payload, shp):
                    return await self._confirm(s, row, shp, by="reconcile")
                return await self._fail(
                    s, row, "VERIFY_MISMATCH", "TMS returned 2xx but the shipment does not show the write"
                )

    async def _confirm(self, s: AsyncSession, row: Outbox, body: dict[str, Any], by: str) -> WriteResult:
        row.status = OutboxStatus.CONFIRMED
        row.confirmed_by = by
        row.response_masked = mask_shipment(body)
        row.last_error = None
        row.next_attempt_at = None
        await self._event(
            s,
            row,
            "tms.write.confirmed",
            {"action": row.action, "by": by, "attempts": row.attempts, "state": row.response_masked},
        )
        await s.commit()
        return WriteResult("confirmed", row.id, row.idem_key, confirmed_by=by, response=row.response_masked)

    async def _fail(self, s: AsyncSession, row: Outbox, code: str, message: str) -> WriteResult:
        row.status = OutboxStatus.FAILED
        row.last_error = f"{code}: {message}"
        await self._event(
            s, row, "tms.write.failed", {"action": row.action, "code": code, "message": message}
        )
        await s.commit()
        return WriteResult("failed", row.id, row.idem_key, error_code=code, error_message=message)

    async def _defer(self, s: AsyncSession, row: Outbox, reason: str) -> WriteResult:
        row.last_error = f"DEFERRED: {reason}"
        row.next_attempt_at = clock.now()
        await self._event(
            s, row, "outbox.deferred", {"action": row.action, "reason": reason, "attempts": row.attempts}
        )
        await s.commit()
        return WriteResult("deferred", row.id, row.idem_key, error_code="DEFERRED", error_message=reason)
