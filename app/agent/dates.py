"""Deterministic date and slot understanding, always in IST.

The TMS accepts a re-attempt date from today to today+3 (IST) and never on a Sunday
(docs/tms_observed.md §5). Everything here is a pure function of (text, now).
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass

from app.agent.text import has_any, last_pos

SLOTS = ("morning", "afternoon", "evening")
WINDOW_DAYS = 3
# A same-day slot is offered only before these IST hours.
SAME_DAY_CUTOFF = {"morning": 9, "afternoon": 12, "evening": 16}

# Longest phrases first: "day after tomorrow" / "நாளை மறுநாள்" contain "tomorrow" / "நாளை".
_OFFSET_PHRASES: list[tuple[int, tuple[str, ...]]] = [
    (
        2,
        (
            "day after tomorrow",
            "day-after-tomorrow",
            "day after tmrw",
            "overmorrow",
            "parso",
            "parson",
            "parsoun",
            "parsu",
            "परसों",
            "परसो",
            "நாளை மறுநாள்",
            "நாளைமறுநாள்",
            "நாளை மறு நாள்",
            "naalai marunaal",
            "nalai marunal",
            "naalai marunal",
            "nalai marunaal",
            "marunaal",
            "marunal",
        ),
    ),
    (
        1,
        (
            "tomorrow",
            "tmrw",
            "tmr",
            "tomorow",
            "tommorow",
            "tommorrow",
            "2moro",
            "kal",
            "कल",
            "நாளை",
            "naalai",
            "nalai",
            "naalaikku",
            "nalaiku",
            "nalaikku",
            "naaliku",
        ),
    ),
    (0, ("today", "aaj", "आज", "இன்று", "innaiku", "inniku", "indru", "today itself")),
]
_TOO_FAR = (
    "next week",
    "agle hafte",
    "agle week",
    "अगले हफ्ते",
    "अगले सप्ताह",
    "அடுத்த வாரம்",
    "adutha vaaram",
    "next month",
    "agle mahine",
    "after a week",
    "ek hafte",
)
_WEEKEND = ("weekend", "this weekend", "saturday or sunday")

_WEEKDAYS: list[tuple[int, tuple[str, ...]]] = [
    (0, ("monday", "mon", "somvar", "somwar", "सोमवार", "திங்கள்", "திங்கட்கிழமை", "thingal", "thingalkizhamai")),
    (1, ("tuesday", "tue", "tues", "mangalvar", "mangalwar", "मंगलवार", "செவ்வாய்", "செவ்வாய்க்கிழமை", "sevvai")),
    (2, ("wednesday", "wed", "budhvar", "budhwar", "बुधवार", "புதன்", "புதன்கிழமை", "budhan", "puthan")),
    (
        3,
        (
            "thursday",
            "thu",
            "thur",
            "thurs",
            "guruvar",
            "guruwar",
            "brihaspativar",
            "गुरुवार",
            "बृहस्पतिवार",
            "வியாழன்",
            "வியாழக்கிழமை",
            "vyazhan",
            "viyazhan",
        ),
    ),
    (4, ("friday", "fri", "shukravar", "shukrawar", "शुक्रवार", "வெள்ளி", "வெள்ளிக்கிழமை", "velli")),
    (5, ("saturday", "shanivar", "shaniwar", "शनिवार", "சனி", "சனிக்கிழமை", "sani", "sanikizhamai")),
    (
        6,
        (
            "sunday",
            "ravivar",
            "raviwar",
            "itwar",
            "etwar",
            "रविवार",
            "इतवार",
            "ஞாயிறு",
            "ஞாயிற்றுக்கிழமை",
            "gnayiru",
            "nyayiru",
        ),
    ),
]
_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_MONTH_RX = "|".join(sorted(_MONTHS, key=len, reverse=True))
_DATE_DM = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:of\s+)?({_MONTH_RX})\b")
_DATE_MD = re.compile(rf"\b({_MONTH_RX})\s+(\d{{1,2}})(?:st|nd|rd|th)?(?!\d)")
_DATE_SLASH = re.compile(r"(?<![\d/])(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?(?![\d/])")
_DATE_ISO = re.compile(r"(?<!\d)(20\d{2})-(\d{2})-(\d{2})(?!\d)")
_DATE_ORDINAL = re.compile(
    r"(?:\bon\s+(?:the\s+)?|\bdate\s+|\btarikh\s+|\bतारीख\s*)(\d{1,2})(?:st|nd|rd|th)?\b"
    r"|(?<!\d)(\d{1,2})(?:st|nd|rd|th)\s+(?:ko|को|tarikh|तारीख)"
)
_IN_DAYS = re.compile(r"(?:\bin\s+)?(\d)\s*(?:days?|din|दिन|நாட்களில்|நாள்)\s*(?:baad|बाद|later|mein)?")

_SLOT_PHRASES: list[tuple[str, tuple[str, ...]]] = [
    (
        "morning",
        (
            "morning",
            "morn",
            "subah",
            "subha",
            "savere",
            "sawere",
            "सुबह",
            "सवेरे",
            "காலை",
            "kaalai",
            "kalai",
            "kaalaila",
            "kalaila",
            "kaalaile",
            "kaalayila",
            "first half",
            "before noon",
            "before lunch",
            "forenoon",
        ),
    ),
    (
        "afternoon",
        (
            "afternoon",
            "noon",
            "dopahar",
            "dopehar",
            "dupahar",
            "दोपहर",
            "மதியம்",
            "மதிய",
            "madhiyam",
            "mathiyam",
            "madhiyathula",
            "mathiyathula",
            "madhiyanam",
            "mathiyanam",
            "lunch",
            "post lunch",
            "after lunch",
            "second half",
        ),
    ),
    (
        "evening",
        (
            "evening",
            "eve",
            "shaam",
            "sham",
            "शाम",
            "மாலை",
            "maalai",
            "malai",
            "maalaila",
            "malaila",
            "saayangalam",
            "sayangalam",
            "saayankalam",
            "sayankalam",
            "saayandhiram",
            "sayanthiram",
            "night",
            "raat",
            "रात",
            "இரவு",
            "iravu",
            "iravula",
            "raathiri",
            "rathiri",
            "after office",
            "after work",
        ),
    ),
]
_ANY_SLOT = (
    "any time",
    "anytime",
    "any slot",
    "whenever",
    "kabhi bhi",
    "kisi bhi time",
    "कभी भी",
    "किसी भी समय",
    "எப்போது வேண்டுமானாலும்",
    "eppo venumnalum",
    "koi bhi time",
)
_CLOCK = re.compile(r"(?<![\d:])(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.|baje|बजे|மணி|mani)")


@dataclass
class DaySpec:
    offset: int | None = None
    weekday: int | None = None
    explicit: dt.date | None = None
    too_far: bool = False
    weekend: bool = False

    @property
    def present(self) -> bool:
        return (
            any(v is not None for v in (self.offset, self.weekday, self.explicit))
            or self.too_far
            or self.weekend
        )


def extract_day(norm: str, today: dt.date) -> DaySpec:
    spec = DaySpec()
    if has_any(norm, _TOO_FAR):
        spec.too_far = True
    for off, phrases in _OFFSET_PHRASES:
        if has_any(norm, phrases):
            spec.offset = off
            break
    m = _IN_DAYS.search(norm)
    if spec.offset is None and m:
        spec.offset = int(m.group(1))
    spec.explicit = _explicit_date(norm, today)
    for wd, phrases in _WEEKDAYS:
        if has_any(norm, phrases):
            spec.weekday = wd
            break
    if spec.weekday is None and has_any(norm, _WEEKEND):
        spec.weekend = True
    return spec


def _explicit_date(norm: str, today: dt.date) -> dt.date | None:
    def build(day: int, month: int, year: int | None = None) -> dt.date | None:
        y = year or today.year
        try:
            d = dt.date(y, month, day)
        except ValueError:
            return None
        if year is None and d < today - dt.timedelta(days=7):
            try:
                d = dt.date(y + 1, month, day)
            except ValueError:
                return None
        return d

    if m := _DATE_ISO.search(norm):
        try:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    if m := _DATE_DM.search(norm):
        return build(int(m.group(1)), _MONTHS[m.group(2)])
    if m := _DATE_MD.search(norm):
        return build(int(m.group(2)), _MONTHS[m.group(1)])
    if m := _DATE_SLASH.search(norm):
        year = int(m.group(3)) if m.group(3) else None
        if year is not None and year < 100:
            year += 2000
        return build(int(m.group(1)), int(m.group(2)), year)  # Indian order: dd/mm
    if m := _DATE_ORDINAL.search(norm):
        day = int(m.group(1) or m.group(2))
        d = build(day, today.month)
        if d is not None and d < today:
            nm = today.month % 12 + 1
            d = build(day, nm, today.year + (1 if nm == 1 else 0))
        return d
    return None


def extract_slot(norm: str) -> str | None:
    """'morning' | 'afternoon' | 'evening' | 'any' | None."""
    found = sorted(
        ((last_pos(norm, phrases), slot) for slot, phrases in _SLOT_PHRASES if has_any(norm, phrases)),
        reverse=True,
    )
    if len(found) == 1:
        return found[0][1]
    m = _CLOCK.search(norm)
    if m:
        hour = int(m.group(1))
        suffix = m.group(3)
        if suffix in ("pm", "p.m.") and hour < 12:
            hour += 12
        elif suffix not in ("am", "a.m.") and 1 <= hour <= 6:
            hour += 12  # "4 baje" means 4 pm
        if hour < 12:
            return "morning"
        return "afternoon" if hour < 16 else "evening"
    if found:
        return found[0][1]  # "not morning, evening please": the later word wins
    if has_any(norm, _ANY_SLOT):
        return "any"
    return None


def resolve(spec: DaySpec, today: dt.date) -> dt.date | None:
    if spec.explicit is not None:
        return spec.explicit
    if spec.offset is not None and spec.weekday is None:
        return today + dt.timedelta(days=spec.offset)
    if spec.weekday is not None:
        ahead = (spec.weekday - today.weekday()) % 7
        if spec.offset is not None and spec.offset == ahead:
            return today + dt.timedelta(days=ahead)
        return today + dt.timedelta(days=ahead or 7)
    if spec.weekend:
        ahead = (5 - today.weekday()) % 7
        return today + dt.timedelta(days=ahead)
    return None


def window(today: dt.date, days: int = WINDOW_DAYS) -> list[dt.date]:
    """Bookable re-attempt dates (today .. today+days, no Sundays)."""
    return [d for d in (today + dt.timedelta(days=i) for i in range(days + 1)) if d.weekday() != 6]


def slot_open(day: dt.date, slot: str, now_ist: dt.datetime) -> bool:
    if day != now_ist.date():
        return True
    return now_ist.hour < SAME_DAY_CUTOFF[slot]


def open_slots(day: dt.date, now_ist: dt.datetime) -> list[str]:
    return [s for s in SLOTS if slot_open(day, s, now_ist)]


def bookable_days(now_ist: dt.datetime, days: int = WINDOW_DAYS) -> list[dt.date]:
    return [d for d in window(now_ist.date(), days) if open_slots(d, now_ist)]


def check_date(
    day: dt.date | None, spec: DaySpec, now_ist: dt.datetime, days: int = WINDOW_DAYS
) -> str | None:
    """None if bookable, else a reason code: past | sunday | too_far."""
    today = now_ist.date()
    if spec.too_far and day is None:
        return "too_far"
    if day is None:
        return None
    if day < today:
        return "past"
    if day.weekday() == 6:
        return "sunday"
    if day > today + dt.timedelta(days=days):
        return "too_far"
    if not open_slots(day, now_ist):
        return "past"
    return None
