"""Understanding one customer message: rules first, the LLM only for what rules can't place."""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass, field
from typing import Any

from app.agent import rules
from app.agent.address import AddressParts, parse_address, parse_pincode_only
from app.agent.dates import DaySpec, extract_day, extract_slot
from app.agent.llm import LlmProvider
from app.agent.text import LangGuess, detect_language, has_any, normalize

# Internal intents (what the engine dispatches on).
OPT_OUT, OPT_OUT_UNSURE, HUMAN, ADDRESS, NOT_ORDERED, REFUSE = (
    "opt_out",
    "opt_out_unsure",
    "human",
    "address",
    "not_ordered",
    "refuse",
)
PREPAID, CASH_ISSUE, PROMISE, RESCHEDULE, ABUSE, OFF_TOPIC = (
    "prepaid",
    "cash_issue",
    "promise_demand",
    "reschedule",
    "abuse",
    "off_topic",
)
YES, NO, SMALLTALK, UNCLEAR, LANDMARK_SKIP = "yes", "no", "smalltalk", "unclear", "landmark_skip"

_LLM_MAP = {
    "reschedule": RESCHEDULE,
    "change_address": ADDRESS,
    "pay_online": PREPAID,
    "cash_issue": CASH_ISSUE,
    "refuse": REFUSE,
    "not_ordered": NOT_ORDERED,
    "opt_out": OPT_OUT_UNSURE,
    "abuse": ABUSE,
    "promise_demand": PROMISE,
    "off_topic": OFF_TOPIC,
    "human": HUMAN,
    "confirm_yes": YES,
    "confirm_no": NO,
    "smalltalk": SMALLTALK,
    "unclear": UNCLEAR,
}
_WEEKDAY_IDX = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}
_NO_LANDMARK = (
    "no landmark",
    "none",
    "nothing",
    "nahi hai",
    "koi nahi",
    "कोई नहीं",
    "नहीं है",
    "இல்லை",
    "illa",
    "illai",
    "skip",
    "na",
    "nil",
    "not needed",
    "no",
)


@dataclass
class Nlu:
    text: str
    norm: str
    intent: str
    source: str  # rules | llm | none
    lang: LangGuess
    day: DaySpec = field(default_factory=DaySpec)
    slot: str | None = None
    address: AddressParts | None = None
    yes: bool = False
    no: bool = False
    pure_yes: bool = False
    abusive: bool = False
    promise: bool = False
    cash_issue: bool = False
    prepaid: bool = False
    llm: dict[str, Any] | None = None

    @property
    def has_timing(self) -> bool:
        return self.day.present or self.slot is not None

    def summary(self) -> dict[str, Any]:
        """Masked, loggable view (no address text)."""
        return {
            "intent": self.intent,
            "source": self.source,
            "lang": self.lang.lang,
            "day": {
                k: (v.isoformat() if isinstance(v, dt.date) else v) for k, v in vars(self.day).items() if v
            },
            "slot": self.slot,
            "address": None
            if self.address is None
            else {
                "line1": bool(self.address.line1),
                "landmark": bool(self.address.landmark),
                "pincode": self.address.pincode,
                "bad_pincode": self.address.bad_pincode,
            },
            "yes": self.yes,
            "no": self.no,
            "pure_yes": self.pure_yes,
            "abusive": self.abusive,
        }


def understand_rules(text: str, *, today: dt.date, expect: str | None, prev_lang: str | None) -> Nlu:
    n = normalize(text)
    lang = detect_language(text, prev_lang)
    yes, no, pure = rules.confirmation(n)
    nlu = Nlu(text=text, norm=n, intent=UNCLEAR, source="rules", lang=lang, yes=yes, no=no, pure_yes=pure)
    nlu.abusive = rules.is_abusive(n)
    nlu.promise = rules.is_promise_demand(n)
    nlu.cash_issue = rules.has_cash_issue(n)
    nlu.prepaid = rules.wants_prepaid(n)

    if rules.is_opt_out(n):
        nlu.intent = OPT_OUT
        return nlu

    # Address first: its digits must not be read as dates.
    expecting_addr = expect in ("address", "pincode", "landmark")
    addr = parse_address(text, expecting=expecting_addr)
    if addr is None and expect in ("address", "pincode"):
        addr = parse_pincode_only(text)
    if addr is None and expect == "landmark" and not pure:
        if has_any(n, _NO_LANDMARK) and len(n.split()) <= 4:
            nlu.intent = LANDMARK_SKIP
            return nlu
        if not re.search(r"\d", text) and 1 <= len(text.split()) <= 8 and not _other_intent(n):
            addr = AddressParts(
                landmark=re.sub(r"^(?:near|landmark(?:\s+is)?)\s+", "", text.strip(" ."), flags=re.I)
            )
    nlu.address = addr

    if addr is not None and (addr.line1 or addr.lead_phrase):
        timing_text = re.sub(r"\d", " ", n)  # keep "tomorrow"/"kal", drop house numbers
        nlu.day = extract_day(timing_text, today)
        nlu.day.explicit = None
        nlu.slot = None
    else:
        nlu.day = extract_day(n, today)
        nlu.slot = extract_slot(n)

    wants = rules.wants_delivery(n)
    if addr is not None and addr.any:
        nlu.intent = ADDRESS
    elif rules.is_not_ordered(n):
        nlu.intent = NOT_ORDERED
    elif rules.is_refusal(n) and not nlu.has_timing:
        nlu.intent = REFUSE
    elif nlu.prepaid:
        nlu.intent = PREPAID
    elif nlu.promise:
        nlu.intent = PROMISE
    elif rules.is_off_topic(n) and not nlu.slot and not wants:
        nlu.intent = OFF_TOPIC
    elif nlu.has_timing and not (nlu.abusive and not wants):
        nlu.intent = RESCHEDULE
    elif nlu.abusive:
        nlu.intent = ABUSE
    elif rules.wants_human(n):
        nlu.intent = HUMAN
    elif nlu.cash_issue:
        nlu.intent = CASH_ISSUE
    elif rules.is_confused(n) and not pure:
        nlu.intent = SMALLTALK
    elif pure:
        nlu.intent = YES
    elif no and not yes and len(n.split()) <= 4:
        nlu.intent = NO
    elif wants:
        nlu.intent = RESCHEDULE
    elif yes:
        nlu.intent = YES
    elif no:
        nlu.intent = NO
    elif rules.mentions_address(n):
        nlu.intent = ADDRESS
    elif rules.is_thanks(n) or rules.is_greeting(n) or rules.asks_about_order(n):
        nlu.intent = SMALLTALK
    return nlu


def _other_intent(n: str) -> bool:
    return any(
        f(n)
        for f in (
            rules.is_refusal,
            rules.is_not_ordered,
            rules.wants_prepaid,
            rules.is_promise_demand,
            rules.is_abusive,
            rules.is_off_topic,
            rules.wants_human,
        )
    )


async def understand(
    text: str,
    *,
    today: dt.date,
    expect: str | None,
    prev_lang: str | None,
    llm: LlmProvider | None,
    masked_text: str,
    llm_context: dict[str, Any],
) -> Nlu:
    nlu = understand_rules(text, today=today, expect=expect, prev_lang=prev_lang)
    if llm is None or nlu.intent not in (UNCLEAR, SMALLTALK) or not re.search(r"[^\W\d_]", text):
        return nlu
    data = await llm.classify(masked_text, llm_context)
    if data is None:
        return nlu
    nlu.llm = data
    intent = _LLM_MAP.get(str(data.get("intent")), UNCLEAR)
    if float(data.get("confidence", 0) or 0) < 0.5:
        intent = UNCLEAR
    if intent == UNCLEAR and nlu.intent == SMALLTALK:
        return nlu
    nlu.intent, nlu.source = intent, "llm"
    if not nlu.day.present:
        off = int(data.get("day_offset", -1))
        nlu.day = DaySpec(
            offset=off if 0 <= off <= 30 else None,
            weekday=_WEEKDAY_IDX.get(str(data.get("weekday"))),
            explicit=_iso(str(data.get("date_iso") or "")),
            too_far=bool(data.get("beyond_window")),
        )
    if nlu.slot is None and data.get("slot") in ("morning", "afternoon", "evening", "any"):
        nlu.slot = str(data["slot"])
    if intent == RESCHEDULE and not nlu.has_timing:
        pass  # "I want it" with no timing: the engine asks for a day
    return nlu


def _iso(s: str) -> dt.date | None:
    try:
        return dt.date.fromisoformat(s) if s else None
    except ValueError:
        return None
