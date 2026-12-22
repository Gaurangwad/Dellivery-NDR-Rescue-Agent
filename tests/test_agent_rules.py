"""Rule NLU on paraphrases written for these tests (not copied from the client pack)."""

from __future__ import annotations

import datetime as dt

import pytest

from app.agent import nlu
from app.agent.address import parse_address
from app.agent.rules import is_opt_out, norm
from app.agent.text import detect_language

TODAY = dt.date(2026, 12, 21)  # Monday


def intent(text: str, expect: str | None = None, prev: str | None = None) -> nlu.Nlu:
    return nlu.understand_rules(text, today=TODAY, expect=expect, prev_lang=prev)


@pytest.mark.parametrize(
    "text",
    [
        "STOP",
        "stop.",
        "Unsubscribe",
        "please stop messaging me",
        "dont send me any more messages",
        "message mat bhejo",
        "mujhe message mat karo",
        "मैसेज बंद करो",
        "மெசேஜ் அனுப்ப வேண்டாம்",
        "நிறுத்து",
    ],
)
def test_opt_out_detected(text: str) -> None:
    assert is_opt_out(norm(text))


@pytest.mark.parametrize(
    "text",
    [
        "stop wasting my time, idiots",
        "I don't understand your message",
        "I never got any message from the courier",
        "परेशान मत करो",
        "call me tomorrow",
        "band karo yeh drama",
    ],
)
def test_not_opt_out(text: str) -> None:
    assert not is_opt_out(norm(text))


@pytest.mark.parametrize(
    ("text", "offset", "slot"),
    [
        ("can you come tomorrow in the evening", 1, "evening"),
        ("day after tomorrow, morning is best", 2, "morning"),
        ("parso subah aa jaiye", 2, "morning"),
        ("kal dopahar ko bhej do", 1, "afternoon"),
        ("कल शाम को भेज दीजिए", 1, "evening"),
        ("परसों सुबह आइए", 2, "morning"),
        ("நாளை காலை வாருங்கள்", 1, "morning"),
        ("நாளை மறுநாள் மாலை", 2, "evening"),
        ("tomorrow around 3 pm", 1, "afternoon"),
    ],
)
def test_reschedule_day_and_slot(text: str, offset: int, slot: str) -> None:
    u = intent(text)
    assert u.intent == nlu.RESCHEDULE
    assert u.day.offset == offset
    assert u.slot == slot


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("I don't want this anymore, send it back", nlu.REFUSE),
        ("I never placed this order", nlu.NOT_ORDERED),
        ("maine kuch order nahi kiya", nlu.NOT_ORDERED),
        ("can I pay by UPI instead?", nlu.PREPAID),
        ("give me a discount and I'll take it", nlu.PROMISE),
        ("what's the weather in Chennai?", nlu.OFF_TOPIC),
        ("you are a bunch of morons", nlu.ABUSE),
        ("Yes, correct", nlu.YES),
        ("हाँ, सही है", nlu.YES),
        ("no", nlu.NO),
        ("I want to talk to a real person", nlu.HUMAN),
    ],
)
def test_intents(text: str, expected: str) -> None:
    assert intent(text).intent == expected


def test_yes_with_a_new_time_is_not_a_confirmation() -> None:
    u = intent("yes I want it, day after tomorrow evening", expect="confirm")
    assert u.intent == nlu.RESCHEDULE and not u.pure_yes


def test_address_digits_are_not_dates() -> None:
    u = intent("House 14, 2nd Cross, Indiranagar, near Ganesh temple, 560038", expect="address")
    assert u.intent == nlu.ADDRESS
    assert u.address is not None and u.address.pincode == "560038" and u.address.landmark == "Ganesh temple"
    assert not u.day.present


def test_five_digit_pincode_is_flagged() -> None:
    parts = parse_address("Flat 9B, Lake View Towers, near Metro station, pincode 56003", expecting=True)
    assert parts is not None and parts.pincode is None and parts.bad_pincode == "56003"


@pytest.mark.parametrize(
    ("text", "lang"),
    [
        ("kal aana bhai, ghar pe rahunga", "hinglish"),
        ("please come tomorrow", "en"),
        ("कल आ जाइए", "hi"),
        ("நாளை வாருங்கள்", "ta"),
        ("naalaikku vaanga sir", "tanglish"),
    ],
)
def test_language(text: str, lang: str) -> None:
    assert detect_language(text, None).lang == lang


def test_phone_number_is_not_an_address() -> None:
    assert intent("my number is 9876543210, ring me when you're close").intent != nlu.ADDRESS
    parts = parse_address("Flat 3, Lake Road, near school, 560038, call 9876543210")
    assert parts is not None and parts.line1 == "Flat 3, Lake Road" and parts.pincode == "560038"


@pytest.mark.parametrize(
    "text", ["kuch samajh nahi aaya, kaunsa parcel?", "I don't understand, what is this"]
)
def test_confusion_is_not_a_no(text: str) -> None:
    assert intent(text).intent == nlu.SMALLTALK


@pytest.mark.parametrize(
    "text",
    [
        "I'm at work till 6, so evening on Wednesday",
        "come after 5 pm on 23rd",
        "kal 6 baje ke baad, shaam ko",
    ],
)
def test_times_are_not_house_numbers(text: str) -> None:
    u = intent(text)
    assert u.intent == nlu.RESCHEDULE and u.address is None
