from __future__ import annotations

import asyncio
import datetime as dt
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock, db
from app.tms.client import TmsClient
from app.tms.fake import FakeTMS

# A Monday, 10:00 IST: today..+3 = Mon..Thu, the next Sunday is 6 days out.
MONDAY_10_IST = dt.datetime(2026, 12, 21, 10, 0, tzinfo=clock.IST)


class VirtualTime:
    """Monotonic clock + sleep that advance instantly (retry/backoff tests run in ms)."""

    def __init__(self) -> None:
        self.t = 1000.0
        self.slept: list[float] = []

    def monotonic(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.t += max(0.0, seconds)
        await asyncio.sleep(0)


@pytest.fixture(autouse=True)
def frozen_clock() -> Iterator[None]:
    clock.freeze(MONDAY_10_IST)
    yield
    clock.freeze(None)


@pytest.fixture
def vt() -> VirtualTime:
    return VirtualTime()


@pytest.fixture
async def sm(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    db.init_engine(f"sqlite+aiosqlite:///{tmp_path / 'test.db'}")
    await db.create_all()
    yield db.sessionmaker()
    await db.dispose()


@pytest.fixture
def fake() -> FakeTMS:
    return FakeTMS(seed=1)


def make_client(fake: FakeTMS, vt: VirtualTime, key: str = "test-key", **kw: object) -> TmsClient:
    fake.api_keys.add(key)
    return TmsClient(
        key,
        base_url="https://tms.test",
        transport=fake.transport(),
        sleep=vt.sleep,
        monotonic=vt.monotonic,
        **kw,  # type: ignore[arg-type]
    )
