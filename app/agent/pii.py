"""PII masking for anything that leaves the service (LLM prompts) or lands in logs/events.

Legal: no customer phone numbers or addresses in third-party AI logs. Masking is layered:
1. values we know (customer name, phone, the shipment's address line and landmark, and any
   address the parser just found in this message) are replaced by placeholders;
2. patterns: phone numbers, e-mail / UPI ids, long digit runs;
3. defence in depth: an address keyword followed by a number ("flat 302", "plot 9") is masked
   even if the parser missed the address.
Pincodes (6 digits, no other PII) and dates are kept: the model needs them to understand.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

_PHONE = re.compile(r"(?<!\d)(?:\+?91[\s-]?|0)?[6-9]\d{4}[\s-]?\d{5}(?!\d)")
_EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_UPI = re.compile(r"\b[\w.-]{2,}@[a-z]{2,}\b", re.IGNORECASE)
_LONG_DIGITS = re.compile(r"(?<!\d)\d{7,}(?!\d)")
_ADDR_NUMBER = re.compile(
    r"\b(?:flat|house|h\.?\s?no|plot|door|block|tower|floor|sector|lane|street|st|road|rd|cross|main|"
    r"phase|wing|apt|apartment|room|gali|ward|building|bldg|villa|no)\b\.?\s*[-#:]?\s*[\w/-]*\d[\w/-]*",
    re.IGNORECASE,
)
_HOUSE_ID = re.compile(r"\b[A-Za-z]{1,2}-\d{1,4}\b")  # B-17, C-204


def mask(
    text: str,
    *,
    names: Iterable[str] = (),
    phones: Iterable[str] = (),
    address_bits: Iterable[str] = (),
    landmarks: Iterable[str] = (),
) -> str:
    out = text
    for value, token in [(v, "<ADDRESS_LINE>") for v in address_bits] + [
        (v, "<LANDMARK>") for v in landmarks
    ]:
        out = _replace_value(out, value, token)
    for p in phones:
        digits = re.sub(r"\D", "", p or "")[-10:]
        if len(digits) == 10:
            out = re.sub(r"[\s-]?".join(digits), "<PHONE>", out)
    out = _EMAIL.sub("<EMAIL>", out)
    out = _UPI.sub("<UPI_ID>", out)
    out = _PHONE.sub("<PHONE>", out)
    out = _LONG_DIGITS.sub("<NUMBER>", out)
    for n in names:
        for part in (n or "").split():
            if len(part) >= 3:
                out = re.sub(rf"(?<!\w){re.escape(part)}(?!\w)", "<NAME>", out, flags=re.IGNORECASE)
    out = _ADDR_NUMBER.sub("<ADDR_PART>", out)
    out = _HOUSE_ID.sub("<ADDR_PART>", out)
    return out


def _replace_value(text: str, value: str | None, token: str) -> str:
    if not value or len(value.strip()) < 3:
        return text
    v = value.strip()
    out = re.sub(re.escape(v), token, text, flags=re.IGNORECASE)
    if out == text:  # also mask each comma part ("Flat 302", "Shanti Apartments")
        for part in (p.strip() for p in v.split(",")):
            if len(part) >= 4:
                out = re.sub(re.escape(part), token, out, flags=re.IGNORECASE)
    return out


def looks_unmasked(text: str) -> bool:
    """Last-line check before a prompt leaves the process."""
    return bool(_PHONE.search(text) or _EMAIL.search(text) or _LONG_DIGITS.search(text))
