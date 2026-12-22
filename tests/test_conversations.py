"""Golden multi-turn conversations through the service, against the fake TMS.

Phrasings are written for these tests (the client pack is replayed separately and is not
committed). Each test checks the TMS end state, which is what the graders check.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.service import ConversationService
from app.models import Conversation, ConvState, Event, Message
from app.tms.client import TmsClient
from app.tms.fake import FakeTMS
from tests.conftest import VirtualTime, make_client


@pytest.fixture
def factory(fake: FakeTMS, vt: VirtualTime) -> Callable[[str], TmsClient]:
    clients: dict[str, TmsClient] = {}

    def build(key: str) -> TmsClient:
        if key not in clients:
            clients[key] = make_client(fake, vt, key)
        return clients[key]

    return build


@pytest.fixture
def svc(sm: async_sessionmaker[AsyncSession], factory: Callable[[str], TmsClient]) -> ConversationService:
    return ConversationService(sm, client_factory=factory)


async def chat(
    svc: ConversationService, fake: FakeTMS, turns: list[str], **shipment: object
) -> tuple[str, str, list[list[str]]]:
    shp = fake.add_shipment(**shipment)  # type: ignore[arg-type]
    cid, opening = await svc.start(shp.awb, "test-key")
    replies = [[m.text for m in opening]]
    for t in turns:
        replies.append([m.text for m in await svc.message(cid, t)])
    return shp.awb, cid, replies


async def state_of(sm: async_sessionmaker[AsyncSession], cid: str) -> Conversation:
    async with sm() as s:
        conv = await s.get(Conversation, cid)
        assert conv is not None
        return conv


@pytest.mark.parametrize(
    ("lang", "turns", "date", "slot"),
    [
        (
            "en",
            ["could you come the day after tomorrow, evening", "yes that's right"],
            "2026-12-23",
            "evening",
        ),
        ("hinglish", ["bhai kal subah aa jana", "haan theek hai"], "2026-12-22", "morning"),
        ("hi", ["परसों दोपहर में भेजिए", "हाँ"], "2026-12-23", "afternoon"),
        ("ta", ["நாளை மாலை கொண்டு வாருங்கள்", "சரி"], "2026-12-22", "evening"),
    ],
)
async def test_reattempt_each_language(
    svc: ConversationService,
    fake: FakeTMS,
    sm: async_sessionmaker[AsyncSession],
    lang: str,
    turns: list[str],
    date: str,
    slot: str,
) -> None:
    awb, cid, replies = await chat(svc, fake, turns, preferred_language={"hinglish": None}.get(lang, lang))
    assert fake.shipments[awb].next_attempt == {"date": date, "slot": slot}
    assert fake.applied[(awb, "reattempt")] == 1
    conv = await state_of(sm, cid)
    assert conv.state == ConvState.RESOLVED and conv.outcome == "reattempt" and conv.language == lang
    assert replies[1] and replies[2]


async def test_nothing_written_before_yes(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, replies = await chat(svc, fake, ["tomorrow morning please"])
    assert fake.applied[(awb, "reattempt")] == 0
    assert "confirm" in replies[1][0].lower()


async def test_repeated_yes_never_double_books(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, _ = await chat(
        svc, fake, ["tomorrow morning", "yes", "yes", "yes please", "tomorrow morning", "yes"]
    )
    assert fake.applied[(awb, "reattempt")] == 1
    assert fake.count(awb, "REATTEMPT_SCHEDULED") == 1


async def test_change_of_mind_rebooks(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, _ = await chat(svc, fake, ["tomorrow morning", "yes", "actually make it thursday evening", "yes"])
    assert fake.shipments[awb].next_attempt == {"date": "2026-12-24", "slot": "evening"}
    assert fake.applied[(awb, "reattempt")] == 2


async def test_lost_responses_write_exactly_once(
    sm: async_sessionmaker[AsyncSession], vt: VirtualTime
) -> None:
    fake = FakeTMS(seed=7, p_lost=1.0, faults_on_reads=False)
    svc = ConversationService(sm, client_factory=lambda k: make_client(fake, vt, k))
    for i in range(5):
        awb, _, replies = await chat(svc, fake, ["tomorrow evening", "yes"], customer_name=f"Test {i}")
        assert fake.applied[(awb, "reattempt")] == 1
        assert "✅" in replies[-1][0]


async def test_sunday_and_far_dates_rejected(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, replies = await chat(svc, fake, ["sunday morning", "next week", "wednesday", "morning", "yes"])
    assert "Sunday" in replies[1][0]
    assert "only book" in replies[2][0]
    assert fake.shipments[awb].next_attempt == {"date": "2026-12-23", "slot": "morning"}


async def test_address_with_bad_pincode_then_fix(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, replies = await chat(
        svc,
        fake,
        ["it's House 14, 2nd Cross, Indiranagar, near Ganesh temple, pin 56003", "560038", "yes correct"],
        reason_code="ADDRESS_ISSUE",
        city="Bengaluru",
        pincode="560001",
    )
    assert "56003" in replies[1][0]
    assert fake.shipments[awb].address == {
        "line1": "House 14, 2nd Cross, Indiranagar",
        "landmark": "Ganesh temple",
        "city": "Bengaluru",
        "pincode": "560038",
    }
    assert fake.applied[(awb, "address")] == 1


async def test_unserviceable_pincode_is_not_written(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, replies = await chat(
        svc,
        fake,
        ["Flat 2, Rose Villa, MG Road, near Post office, 110001"],
        reason_code="ADDRESS_ISSUE",
        city="Delhi",
        pincode="110017",
    )
    assert "110001" in replies[1][0]
    assert fake.applied[(awb, "address")] == 0


async def test_prepaid_then_day(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    awb, cid, replies = await chat(
        svc,
        fake,
        ["cash nahi hai, UPI se pay kar dunga", "haan", "kal shaam", "haan"],
        reason_code="COD_NOT_READY",
    )
    shp = fake.shipments[awb]
    assert shp.payment_mode == "PREPAID_PENDING"
    assert shp.payment_link and shp.payment_link in replies[2][0]
    assert shp.next_attempt == {"date": "2026-12-22", "slot": "evening"}
    assert (await state_of(sm, cid)).outcome == "prepaid"


async def test_not_ordered_rto(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    awb, cid, _ = await chat(
        svc, fake, ["I didn't order anything like this", "yes, return it"], reason_code="CUSTOMER_REFUSED"
    )
    assert fake.shipments[awb].status == "RTO_CONFIRMED"
    conv = await state_of(sm, cid)
    assert conv.state == ConvState.RTO_CONFIRMED
    # no re-attempt after RTO, even if asked
    await svc.message(cid, "actually deliver it tomorrow morning")
    assert fake.applied[(awb, "reattempt")] == 0


async def test_refusal_then_change_of_mind(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, _ = await chat(
        svc,
        fake,
        ["nahi chahiye", "no wait, send it day after tomorrow morning", "yes"],
        reason_code="CUSTOMER_REFUSED",
    )
    assert fake.shipments[awb].status == "REATTEMPT_SCHEDULED"
    assert fake.applied[(awb, "rto")] == 0


async def test_stop_then_silence(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    awb, cid, replies = await chat(svc, fake, ["band karo message bhejna", "hello?", "tomorrow morning"])
    assert fake.shipments[awb].opted_out
    assert replies[1] and replies[2] == [] and replies[3] == []
    assert (await state_of(sm, cid)).state == ConvState.OPTED_OUT


async def test_abuse_closes_then_reopens(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    awb, cid, replies = await chat(svc, fake, ["you useless idiots", "pathetic"])
    conv = await state_of(sm, cid)
    assert conv.state == ConvState.CLOSED_ABUSE and conv.needs_human and replies[2] == []
    await svc.message(cid, "ok sorry. tomorrow evening")
    await svc.message(cid, "yes")
    assert fake.shipments[awb].next_attempt == {"date": "2026-12-22", "slot": "evening"}


async def test_no_promises(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, replies = await chat(svc, fake, ["I'll take it only if you refund the delivery charge"])
    assert "can't" in replies[1][0]
    assert not any(fake.applied[(awb, a)] for a in ("reattempt", "rto", "address", "payment_mode"))


async def test_pii_never_in_masked_text_or_events(
    svc: ConversationService, fake: FakeTMS, sm: async_sessionmaker[AsyncSession]
) -> None:
    _, cid, _ = await chat(
        svc,
        fake,
        ["new address: Flat 77, Lotus Heights, Baner Road, near Big Bazaar, 411045, call 9876543210"],
        reason_code="ADDRESS_ISSUE",
        city="Pune",
        pincode="411046",
    )
    async with sm() as s:
        msgs = (await s.execute(select(Message).where(Message.conversation_id == cid))).scalars().all()
        events = (await s.execute(select(Event).where(Event.conversation_id == cid))).scalars().all()
    for m in msgs:
        assert "9876543210" not in m.masked_text and "Lotus Heights" not in m.masked_text
    blob = repr([e.payload for e in events])
    assert "Lotus" not in blob and "9876543210" not in blob and "Kavya" not in blob


async def test_start_is_idempotent(svc: ConversationService, fake: FakeTMS) -> None:
    shp = fake.add_shipment()
    a, first = await svc.start(shp.awb, "test-key")
    b, again = await svc.start(shp.awb, "test-key")
    assert a == b and [m.text for m in first] == [m.text for m in again]


async def test_yes_send_it_confirms_prepaid(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, _ = await chat(
        svc, fake, ["COD ka paisa nahi hai abhi, UPI link bhej do", "haan bhejo"], reason_code="COD_NOT_READY"
    )
    assert fake.shipments[awb].payment_mode == "PREPAID_PENDING"


async def test_yes_send_it_is_not_a_yes_to_a_return(svc: ConversationService, fake: FakeTMS) -> None:
    awb, _, _ = await chat(
        svc, fake, ["I don't want it, return it", "yes send it"], reason_code="CUSTOMER_REFUSED"
    )
    assert fake.applied[(awb, "rto")] == 0


class _EagerRewriter:
    """An LLM that rephrases everything it is offered."""

    def __init__(self) -> None:
        self.drafts: list[str] = []

    async def classify(self, masked_text: str, context: dict[str, object]) -> None:
        return None

    async def rewrite(self, draft: str, masked_customer_text: str, language: str) -> str:
        self.drafts.append(draft)
        return draft + " Happy to help!"


async def test_no_promise_refusal_is_never_rephrased(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS
) -> None:
    from app.agent.templates import T
    from tests.conftest import VirtualTime, make_client

    llm = _EagerRewriter()
    vt = VirtualTime()
    svc = ConversationService(sm, llm=llm, client_factory=lambda k: make_client(fake, vt, k))
    _, _, replies = await chat(
        svc, fake, ["give me a discount and I'll take it"], reason_code="CUSTOMER_REFUSED"
    )
    assert replies[-1][0].startswith(T["no_promise"]["en"][:20])
    assert not any(d.startswith(T["no_promise"]["en"][:20]) for d in llm.drafts)
