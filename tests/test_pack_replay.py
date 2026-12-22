"""Replays the client's 300 sample conversations (pack/ is git-ignored: skipped in CI)."""

from __future__ import annotations

import collections
import json
from pathlib import Path

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.evals.pack import make_factory, replay
from app.tms.fake import FakeTMS
from tests.conftest import VirtualTime, make_client

PACK = Path(__file__).resolve().parents[1] / "pack" / "sample_conversations.jsonl"

pytestmark = pytest.mark.skipif(not PACK.exists(), reason="client pack not present (git-ignored)")


@pytest.mark.parametrize("p_lost", [0.0, 0.3])
async def test_pack_replay(sm: async_sessionmaker[AsyncSession], vt: VirtualTime, p_lost: float) -> None:
    rows = [json.loads(line) for line in PACK.read_text(encoding="utf-8").splitlines() if line.strip()]
    fake = FakeTMS(seed=11, p_lost=p_lost)
    results = await replay(
        rows, sm, fake=fake, client_factory=make_factory(fake, lambda f, k: make_client(f, vt, k))
    )
    failed = collections.Counter(r.action for r in results if not r.passed)
    assert not any("duplicate" in r.reason for r in results)
    assert sum(r.passed for r in results) / len(results) >= 0.97, failed
