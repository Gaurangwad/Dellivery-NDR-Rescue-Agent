"""Async engine, sessions and the per-AWB lock."""

from __future__ import annotations

import asyncio
import hashlib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from weakref import WeakValueDictionary

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.config import get_settings

_engine: AsyncEngine | None = None
_sessionmaker: async_sessionmaker[AsyncSession] | None = None


def _make_engine(url: str) -> AsyncEngine:
    kwargs: dict[str, Any] = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        path = url.split("///", 1)[-1]
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        kwargs = {"connect_args": {"timeout": 30}}
    engine = create_async_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(engine.sync_engine, "connect")
        def _sqlite_pragmas(dbapi_conn: Any, _rec: Any) -> None:
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA busy_timeout=30000")
            cur.close()

    return engine


def init_engine(url: str | None = None) -> AsyncEngine:
    global _engine, _sessionmaker
    _engine = _make_engine(url or get_settings().database_url)
    _sessionmaker = async_sessionmaker(_engine, expire_on_commit=False)
    return _engine


def engine() -> AsyncEngine:
    return _engine or init_engine()


def sessionmaker() -> async_sessionmaker[AsyncSession]:
    if _sessionmaker is None:
        init_engine()
    assert _sessionmaker is not None
    return _sessionmaker


async def ping() -> bool:
    """Cheap liveness check for /healthz."""
    try:
        async with sessionmaker()() as s:
            await s.execute(text("SELECT 1"))
        return True
    except Exception:
        return False


async def create_all() -> None:
    """Dev/test convenience. Prod uses `alembic upgrade head`."""
    from app.models import Base

    async with engine().begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


async def dispose() -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        await _engine.dispose()
    _engine = None
    _sessionmaker = None


# ---------------------------------------------------------------------------
# Per-AWB serialisation.
#
# In-process: an asyncio.Lock per AWB (one service instance in the pilot).
# Across processes on Postgres: a transaction-scoped advisory lock (`pg_awb_lock`)
# held while an outbox row is found or created, so two processes agree on one row.
# It is not held while the row is sent: two processes could each POST the same row,
# but with the same Idempotency-Key, so the TMS applies it once. One process holds
# the in-process lock for the whole write.
# ---------------------------------------------------------------------------

_awb_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def awb_lock(awb: str) -> AsyncIterator[None]:
    lock = _awb_locks.get(awb)
    if lock is None:
        lock = asyncio.Lock()
        _awb_locks[awb] = lock
    async with lock:
        yield


async def pg_awb_lock(session: AsyncSession, awb: str) -> None:
    """Advisory lock for the current transaction (no-op on SQLite)."""
    if session.bind is not None and session.bind.dialect.name == "postgresql":
        key = int.from_bytes(hashlib.sha256(awb.encode()).digest()[:8], "big", signed=True)
        await session.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})
