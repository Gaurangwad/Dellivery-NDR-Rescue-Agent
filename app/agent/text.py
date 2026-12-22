"""Text normalisation, script and language detection (ADR-012).

Languages: en, hi (Devanagari), hinglish (Hindi in Latin script), ta (Tamil script),
tanglish (Tamil in Latin script). Detection is deterministic: script first, then a small
lexicon for romanised Hindi/Tamil. Messages with no signal ("STOP", "400021", "ok") keep the
conversation's current language.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

LANGS = ("en", "hi", "hinglish", "ta", "tanglish")

_ZERO_WIDTH = re.compile("[\u200b-\u200f\u2060\ufeff\u00ad]")
_SPACES = re.compile(r"\s+")
_DEVANAGARI = re.compile("[\u0900-\u097f]")
_TAMIL = re.compile("[\u0b80-\u0bff]")
_LATIN = re.compile("[a-zA-Z]")
_TOKEN = re.compile(r"[a-z0-9]+(?:'[a-z]+)?|[\u0900-\u097f]+|[\u0b80-\u0bff]+")


def normalize(text: str) -> str:
    """Lower-case, NFC, no zero-width characters, single spaces.

    Devanagari chandrabindu is folded into anusvara (हाँ == हां) and nukta forms are kept.
    """
    t = unicodedata.normalize("NFC", text or "")
    t = _ZERO_WIDTH.sub("", t)
    t = t.replace("\u0901", "\u0902")  # ँ -> ं
    t = t.replace("\u2019", "'").replace("\u2018", "'")
    t = t.lower()
    return _SPACES.sub(" ", t).strip()


def tokens(norm: str) -> list[str]:
    return _TOKEN.findall(norm)


def script_of(text: str) -> str:
    """'devanagari' | 'tamil' | 'latin'. Any real Indic run wins over Latin (code-mixed addresses)."""
    deva = len(_DEVANAGARI.findall(text))
    tam = len(_TAMIL.findall(text))
    if deva >= 2 and deva >= tam:
        return "devanagari"
    if tam >= 2:
        return "tamil"
    return "latin"


# Romanised Hindi / Tamil markers. Strong markers count 2, weak ones (also English words or
# very short) count 1; a language needs a score of 2.
_HINGLISH_STRONG = {
    "hai",
    "hain",
    "nahi",
    "nahin",
    "nai",
    "kal",
    "parso",
    "parson",
    "parsoun",
    "subah",
    "subha",
    "shaam",
    "sham",
    "dopahar",
    "dopehar",
    "dupahar",
    "haan",
    "haa",
    "han",
    "chahiye",
    "chaahiye",
    "bhej",
    "bhejo",
    "bhejna",
    "bhejiye",
    "bhejdo",
    "karo",
    "kariye",
    "kijiye",
    "kya",
    "kyun",
    "kyu",
    "tha",
    "thi",
    "hoon",
    "hun",
    "mujhe",
    "mera",
    "meri",
    "mere",
    "theek",
    "thik",
    "galat",
    "wapas",
    "vapas",
    "aaj",
    "batao",
    "bataiye",
    "abhi",
    "paas",
    "ghar",
    "lunga",
    "lungi",
    "lenge",
    "dena",
    "dijiye",
    "kaun",
    "kab",
    "kahan",
    "kaise",
    "accha",
    "acha",
    "achha",
    "bhaiya",
    "bhai",
    "paise",
    "paisa",
    "nakad",
    "jao",
    "jaiye",
    "aao",
    "aaiye",
    "rakho",
    "chalega",
    "chalegi",
    "sakta",
    "sakti",
    "sakte",
    "karta",
    "karti",
    "karna",
    "raha",
    "rahi",
    "rahe",
    "wala",
    "wali",
    "pata",
    "baje",
    "dimaag",
    "dimag",
    "pagal",
    "bekaar",
    "bakwas",
    "mat",
    "kyunki",
    "lekin",
    "matlab",
    "zaroor",
    "jaldi",
    "baad",
    "pehle",
    "phir",
    "toh",
    "bilkul",
    "ekdum",
    "sahi",
}
_HINGLISH_WEAK = {
    "pass",
    "do",
    "ko",
    "ka",
    "ki",
    "ke",
    "pe",
    "par",
    "mein",
    "main",
    "ye",
    "yeh",
    "woh",
    "aur",
    "ji",
    "na",
}
_TANGLISH_STRONG = {
    "naalai",
    "nalai",
    "naalaikku",
    "nalaiku",
    "nalaikku",
    "naaliku",
    "marunaal",
    "marunal",
    "illa",
    "illai",
    "ille",
    "venum",
    "vendum",
    "vendam",
    "vendaam",
    "venaam",
    "sari",
    "seri",
    "aama",
    "aamam",
    "aamaa",
    "enna",
    "epdi",
    "eppadi",
    "eppo",
    "kaalai",
    "maalai",
    "madhiyam",
    "mathiyam",
    "anuppunga",
    "anuppungal",
    "anuppu",
    "vaanga",
    "vango",
    "vaango",
    "unga",
    "enakku",
    "ennoda",
    "panam",
    "pannunga",
    "panunga",
    "pannala",
    "panala",
    "romba",
    "konjam",
    "theriyum",
    "theriyala",
    "inniku",
    "innaiku",
    "indru",
    "sollunga",
    "mudiyuma",
    "mudiyadhu",
    "mugavari",
    "veedu",
    "veettula",
    "kitta",
    "pakkathula",
    "pakkam",
    "thiruppi",
    "naan",
    "neenga",
    "ungal",
    "ippo",
    "ippove",
    "seiyunga",
    "kudunga",
    "nandri",
    "parava",
    "paravala",
    "thollai",
    "loosu",
}
_TANGLISH_WEAK = {"da", "pa", "la", "ah", "va"}
_ENGLISH = {
    "the",
    "is",
    "it",
    "please",
    "want",
    "my",
    "i",
    "you",
    "deliver",
    "tomorrow",
    "today",
    "address",
    "can",
    "will",
    "not",
    "don't",
    "dont",
    "and",
    "this",
    "that",
    "what",
    "when",
    "morning",
    "evening",
    "afternoon",
    "yes",
    "no",
    "send",
    "come",
    "order",
    "pay",
    "online",
    "cash",
    "after",
    "day",
    "near",
    "landmark",
    "sorry",
    "missed",
    "call",
    "works",
    "was",
    "it's",
    "thanks",
    "thank",
    "okay",
    "ok",
    "of",
    "to",
    "for",
    "in",
    "at",
    "me",
    "be",
    "have",
    "need",
}


@dataclass(frozen=True)
class LangGuess:
    lang: str
    script: str
    confident: bool


def detect_language(text: str, previous: str | None = None) -> LangGuess:
    script = script_of(text)
    if script == "devanagari":
        return LangGuess("hi", script, True)
    if script == "tamil":
        return LangGuess("ta", script, True)
    toks = tokens(normalize(text))
    words = [t for t in toks if not t.isdigit()]
    hing = sum(2 for t in words if t in _HINGLISH_STRONG) + sum(1 for t in words if t in _HINGLISH_WEAK)
    tang = sum(2 for t in words if t in _TANGLISH_STRONG) + sum(1 for t in words if t in _TANGLISH_WEAK)
    eng = sum(1 for t in words if t in _ENGLISH)
    if tang >= 2 and tang > hing:
        return LangGuess("tanglish", "latin", True)
    if hing >= 2 and hing >= eng:
        return LangGuess("hinglish", "latin", True)
    if eng >= 2 or (eng >= 1 and len(words) >= 3 and hing == 0 and tang == 0):
        return LangGuess("en", "latin", True)
    # No signal ("STOP", "ok", "400021"): keep the conversation's language.
    if previous in LANGS:
        return LangGuess(previous, _script_for(previous), False)
    return LangGuess("en", "latin", False)


def _script_for(lang: str) -> str:
    return {"hi": "devanagari", "ta": "tamil"}.get(lang, "latin")


def has_any(norm: str, phrases: Iterable[str]) -> bool:
    """Phrase match: word-bounded for Latin phrases, substring for Indic scripts."""
    return any(_phrase_re(p).search(norm) for p in phrases)


def last_pos(norm: str, phrases: Iterable[str]) -> int:
    """Start index of the last match of any phrase, or -1."""
    best = -1
    for p in phrases:
        for m in _phrase_re(p).finditer(norm):
            best = max(best, m.start())
    return best


def find_any(norm: str, phrases: Iterable[str]) -> str | None:
    for p in phrases:
        if _phrase_re(p).search(norm):
            return p
    return None


_RE_CACHE: dict[str, re.Pattern[str]] = {}


def _phrase_re(phrase: str) -> re.Pattern[str]:
    rx = _RE_CACHE.get(phrase)
    if rx is None:
        p = normalize(phrase)
        if _LATIN.search(p) or p.isdigit():
            body = r"\s+".join(re.escape(w) for w in p.split(" "))
            rx = re.compile(rf"(?<![a-z0-9]){body}(?![a-z0-9])")
        else:
            rx = re.compile(re.escape(p))
        _RE_CACHE[phrase] = rx
    return rx
