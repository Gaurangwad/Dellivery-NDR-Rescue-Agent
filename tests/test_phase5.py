"""Phase 5 backend: customer chat API, console API, desk takeover, reminders, intake, metrics."""

from __future__ import annotations

import datetime as dt
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import clock, scheduler
from app.agent.service import Conflict, ConversationService
from app.bus import CONSOLE, conv_topic
from app.config import Settings, get_settings
from app.ingest import from_webhook, ingest, poll_once
from app.main import create_app
from app.models import Conversation, ConvState, Event, Message
from app.tms.client import TmsClient
from app.tms.fake import FakeTMS
from tests.conftest import MONDAY_10_IST, VirtualTime, make_client

KEY = "tms_0123456789abcdef"


@pytest.fixture
def svc(sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime) -> ConversationService:
    clients: dict[str, TmsClient] = {}

    def factory(key: str) -> TmsClient:
        if key not in clients:
            clients[key] = make_client(fake, vt, key)
        return clients[key]

    return ConversationService(sm, client_factory=factory)


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch) -> Iterator[pytest.MonkeyPatch]:
    monkeypatch.setenv("TMS_API_KEY", KEY)
    monkeypatch.setenv("TMS_WEBHOOK_TOKEN", "hook-secret")
    monkeypatch.setenv("CONSOLE_TOKEN", "")
    get_settings.cache_clear()
    yield monkeypatch
    get_settings.cache_clear()


@pytest.fixture
async def api(env: pytest.MonkeyPatch, svc: ConversationService) -> AsyncIterator[httpx.AsyncClient]:
    app: FastAPI = create_app()
    app.state.service = svc
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        yield c


def at(hours: float) -> None:
    clock.freeze(MONDAY_10_IST + dt.timedelta(hours=hours))


def settings(**kw: object) -> Settings:
    return Settings(_env_file=None, reminder_delay_seconds=4 * 3600, **kw)  # type: ignore[arg-type]


async def conv(sm: async_sessionmaker[AsyncSession], cid: str) -> Conversation:
    async with sm() as s:
        c = await s.get(Conversation, cid)
        assert c is not None
        return c


# ---------------------------------------------------------------------- customer chat


async def test_customer_chat_round_trip(
    api: httpx.AsyncClient, svc: ConversationService, fake: FakeTMS
) -> None:
    shp = fake.add_shipment(preferred_language="hi", customer_name="Ravi Kumar")
    cid, _ = await svc.start(shp.awb, KEY)
    r = await api.get(f"/api/chat/{cid}")
    body = r.json()
    assert r.status_code == 200 and body["brand"] == "Wakefit" and body["language"] == "hi"
    assert body["messages"][0]["from"] == "bot"
    r = await api.post(f"/api/chat/{cid}/messages", json={"text": "kal shaam ko aana"})
    assert r.status_code == 200 and r.json()["messages"]
    r = await api.post(f"/api/chat/{cid}/messages", json={"text": "haan"})
    assert fake.shipments[shp.awb].next_attempt == {"date": "2026-12-22", "slot": "evening"}
    texts = [m["text"] for m in (await api.get(f"/api/chat/{cid}")).json()["messages"]]
    assert "kal shaam ko aana" in texts  # the customer sees their own words
    assert (await api.get("/api/chat/nope")).status_code == 404
    assert (await api.post(f"/api/chat/{cid}/messages", json={"text": ""})).status_code == 422


async def test_messages_publish_to_the_bus(svc: ConversationService, fake: FakeTMS) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    async with svc.bus.subscribe(conv_topic(cid)) as q, svc.bus.subscribe(CONSOLE) as qc:
        await svc.message(cid, "tomorrow morning")
        assert q.qsize() >= 2 and qc.qsize() >= 2  # inbound stored, then the reply
        assert (await q.get()) == {"type": "conversation.updated", "id": cid}


# ---------------------------------------------------------------------- console


async def test_console_is_masked_and_reveal_is_audited(
    api: httpx.AsyncClient, svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    shp = fake.add_shipment(customer_name="Kavya Sharma", phone="9167021521", line1="108, Civil Lines")
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.message(cid, "my number is 9876543210, call me")
    listing = (await api.get("/api/console/conversations")).text
    detail = (await api.get(f"/api/console/conversations/{cid}")).text
    for raw in ("Kavya", "Sharma", "9167021521", "9876543210", "Civil Lines"):
        assert raw not in listing and raw not in detail
    assert "K. S." in listing
    r = await api.post(f"/api/console/conversations/{cid}/reveal", headers={"X-Agent": "priya"})
    assert r.json()["phone"] == "9167021521"
    async with sm() as s:
        ev = (await s.execute(select(Event).where(Event.type == "pii.revealed"))).scalar_one()
    assert ev.payload == {"agent": "priya"}


async def test_console_filters_and_token(
    api: httpx.AsyncClient, svc: ConversationService, fake: FakeTMS, env: pytest.MonkeyPatch
) -> None:
    a = fake.add_shipment(brand="Plum", reason_code="COD_NOT_READY")
    b = fake.add_shipment(brand="boAt")
    await svc.start(a.awb, KEY)
    await svc.start(b.awb, KEY)
    items = (await api.get("/api/console/conversations", params={"brand": "Plum"})).json()["items"]
    assert [i["awb"] for i in items] == [a.awb]
    items = (await api.get("/api/console/conversations", params={"reason": "COD_NOT_READY"})).json()["items"]
    assert [i["awb"] for i in items] == [a.awb]
    items = (await api.get("/api/console/conversations", params={"q": b.awb[-5:]})).json()["items"]
    assert [i["awb"] for i in items] == [b.awb]
    env.setenv("CONSOLE_TOKEN", "s3cret")
    get_settings.cache_clear()
    assert (await api.get("/api/console/conversations")).status_code == 401
    ok = await api.get("/api/console/conversations", headers={"Authorization": "Bearer s3cret"})
    assert ok.status_code == 200
    assert (await api.get("/api/console/metrics", params={"token": "s3cret"})).status_code == 200


async def test_takeover_silences_bot_and_handback_resumes(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.takeover(cid, "priya")
    assert await svc.message(cid, "tomorrow evening") == []  # the bot stays quiet
    with pytest.raises(Conflict):
        await svc.agent_message(cid, "Hi", "someone-else")
    await svc.agent_message(cid, "Hi, Priya here from the desk. Shall I book tomorrow evening?", "priya")
    await svc.handback(cid, "priya")
    c = await conv(sm, cid)
    assert c.state == ConvState.OPENED and c.human_owner is None
    replies = await svc.message(cid, "tomorrow evening")
    assert replies  # bot is back
    async with sm() as s:
        senders = [
            m.sender
            for m in (await s.execute(select(Message).where(Message.conversation_id == cid))).scalars()
        ]
    assert "agent" in senders


async def test_desk_cannot_message_an_opted_out_customer(svc: ConversationService, fake: FakeTMS) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.message(cid, "STOP")
    await svc.takeover(cid, "priya")
    with pytest.raises(Conflict):
        await svc.agent_message(cid, "Sorry to bother you, one question", "priya")


# ---------------------------------------------------------------------- reminders


async def test_one_reminder_then_desk(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    s = settings()
    at(3)
    assert await scheduler.remind_due(svc, s) == 0  # too early
    at(4.1)
    assert await scheduler.remind_due(svc, s) == 1
    assert await scheduler.remind_due(svc, s) == 0  # only one, ever
    at(8.2)
    assert await scheduler.close_silent(svc, s) == 1
    c = await conv(sm, cid)
    assert c.state == ConvState.CLOSED_NO_REPLY and c.needs_human and c.needs_human_reason == "no_reply"
    assert fake.applied == {} or not any(fake.applied.values())
    # they come back: off the desk queue, and the bot carries on
    assert await svc.message(cid, "tomorrow evening")
    c = await conv(sm, cid)
    assert not c.needs_human


async def test_no_reminder_outside_contact_hours_or_after_a_reply(
    svc: ConversationService, fake: FakeTMS
) -> None:
    a, b = fake.add_shipment(), fake.add_shipment()
    await svc.start(a.awb, KEY)
    cid_b, _ = await svc.start(b.awb, KEY)
    at(0.5)
    await svc.message(cid_b, "tomorrow")  # bot asks for the slot; the customer owes a reply again
    at(12)  # 22:00 IST
    assert await scheduler.remind_due(svc, settings()) == 0
    at(23)  # 09:00 next day
    assert await scheduler.remind_due(svc, settings()) == 2


async def test_no_reminder_after_opt_out(svc: ConversationService, fake: FakeTMS) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.message(cid, "STOP")
    at(5)
    assert await scheduler.remind_due(svc, settings()) == 0
    assert await scheduler.close_silent(svc, settings()) == 0


# ---------------------------------------------------------------------- intake


async def test_poller_takes_only_recent_ndrs_and_dedupes_with_webhook(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    fake.api_keys.add(KEY)
    old = [fake.add_shipment() for _ in range(60)]
    for o in old:
        o.attempted_at = "2026-12-18T07:00:00Z"
    new = [fake.add_shipment() for _ in range(3)]
    before = len(fake.requests)
    # the webhook brings one of them first
    assert await from_webhook(svc, {"event": "ndr.created", "data": new[0].ndr()}, KEY) is not None
    opened = await poll_once(svc, KEY, lookback_h=24)
    assert len(opened) == 2  # the other two; the webhook's one is not opened twice
    assert len(fake.requests) - before <= 3 + 2 * 3  # list pages + one shipment read per new NDR
    assert await poll_once(svc, KEY, lookback_h=24) == []
    async with sm() as s:
        awbs = {c.awb for c in (await s.execute(select(Conversation))).scalars()}
    assert awbs == {n.awb for n in new}


async def test_ingest_dedupes(svc: ConversationService, fake: FakeTMS) -> None:
    fake.api_keys.add(KEY)
    shp = fake.add_shipment()
    assert await ingest(svc, shp.ndr(), KEY, "poll") is not None
    assert await ingest(svc, shp.ndr(), KEY, "webhook") is None


async def test_webhook_route(api: httpx.AsyncClient, fake: FakeTMS) -> None:
    fake.api_keys.add(KEY)
    shp = fake.add_shipment()
    assert (await api.post("/api/tms/webhook/wrong", json={"awb": shp.awb})).status_code == 404
    r = await api.post("/api/tms/webhook/hook-secret", json={"awb": shp.awb})
    assert r.status_code == 202
    items = (await api.get("/api/console/conversations")).json()["items"]
    assert [i["awb"] for i in items] == [shp.awb] and items[0]["source"] == "webhook"


async def test_sandbox_button(api: httpx.AsyncClient, fake: FakeTMS) -> None:
    fake.api_keys.add(KEY)
    r = await api.post(
        "/api/console/sandbox/ndr",
        json={"reason_code": "COD_NOT_READY", "language": "ta", "customer_name": "Test"},
    )
    assert r.status_code == 200, r.text
    cid = r.json()["conversation_id"]
    chat = (await api.get(f"/api/chat/{cid}")).json()
    assert chat["language"] == "ta" and chat["messages"]


# ---------------------------------------------------------------------- metrics


async def test_metrics(api: httpx.AsyncClient, svc: ConversationService, fake: FakeTMS) -> None:
    a, b, c = fake.add_shipment(), fake.add_shipment(), fake.add_shipment()
    ca, _ = await svc.start(a.awb, KEY)
    cb, _ = await svc.start(b.awb, KEY)
    await svc.start(c.awb, KEY)
    for t in ("tomorrow evening", "yes"):
        await svc.message(ca, t)
    await svc.message(cb, "STOP")
    m = (await api.get("/api/console/metrics")).json()
    assert m["funnel"]["ndrs"] == 3 and m["funnel"]["contacted"] == 3 and m["funnel"]["replied"] == 2
    assert m["funnel"]["rescued"] == 1 and m["outcomes"]["opted_out"] == 1
    assert m["safety"]["messages_after_opt_out"] == 0
    assert m["safety"]["writes"].get("reattempt:confirmed") == 1
    assert m["cost"]["saved_inr_estimate"] > 0
    brands = (await api.get("/api/console/brands")).json()["brands"]
    assert brands[-1]["brand"] == "(any other brand)"


def test_demo_mode_key_and_prod_guard() -> None:
    assert Settings(_env_file=None, tms_fake=True).tms_api_key.startswith("tms_demo")
    assert Settings(_env_file=None, tms_fake=True, tms_api_key="tms_real").tms_api_key == "tms_real"
    with pytest.raises(ValueError, match="TMS_FAKE"):
        Settings(_env_file=None, tms_fake=True, app_env="prod")


async def test_ui_fallback_keeps_api_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from app import main

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<div id=root></div>")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    monkeypatch.setattr(main, "WEB_DIST", tmp_path)
    app = main.create_app()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        assert "root" in (await c.get("/console/c/abc")).text
        assert (await c.get("/favicon.svg")).text == "<svg/>"
        assert (await c.get("/../pyproject.toml")).text.startswith("<div")
        assert (await c.get("/api/nope")).status_code == 404
        assert (await c.post("/api/eval/conversations", json={})).status_code in (404, 405)
        assert (await c.post("/console")).status_code == 404  # only GETs get the page


# ---------------------------------------------------------------------- races and deferred writes


async def test_reply_between_scan_and_send_wins(svc: ConversationService, fake: FakeTMS) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    at(4.1)
    cutoff = clock.now() - dt.timedelta(hours=4)  # what the scheduler computed before the reply
    await svc.message(cid, "tomorrow")  # customer and bot speak after the scan
    assert await svc.remind(cid, cutoff) is False
    at(9)
    assert await svc.close_no_reply(cid, cutoff) is False


async def test_deferred_write_is_finished_and_told_to_customer(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, svc: ConversationService
) -> None:
    from app.tms.drainer import drain_once

    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.message(cid, "tomorrow evening")
    fake.p_500 = 1.0  # the TMS is down while the customer confirms
    await svc.message(cid, "yes")
    c = await conv(sm, cid)
    assert c.state == ConvState.EXECUTING
    fake.p_500 = 0.0
    at(1)

    async def key(_row: object) -> str:
        return KEY

    await drain_once(sm, key, client_factory=svc.client_factory, min_age_s=0, on_settled=svc.resume)
    c = await conv(sm, cid)
    assert c.state == ConvState.RESOLVED and c.outcome == "reattempt"
    assert fake.shipments[shp.awb].next_attempt == {"date": "2026-12-22", "slot": "evening"}
    async with sm() as s:
        last = (
            (
                await s.execute(
                    select(Message).where(Message.conversation_id == cid).order_by(Message.seq.desc())
                )
            )
            .scalars()
            .first()
        )
    assert last is not None and last.sender == "bot"  # the customer heard it is booked


async def test_metrics_count_a_message_after_stop(
    api: httpx.AsyncClient, svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    shp = fake.add_shipment()
    cid, _ = await svc.start(shp.awb, KEY)
    await svc.message(cid, "STOP")
    at(1)
    async with sm() as s:  # simulate a bug: something messages them anyway
        s.add(
            Message(
                conversation_id=cid, seq=99, direction="out", sender="bot", text_enc="hi", masked_text="hi"
            )
        )
        await s.commit()
    m = (await api.get("/api/console/metrics")).json()
    assert m["safety"]["messages_after_opt_out"] == 1
