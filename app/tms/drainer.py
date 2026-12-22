"""Background outbox drainer: finishes writes whose in-request budget ran out.

Rows left `pending` (never sent) or `sent` (in flight / response lost) are resumed through
WriteExecutor.resume, which always reconciles a `sent` row against the TMS state before it
resends, with the same Idempotency-Key.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
from collections.abc import Awaitable, Callable

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock
from app.models import Conversation, Outbox, OutboxStatus
from app.tms.client import TmsClient, get_client
from app.tms.writes import WriteExecutor, WriteResult

log = logging.getLogger(__name__)

KeyResolver = Callable[[Outbox], Awaitable[str | None]]
OnSettled = Callable[[str], Awaitable[object]]  # conversation id -> tell the customer
GIVE_UP_AFTER_ATTEMPTS = 25


def conversation_key_resolver(sm: async_sessionmaker[AsyncSession], default_key: str) -> KeyResolver:
    """Eval conversations carry their own TMS key; everything else uses the service key."""

    async def resolve(row: Outbox) -> str | None:
        if row.conversation_id:
            async with sm() as s:
                conv = await s.get(Conversation, row.conversation_id)
                if conv is not None and conv.tms_api_key_enc:
                    return conv.tms_api_key_enc
        return default_key or None

    return resolve


async def drain_once(
    sm: async_sessionmaker[AsyncSession],
    resolve_key: KeyResolver,
    *,
    client_factory: Callable[[str], TmsClient] = get_client,
    min_age_s: float = 2.0,
    limit: int = 20,
    on_settled: OnSettled | None = None,
) -> list[WriteResult]:
    cutoff = clock.now() - dt.timedelta(seconds=min_age_s)
    async with sm() as s:
        rows = (
            (
                await s.execute(
                    select(Outbox)
                    .where(
                        Outbox.status.in_([OutboxStatus.PENDING, OutboxStatus.SENT]),
                        Outbox.updated_at <= cutoff,
                        or_(Outbox.next_attempt_at.is_(None), Outbox.next_attempt_at <= clock.now()),
                    )
                    .order_by(Outbox.created_at)
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )
    results: list[WriteResult] = []
    for row in rows:
        key = await resolve_key(row)
        if not key:
            continue
        if row.attempts >= GIVE_UP_AFTER_ATTEMPTS:
            async with sm() as s:
                r = await s.get(Outbox, row.id)
                if r is not None:
                    r.status = OutboxStatus.FAILED
                    r.last_error = f"GAVE_UP: {r.last_error}"
                    await s.commit()
            await _notify(on_settled, row.conversation_id)
            continue
        ex = WriteExecutor(sm, client_factory(key))
        try:
            res = await ex.resume(row.id)
        except Exception:  # keep draining the rest
            log.exception("outbox resume failed for %s", row.id)
            continue
        if res.status == "deferred":
            async with sm() as s:
                r = await s.get(Outbox, row.id)
                if r is not None:
                    backoff = min(600, 15 * 2 ** min(r.attempts, 6))
                    r.next_attempt_at = clock.now() + dt.timedelta(seconds=backoff)
                    await s.commit()
        else:
            await _notify(on_settled, row.conversation_id)
        results.append(res)
    return results


async def _notify(on_settled: OnSettled | None, conversation_id: str | None) -> None:
    if on_settled is None or conversation_id is None:
        return
    try:
        await on_settled(conversation_id)
    except Exception:  # the write itself is done; a failed follow-up must not stop the drain
        log.exception("could not resume conversation %s after its write settled", conversation_id)


async def run_forever(
    sm: async_sessionmaker[AsyncSession],
    resolve_key: KeyResolver,
    interval_s: float = 10.0,
    on_settled: OnSettled | None = None,
) -> None:
    while True:
        try:
            await drain_once(sm, resolve_key, on_settled=on_settled)
        except Exception:
            log.exception("outbox drain cycle failed")
        await asyncio.sleep(interval_s)
