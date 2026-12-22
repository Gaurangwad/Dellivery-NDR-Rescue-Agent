"""Output guard for LLM-phrased replies.

Templates are trusted (reviewed, and tests check every string). Anything the LLM writes must
pass these checks or the template is sent instead. The guard is deliberately strict: a false
reject costs a slightly stiffer sentence; a false accept could be a promise in a brand's name.
"""

from __future__ import annotations

import re

from app.agent.pii import looks_unmasked
from app.agent.text import script_of

_PROMISE = re.compile(
    r"refund|discount|cashback|cash back|free|waive|compensat|coupon|voucher|% ?off|guarantee|promise|"
    r"rebate|reimburs|money back|no charge|no extra charge|complimentary|"
    r"रिफंड|छूट|मुफ्त|मुफ़्त|डिस्काउंट|गारंटी|वादा|"
    r"ரீஃபண்ட்|தள்ளுபடி|இலவச|உத்தரவாதம்|"
    r"muft|chhoot|paise wapas|paisa wapas|vaada|vada|thallupadi|ilavasam",
    re.IGNORECASE,
)
_RUDE = re.compile(r"idiot|stupid|shut up|nonsense|pagal|bakwas|bewakoof|muttal|loosu", re.IGNORECASE)
_URL = re.compile(r"https?://|www\.|\.com\b|\.in\b", re.IGNORECASE)
_PLACEHOLDER = re.compile(r"[<{\[][A-Za-z_ ]+[>}\]]")
_DIGITS = re.compile(r"\d+")

_EXPECTED_SCRIPT = {
    "hi": "devanagari",
    "ta": "tamil",
    "en": "latin",
    "hinglish": "latin",
    "tanglish": "latin",
}


def check(candidate: str, draft: str, lang: str) -> str | None:
    """None if the candidate may be sent, else the reason it was rejected."""
    text = candidate.strip()
    if not text:
        return "empty"
    if len(text) > max(420, int(len(draft) * 2.2)):
        return "too_long"
    if _PROMISE.search(text) and not _PROMISE.search(draft):
        return "promise_word"
    # the no_promise template itself names "discount/refund": then the words may stay, but no new ones
    if _PROMISE.search(draft):
        new = {m.lower() for m in _PROMISE.findall(text)} - {m.lower() for m in _PROMISE.findall(draft)}
        if new:
            return "promise_word"
    if _RUDE.search(text):
        return "rude"
    if _URL.search(text):
        return "url"
    if _PLACEHOLDER.search(text):
        return "placeholder"
    if set(_DIGITS.findall(text)) - set(_DIGITS.findall(draft)):
        return "new_number"
    if looks_unmasked(text):
        return "pii"
    expected = _EXPECTED_SCRIPT.get(lang, "latin")
    if script_of(text) != expected:
        return "script"
    return None
