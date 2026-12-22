"""Injectable clock. Everything date-sensitive (IST 'today', reminders, the re-attempt
window) reads time through here so tests and the eval harness can pin it."""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")

_frozen: dt.datetime | None = None


def now() -> dt.datetime:
    """Current time, timezone-aware (UTC)."""
    if _frozen is not None:
        return _frozen
    return dt.datetime.now(dt.UTC)


def now_ist() -> dt.datetime:
    return now().astimezone(IST)


def today_ist() -> dt.date:
    return now_ist().date()


def freeze(at: dt.datetime | None) -> None:
    """Pin the clock (tests, eval harness). Pass None to unfreeze."""
    global _frozen
    if at is not None and at.tzinfo is None:
        raise ValueError("freeze() needs an aware datetime")
    _frozen = at.astimezone(dt.UTC) if at is not None else None


def aware(ts: dt.datetime) -> dt.datetime:
    """SQLite hands back naive datetimes for UTC columns; make them comparable with now()."""
    return ts if ts.tzinfo else ts.replace(tzinfo=dt.UTC)
