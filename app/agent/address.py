"""Deterministic address parsing: line1, landmark, pincode.

Addresses never go to the LLM (Legal), so this parser has to stand on its own. It handles the
shapes customers use: "<lead phrase>. <line1 parts>, landmark X | near X | X ke paas | X के पास
| X அருகில், pincode 400021", plus a bare pincode correction ("Sorry, it is 400021").
The city is never taken from the text: it comes from the shipment.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.agent.pii import _PHONE
from app.agent.text import normalize

_PHONE_MENTION = re.compile(
    r"(?:\b(?:call|ring|whatsapp|contact|phone|mobile|mob|ph|number|no)\b\.?(?:\s+(?:me|us|on|at|is|no|number))*"
    r"\s*[:\-]?\s*)?" + _PHONE.pattern,
    re.IGNORECASE,
)
# Numbers that are times or dates, not house numbers: "till 6", "after 5 pm", "6 baje", "23rd".
_TIME_NUM = re.compile(
    r"\b(?:till|until|after|before|by|at|around|from|upto|up to)\s+\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm)?\b"
    r"|\b\d{1,2}(?:[:.]\d{2})?\s*(?:am|pm|baje|bje|o'?clock|manikku|mani|बजे|மணி\w*)"
    r"|\b\d{1,2}(?:st|nd|rd|th)\b",
    re.IGNORECASE,
)
KNOWN_CITIES = {
    "mumbai",
    "delhi",
    "new delhi",
    "pune",
    "hyderabad",
    "bengaluru",
    "bangalore",
    "chennai",
    "coimbatore",
    "patna",
    "lucknow",
    "jaipur",
    "मुंबई",
    "दिल्ली",
    "पटना",
    "लखनऊ",
    "जयपुर",
    "சென்னை",
    "கோயம்புத்தூர்",
}

_LEAD = [
    r"house\s*(?:no\.?|number|num)\s*(?:is|was)?\s*missing\.?\s*(?:the\s+)?(?:full|complete)?\s*(?:address)?\s*[:\-]?",
    r"(?:the\s+|my\s+)?address\s+(?:is\s+|was\s+)?(?:wrong|incorrect|incomplete|galat(?:\s+(?:hai|tha))?)\s*[.!]?\s*"
    r"(?:(?:it\s+is|it's|the\s+correct\s+(?:one|address)\s+is|correct\s+(?:one|address)\s*(?:is)?)\s*[:\-]?)?",
    r"ghar\s+ka\s+(?:number|no\.?)\s+(?:missing|nahi)\s+(?:tha|hai)\.?",
    r"(?:mera\s+)?(?:naya|sahi|pura|poora)\s+(?:address|pata)\s*(?:hai|ye\s+hai|yeh\s+hai)?\s*[:\-]?",
    r"(?:the\s+|my\s+)?(?:new|correct|right|actual|exact|proper|full|complete|updated)\s+address\s*(?:is)?\s*[:\-]?",
    r"(?:the\s+|my\s+)?address\s*(?:is|:|-)\s*",
    r"(?:please\s+)?(?:deliver|send\s+it|ship)\s+(?:it\s+)?to\b\s*[:\-]?",
    r"पता\s+(?:गलत|ग़लत)\s+(?:है|था)\s*[।.]?",
    r"(?:मेरा\s+)?(?:नया|सही|पूरा)\s+पता\s*(?:है|यह\s+है)?\s*[:\-]?",
    r"முகவரி\s+(?:தவறு|தப்பு|சரியில்லை)\s*\.?",
    r"(?:என்\s+)?(?:புதிய|சரியான|முழு)\s+முகவரி\s*[:\-]?",
    r"mugavari\s+(?:thappu|thavaru|sariyilla)\s*\.?",
    # generic "address:" leads last, so the specific ones above take their adjectives with them
    r"(?:mera\s+)?pata\s*(?:hai)?\s*[:\-]",
    r"(?:मेरा\s+)?पता\s*(?:है)?\s*[:\-]",
    r"(?:என்\s+)?முகவரி\s*[:\-]",
]
_LEAD_RX = [re.compile(p, re.IGNORECASE) for p in _LEAD]
# Conversational openers in front of an address ("ok, it's ...", "here is ..."). Stripped, but
# unlike _LEAD they don't by themselves mark the message as an address.
_FILLER_START = re.compile(
    r"^(?:(?:ok(?:ay)?|sure|yes|yeah|haan|ji|sir|madam|please|pls|so|well|hi|hello)\b[\s,.!]*)*"
    r"(?:it'?s|it\s+is|this\s+is|here\s+(?:it\s+)?is|here'?s|ye(?:h)?\s+(?:hai|lo|raha))\b\s*[:\-]?\s*",
    re.IGNORECASE,
)

_PIN_WORDS = r"(?:pin\s*code|pincode|pin|पिनकोड|पिन\s*कोड|पिन|பின்கோடு|பின்\s*கோடு|பின்)"
_PIN_SEG = re.compile(
    rf"^{_PIN_WORDS}\s*(?:no\.?|number|is)?\s*[:\-]?\s*(\d+)\s*(?:है|hai|ஆகும்)?$", re.IGNORECASE
)
_DIGITS_SEG = re.compile(r"^(\d{4,7})\s*(?:है|hai)?$")
_TRAILING_PIN = re.compile(rf"^(.*?\D)\s*(?:{_PIN_WORDS}\s*[:\-]?\s*)?(\d{{6}})$", re.IGNORECASE)
_PIN6 = re.compile(r"(?<!\d)(\d{6})(?!\d)")
_PIN_BAD = re.compile(rf"{_PIN_WORDS}\s*(?:no\.?|number|is)?\s*[:\-]?\s*(\d{{3,9}})(?!\d)", re.IGNORECASE)

_LANDMARK_PREFIX = re.compile(
    r"^(?:landmark|land\s*mark|lm|near(?:by)?|nr\.?|पास\s+में|लैंडमार्क)\s*(?:is|:|-)?\s+(.+)$", re.IGNORECASE
)
_LANDMARK_KEEP = re.compile(
    r"^((?:opp\.?|opposite|behind|beside|next\s+to|in\s+front\s+of|across)\s+.+)$", re.IGNORECASE
)
_LANDMARK_SUFFIX = re.compile(
    r"^(.+?)\s+(?:ke\s+paas|ke\s+pass|ke\s+saamne|ke\s+samne|ke\s+peeche|के\s+पास|के\s+सामने|के\s+पीछे|"
    r"அருகில்|அருகே|அருகிலுள்ள|எதிரில்|pakkathula|pakkam|kitta)$",
    re.IGNORECASE,
)
_ADDR_HINT = re.compile(
    r"\b(?:flat|house|h\.?\s?no|plot|door|block|tower|floor|sector|lane|street|road|rd|cross|nagar|colony|"
    r"apartments?|apts?|society|layout|phase|wing|gali|mohalla|chawl|building|bldg|villa)\b",
    re.IGNORECASE,
)


@dataclass
class AddressParts:
    line1: str | None = None
    landmark: str | None = None
    pincode: str | None = None
    bad_pincode: str | None = None  # a pincode-like number that is not 6 digits
    lead_phrase: bool = False
    extra: list[str] = field(default_factory=list)

    @property
    def any(self) -> bool:
        return bool(self.line1 or self.landmark or self.pincode or self.bad_pincode)


def _strip_lead(text: str) -> tuple[str, bool]:
    out, hit = text, False
    for rx in _LEAD_RX:
        new = rx.sub(" ", out, count=1)
        if new != out:
            out, hit = new, True
    out = _FILLER_START.sub("", out.strip(" .,:;-।"), count=1)
    return out.strip(" .,:;-।"), hit


def parse_address(raw: str, *, expecting: bool = False) -> AddressParts | None:
    """Parse an address out of a customer message, or None if it holds none.

    `expecting`: the bot just asked for an address/pincode, so weaker signals count.
    """
    text = _PHONE_MENTION.sub(" ", raw).strip()  # a phone number is never part of an address
    body, lead = _strip_lead(text)
    segs = [s.strip(" .।") for s in re.split(r"[,\n;]+", body) if s.strip(" .।")]
    parts = AddressParts(lead_phrase=lead)
    line_parts: list[str] = []
    for seg in segs:
        if m := _PIN_SEG.match(seg):
            _set_pin(parts, m.group(1))
            continue
        if m := _DIGITS_SEG.match(seg):
            _set_pin(parts, m.group(1))
            continue
        if m := _LANDMARK_PREFIX.match(seg):
            parts.landmark = m.group(1).strip()
            continue
        if m := _LANDMARK_SUFFIX.match(seg):
            parts.landmark = m.group(1).strip()
            continue
        if _LANDMARK_KEEP.match(seg):
            parts.landmark = seg
            continue
        if normalize(seg) in KNOWN_CITIES:
            continue
        if m := _TRAILING_PIN.match(seg):  # "Kamaraj Nagar 600020"
            head = m.group(1).strip(" ,")
            if normalize(head) not in KNOWN_CITIES and head:
                line_parts.append(head)
            _set_pin(parts, m.group(2))
            continue
        line_parts.append(seg)

    if not parts.pincode and not parts.bad_pincode and (m := _PIN_BAD.search(text)):
        _set_pin(parts, m.group(1))

    line1 = ", ".join(line_parts).strip() or None
    has_shape = line1 is not None and (
        bool(_ADDR_HINT.search(line1))
        or (len(line_parts) >= 2 and any(c.isdigit() for c in _TIME_NUM.sub(" ", line1)))
    )
    if lead or (has_shape and (parts.pincode or parts.bad_pincode or parts.landmark or len(line_parts) >= 2)):
        parts.line1 = line1
        return parts if parts.any else None
    if expecting:
        if parts.landmark or parts.pincode or parts.bad_pincode:
            if has_shape:
                parts.line1 = line1
            return parts
        if has_shape:
            parts.line1 = line1
            return parts
    return None


def parse_pincode_only(raw: str) -> AddressParts | None:
    """'Sorry, it is 400021' / 'माफ़ कीजिए, 800012 है' / 'pin 40002'."""
    if m := _PIN6.search(raw):
        return AddressParts(pincode=m.group(1))
    if m := _PIN_BAD.search(raw):
        p = AddressParts()
        _set_pin(p, m.group(1))
        return p
    m = re.search(r"(?<!\d)(\d{4,5}|\d{7})(?!\d)", raw)
    if m:
        return AddressParts(bad_pincode=m.group(1))
    return None


def _set_pin(parts: AddressParts, digits: str) -> None:
    if len(digits) == 6:
        parts.pincode, parts.bad_pincode = digits, None
    elif not parts.pincode:
        parts.bad_pincode = digits


def format_address(line1: str, landmark: str | None, city: str, pincode: str) -> str:
    bits = [line1]
    if landmark:
        bits.append(landmark)
    tail = " ".join(b for b in (city, pincode) if b)
    if tail:
        bits.append(tail)
    return ", ".join(bits)
