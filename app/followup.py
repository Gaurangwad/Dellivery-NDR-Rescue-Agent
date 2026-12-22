"""When the agent speaks first: the single reminder and the no-reply hand-off (ADR-006).

Each rule is written twice, side by side: as SQL, so the scheduler can find candidates, and in
Python, so the service can re-check a candidate under the conversation lock. A customer message
that lands between the two always wins.
"""

from __future__ import annotations

import datetime as dt

from sqlalchemy import ColumnElement, and_, or_

from app.clock import aware
from app.models import Conversation, ConvState

# Waiting on the customer. Not HUMAN (the desk owns it), not EXECUTING (we owe them an answer).
FOLLOW_UP_STATES = frozenset({ConvState.OPENED, ConvState.COLLECTING, ConvState.CONFIRMING})


def _bot_spoke_last_sql(cutoff: dt.datetime) -> ColumnElement[bool]:
    return and_(
        Conversation.state.in_(list(FOLLOW_UP_STATES)),
        Conversation.last_bot_at < cutoff,
        or_(
            Conversation.last_customer_at.is_(None),
            Conversation.last_customer_at <= Conversation.last_bot_at,
        ),
    )


def _bot_spoke_last(c: Conversation, cutoff: dt.datetime) -> bool:
    if c.state not in FOLLOW_UP_STATES or c.last_bot_at is None or aware(c.last_bot_at) >= cutoff:
        return False
    return c.last_customer_at is None or aware(c.last_customer_at) <= aware(c.last_bot_at)


def reminder_due_sql(cutoff: dt.datetime) -> ColumnElement[bool]:
    return and_(
        _bot_spoke_last_sql(cutoff),
        Conversation.reminder_sent_at.is_(None),
        Conversation.needs_human.is_(False),
    )


def reminder_due(c: Conversation, cutoff: dt.datetime) -> bool:
    return _bot_spoke_last(c, cutoff) and c.reminder_sent_at is None and not c.needs_human


def silent_sql(cutoff: dt.datetime) -> ColumnElement[bool]:
    """Reminded, and still nothing `delay` after our last message (the reminder)."""
    return and_(_bot_spoke_last_sql(cutoff), Conversation.reminder_sent_at.is_not(None))


def silent(c: Conversation, cutoff: dt.datetime) -> bool:
    return _bot_spoke_last(c, cutoff) and c.reminder_sent_at is not None
