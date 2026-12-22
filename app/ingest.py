"""NDR intake: the poller (source of truth), the webhook (accelerator) and the sandbox button.

Every path goes through `ingest`, which dedupes on awb + ndr_id (`ndr_receipts`), so the same
NDR arriving by webhook and by poll opens one conversation. The receipt is written only after
the conversation opened, so a failed open is retried on the next poll.
"""

from __future__ import annotations

import datetime as dt
import logging
import math
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app import clock
from app.agent.service import ConversationService, NotFound, UpstreamError
from app.models import WebhookReceipt
from app.tms.errors import TmsError

log = logging.getLogger(__name__)

PER_PAGE = 50  # the TMS caps per_page at 50


async def seen(svc: ConversationService, awb: str, ndr_id: str) -> bool:
    async with svc.sm() as s:
        row = await s.execute(
            select(WebhookReceipt.id).where(WebhookReceipt.awb == awb, WebhookReceipt.ndr_id == ndr_id)
        )
        return row.first() is not None


async def _unseen(svc: ConversationService, ndrs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The NDRs not taken in yet, checked in one query (ingest() re-checks each, for races)."""
    awbs = {str(n.get("awb") or "") for n in ndrs}
    async with svc.sm() as s:
        rows = await s.execute(
            select(WebhookReceipt.awb, WebhookReceipt.ndr_id).where(WebhookReceipt.awb.in_(awbs))
        )
        taken = {(r.awb, r.ndr_id) for r in rows}
    return [n for n in ndrs if (str(n.get("awb") or ""), str(n.get("ndr_id") or "")) not in taken]


async def ingest(svc: ConversationService, ndr: dict[str, Any], api_key: str, source: str) -> str | None:
    """Open a conversation for this NDR unless it was already taken in. Returns the id if opened."""
    awb, ndr_id = str(ndr.get("awb") or ""), str(ndr.get("ndr_id") or "")
    if not awb or not ndr_id or await seen(svc, awb, ndr_id):
        return None
    try:
        cid, _ = await svc.start_from_ndr(ndr, api_key, source=source)
    except (NotFound, UpstreamError) as exc:
        log.warning("ingest %s failed: %s", source, type(exc).__name__)
        return None
    async with svc.sm() as s:
        s.add(WebhookReceipt(awb=awb, ndr_id=ndr_id, source=source))
        try:
            await s.commit()
        except IntegrityError:  # the other path got there first; start() already deduped
            await s.rollback()
    return cid


def _attempted_at(ndr: dict[str, Any]) -> dt.datetime | None:
    raw = str(ndr.get("attempted_at") or "")
    try:
        ts = dt.datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return ts if ts.tzinfo else ts.replace(tzinfo=dt.UTC)


async def poll_once(
    svc: ConversationService, api_key: str, *, lookback_h: float, max_pages: int = 3, max_new: int = 10
) -> list[str]:
    """Take in recent open NDRs. New NDRs sit at the end of the open list, so read backwards
    from the last page and stop at the first page with nothing inside the look-back window.
    Costs 2 to max_pages + 1 requests, so it stays well inside the 25/min budget."""
    client = svc.client_factory(api_key)
    since = clock.now() - dt.timedelta(hours=lookback_h)
    opened: list[str] = []
    try:
        first = await client.request(
            "GET", "/v1/ndr", params={"status": "open", "page": 1, "per_page": PER_PAGE}
        )
        last = max(1, math.ceil(int(first.get("total") or 0) / PER_PAGE))
        for page in range(last, max(0, last - max_pages), -1):
            body = (
                first
                if page == 1
                else await client.request(
                    "GET", "/v1/ndr", params={"status": "open", "page": page, "per_page": PER_PAGE}
                )
            )
            recent = [n for n in body.get("data") or [] if (t := _attempted_at(n)) is not None and t >= since]
            for ndr in await _unseen(svc, recent) if recent else []:
                if len(opened) >= max_new:
                    return opened
                if (cid := await ingest(svc, ndr, api_key, "poll")) is not None:
                    opened.append(cid)
            if not recent:
                break
    except TmsError as exc:
        log.warning("poll failed: %s", type(exc).__name__)
    return opened


async def from_webhook(svc: ConversationService, body: Any, api_key: str) -> str | None:
    """The webhook payload format is undocumented: accept an NDR object, {"data"|"ndr": NDR},
    or anything with an `awb`, which is then looked up."""
    if not isinstance(body, dict):
        return None
    ndr = body.get("data") or body.get("ndr") or body
    if not isinstance(ndr, dict) or not ndr.get("awb"):
        return None
    if not (ndr.get("ndr_id") and ndr.get("customer")):
        try:
            full = await svc.client_factory(api_key).get_ndr(str(ndr["awb"]))
        except TmsError as exc:
            log.warning("webhook lookup failed: %s", type(exc).__name__)
            return None
        if full is None:
            return None
        ndr = full
    return await ingest(svc, ndr, api_key, "webhook")
