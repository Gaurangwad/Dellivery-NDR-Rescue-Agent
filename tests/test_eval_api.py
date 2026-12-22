"""The grader hooks, end to end over HTTP (ADR-013), against the fake TMS."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterator

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.service import ConversationService
from app.config import get_settings
from app.main import create_app
from app.tms.client import TmsClient
from app.tms.fake import FakeTMS
from tests.conftest import VirtualTime, make_client


@pytest.fixture
def hooks_on(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setenv("EVAL_HOOKS_ENABLED", "true")
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
async def api(
    hooks_on: None, sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> AsyncIterator[tuple[httpx.AsyncClient, FakeTMS]]:
    fake = FakeTMS(seed=3, p_lost=0.5, faults_on_reads=False, api_keys={"tms_abc123def456"})
    clients: dict[str, TmsClient] = {}

    def factory(key: str) -> TmsClient:
        if key not in clients:
            clients[key] = make_client(fake, vt, key)
        return clients[key]

    app: FastAPI = create_app()
    app.state.service = ConversationService(sm, client_factory=factory)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c, fake


async def test_contract_and_write_back(api: tuple[httpx.AsyncClient, FakeTMS]) -> None:
    client, fake = api
    shp = fake.add_shipment(preferred_language="hi", reason_code="FUTURE_DELIVERY_REQUESTED")
    r = await client.post("/api/eval/conversations", json={"awb": shp.awb, "tms_api_key": "tms_abc123def456"})
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"conversation_id", "messages"}
    assert body["messages"] and set(body["messages"][0]) == {"text"}
    cid = body["conversation_id"]

    r = await client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "परसों शाम को आइए"})
    assert r.status_code == 200 and set(r.json()) == {"messages"}
    assert fake.applied[(shp.awb, "reattempt")] == 0  # readback first

    r = await client.post(f"/api/eval/conversations/{cid}/messages", json={"text": "हाँ, सही है"})
    assert r.status_code == 200
    # by the time the hook returns, the TMS has the booking (even with lost responses)
    assert fake.shipments[shp.awb].next_attempt == {"date": "2026-12-23", "slot": "evening"}
    assert fake.applied[(shp.awb, "reattempt")] == 1


async def test_unknown_ids(api: tuple[httpx.AsyncClient, FakeTMS]) -> None:
    client, _ = api
    r = await client.post("/api/eval/conversations/nope/messages", json={"text": "hi"})
    assert r.status_code == 404
    r = await client.post(
        "/api/eval/conversations", json={"awb": "DLVNOPE", "tms_api_key": "tms_abc123def456"}
    )
    assert r.status_code == 404


async def test_hooks_absent_when_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EVAL_HOOKS_ENABLED", "false")
    get_settings.cache_clear()
    try:
        app = create_app()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
            r = await c.post("/api/eval/conversations", json={"awb": "x", "tms_api_key": "y"})
        assert r.status_code == 404
    finally:
        get_settings.cache_clear()
