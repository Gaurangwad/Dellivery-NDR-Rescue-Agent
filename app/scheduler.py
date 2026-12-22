"""Background jobs: the single reminder, the no-reply hand-off, and the NDR poller.

One loop, one tick every `scheduler_tick_s`. Each job selects candidates with a query and then
re-checks inside the service under the conversation lock, so a customer message that lands
mid-tick wins and nobody gets a reminder after replying.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging

from sqlalchemy import and_, or_, select

from app import clock
from app.agent.service import REMINDABLE, ConversationService
from app.config import Settings
from app.ingest import poll_once
from app.models import TERMINAL_STATES, Conversation, ConvState

log = logging.getLogger(__name__)


def in_contact_window(now_ist: dt.datetime, window: str) -> bool:
    """'08:00-21:00' -> may we message a customer now? Applies to messages we start (reminders);
    replies to the customer are always sent."""
    start_s, end_s = window.split("-")
    start, end = dt.time.fromisoformat(start_s.strip()), dt.time.fromisoformat(end_s.strip())
    return start <= now_ist.time() < end


async def remind_due(svc: ConversationService, settings: Settings) -> int:
    if not in_contact_window(clock.now_ist(), settings.contact_window_ist):
        return 0
    cutoff = clock.now() - dt.timedelta(seconds=settings.reminder_delay_seconds)
    async with svc.sm() as s:
        ids = (
            (
                await s.execute(
                    select(Conversation.id).where(
                        Conversation.state.in_(list(REMINDABLE)),
                        Conversation.reminder_sent_at.is_(None),
                        Conversation.needs_human.is_(False),
                        Conversation.last_bot_at < cutoff,
                        or_(
                            Conversation.last_customer_at.is_(None),
                            Conversation.last_customer_at <= Conversation.last_bot_at,
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
    sent = 0
    for cid in ids:
        sent += await svc.remind(cid)
    return sent


async def close_silent(svc: ConversationService, settings: Settings) -> int:
    """Reminded, and still no answer `reminder_delay` after our last message -> desk queue."""
    cutoff = clock.now() - dt.timedelta(seconds=settings.reminder_delay_seconds)
    skip = list(TERMINAL_STATES | {ConvState.HUMAN, ConvState.EXECUTING})
    async with svc.sm() as s:
        ids = (
            (
                await s.execute(
                    select(Conversation.id).where(
                        Conversation.state.not_in(skip),
                        Conversation.reminder_sent_at.is_not(None),
                        Conversation.last_bot_at < cutoff,
                        or_(
                            Conversation.last_customer_at.is_(None),
                            and_(
                                Conversation.last_customer_at <= Conversation.last_bot_at,
                                Conversation.last_customer_at < cutoff,
                            ),
                        ),
                    )
                )
            )
            .scalars()
            .all()
        )
    closed = 0
    for cid in ids:
        closed += await svc.close_no_reply(cid)
    return closed


async def tick(svc: ConversationService, settings: Settings, *, poll: bool) -> dict[str, int]:
    out = {"reminded": await remind_due(svc, settings), "closed_no_reply": await close_silent(svc, settings)}
    if poll and settings.tms_api_key and settings.tms_poll_interval_s > 0:
        opened = await poll_once(
            svc,
            settings.tms_api_key,
            lookback_h=settings.poll_lookback_hours,
            max_new=settings.poll_max_new,
        )
        out["opened"] = len(opened)
    return out


async def run_forever(svc: ConversationService, settings: Settings) -> None:
    last_poll = -1e9
    loop = asyncio.get_running_loop()
    while True:
        try:
            now = loop.time()
            poll = now - last_poll >= settings.tms_poll_interval_s
            if poll:
                last_poll = now
            out = await tick(svc, settings, poll=poll)
            if any(out.values()):
                log.info("scheduler: %s", out)
        except asyncio.CancelledError:
            raise
        except Exception:  # one bad tick must not stop reminders for everyone
            log.exception("scheduler tick failed")
        await asyncio.sleep(settings.scheduler_tick_s)
