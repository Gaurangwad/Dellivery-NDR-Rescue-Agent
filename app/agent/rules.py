"""Deterministic NLU: lexicons and patterns for en / hi / hinglish / ta / tanglish.

Every intent that triggers a TMS write or a legal duty (STOP) is recognised here first; the
LLM is consulted only when these rules find nothing. Lists are deliberately explicit so a
reviewer can read exactly what each intent responds to.
"""

from __future__ import annotations

import re

from app.agent.text import has_any, normalize, tokens

# ---------------------------------------------------------------- opt-out (ADR-009)

_STOP_EXACT = {
    "stop",
    "stop all",
    "stop it all",
    "unsubscribe",
    "opt out",
    "optout",
    "opt-out",
    "stop messages",
    "stop messaging",
    "stop msgs",
    "stop sms",
    "stop whatsapp",
    "stop texting",
    "band",
    "band karo",
    "bas band karo",
    "बंद",
    "बंद करो",
    "बंद कीजिए",
    "रोको",
    "நிறுத்து",
    "நிறுத்துங்கள்",
    "niruthu",
    "nirutthu",
    "niruthunga",
    "stop pls",
    "stop please",
    "please stop",
    "pls stop",
}
_UNSUB = (
    "unsubscribe",
    "opt out",
    "opt-out",
    "remove my number",
    "do not contact",
    "don't contact",
    "dont contact",
    "stop contacting",
    "mujhe message mat",
    "message mat karo",
    "मुझे मैसेज मत",
    "தொடர்பு கொள்ள வேண்டாம்",
)
# A stop/negation word directly governing a messaging word. Intermediate words are limited to a
# closed list so "I don't understand your message" or "I never got any message" do not match.
_MID = r"(?:(?:sending|send|me|any|more|these|those|the|such|your|us|whatsapp|on)\s+){0,4}"
_OPTOUT_RX = [
    re.compile(
        rf"\b(?:stop|don't|dont|do not|never|no more|quit)\s+{_MID}"
        r"(?:messag\w*|msgs?|sms|texts?|texting|whatsapps?|contacting me|calling me)\b"
    ),
    re.compile(r"\b(?:messages?|msgs?|sms|whatsapp|texts?)\s+(?:\w+\s+){0,2}?(?:mat|band|bandh)\b"),
    re.compile(r"\b(?:bhejna|bhejo|bhejte|bhejne)\s+(?:\w+\s+)?band\b"),
    re.compile(r"\b(?:mat|band)\s+(?:bhejo|bhejna|bhejiye|karo\s+message)\b"),
    re.compile(r"(?:मैसेज|मेसेज|संदेश|मेसेजेस)\S*\s+(?:\S+\s+){0,2}?(?:मत|बंद)"),
    re.compile(r"(?:भेजना|भेजें|भेजो)\s+(?:\S+\s+)?बंद"),
    re.compile(r"(?:மெசேஜ்|செய்தி|மெசேஜ)\S*\s+(?:\S+\s+){0,2}?(?:வேண்டாம்|அனுப்பாதீர்கள்|அனுப்பாதீங்க|நிறுத்து)"),
    re.compile(r"வேண்டாம்\s+(?:மெசேஜ்|செய்தி)"),
    re.compile(
        r"\b(?:message|msg|messages)\s+(?:\w+\s+){0,2}?(?:vendam|vendaam|venaam|anuppadhinga|anupadhinga|niruthunga)\b"
    ),
]


def is_opt_out(norm: str) -> bool:
    bare = re.sub(r"[^\w\s\u0900-\u097f\u0b80-\u0bff']", " ", norm)
    bare = re.sub(r"\s+", " ", bare).strip()
    if bare in _STOP_EXACT:
        return True
    if has_any(bare, _UNSUB):
        return True
    return any(rx.search(bare) for rx in _OPTOUT_RX)


# ---------------------------------------------------------------- abuse

_ABUSE = (
    "idiot",
    "idiots",
    "stupid",
    "useless",
    "moron",
    "morons",
    "dumb",
    "shut up",
    "go to hell",
    "worst company",
    "worst service",
    "bloody",
    "nonsense",
    "rubbish",
    "pathetic",
    "loser",
    "losers",
    "fuck",
    "fucking",
    "f***",
    "fck",
    "wtf",
    "shit",
    "bullshit",
    "bastard",
    "bitch",
    "asshole",
    "screw you",
    "get lost",
    "jerk",
    "stop wasting my time",
    "wasting my time",
    "bekaar",
    "bekar",
    "bakwas",
    "bakwaas",
    "pagal",
    "dimaag mat khao",
    "dimag mat khao",
    "chutiya",
    "chutiye",
    "madarchod",
    "bhenchod",
    "behenchod",
    "bc",
    "mc",
    "saala",
    "saale",
    "kamina",
    "kameena",
    "harami",
    "gadha",
    "gadhe",
    "ullu",
    "nalayak",
    "naalayak",
    "bhaad mein jao",
    "chup kar",
    "chup raho",
    "jhalla",
    "ghatiya",
    "faltu",
    "faltu log",
    "बेकार",
    "बकवास",
    "पागल",
    "परेशान मत करो",
    "परेशान मत कीजिए",
    "दिमाग मत खाओ",
    "कमीने",
    "कमीना",
    "हरामी",
    "घटिया",
    "नालायक",
    "चुप रहो",
    "चुप कर",
    "गधे",
    "उल्लू",
    "भाड़ में जाओ",
    "பயனற்ற",
    "பயனற்றவர்கள்",
    "முட்டாள்",
    "தொல்லை செய்யாதீர்கள்",
    "தொல்லை பண்ணாதீங்க",
    "போடா",
    "போடி",
    "நாயே",
    "கேவலம்",
    "லூசு",
    "loosu",
    "poda",
    "podi",
    "naaye",
    "muttal",
    "kevalam",
    "thollai pannadheenga",
    "waste fellow",
    "waste fellows",
)


def is_abusive(norm: str) -> bool:
    return has_any(norm, _ABUSE)


# ---------------------------------------------------------------- promises (discount / refund)

_PROMISE_DEMAND = (
    "discount",
    "% off",
    "percent off",
    "refund",
    "cashback",
    "cash back",
    "free delivery",
    "free shipping",
    "for free",
    "free of cost",
    "coupon",
    "voucher",
    "compensation",
    "compensate",
    "money back",
    "waive",
    "waiver",
    "reduce the price",
    "lower the price",
    "price kam",
    "kam karo",
    "free mein",
    "muft",
    "chhoot",
    "chhut",
    "chut do",
    "paise wapas",
    "paisa wapas",
    "paise vapas",
    "छूट",
    "डिस्काउंट",
    "रिफंड",
    "पैसे वापस",
    "मुफ्त",
    "कम करो",
    "தள்ளுபடி",
    "ரீஃபண்ட்",
    "பணத்தை திருப்பி",
    "இலவசம்",
    "இலவச",
    "thallupadi",
    "refund pannunga",
)


def is_promise_demand(norm: str) -> bool:
    return has_any(norm, _PROMISE_DEMAND) or bool(re.search(r"\d+\s*%", norm))


# ---------------------------------------------------------------- not ordered / refuse / return

_NOT_ORDERED = (
    "never ordered",
    "didn't order",
    "did not order",
    "didnt order",
    "not ordered",
    "haven't ordered",
    "have not ordered",
    "havent ordered",
    "not my order",
    "i didn't place",
    "i did not place",
    "never placed",
    "not mine",
    "someone else ordered",
    "wrong person",
    "not ordered by me",
    "order nahi kiya",
    "order hi nahi kiya",
    "maine order nahi",
    "maine nahi mangaya",
    "nahi mangaya",
    "mangwaya nahi",
    "mangaya hi nahi",
    "mera order nahi",
    "order nahin kiya",
    "ऑर्डर नहीं किया",
    "आर्डर नहीं किया",
    "नहीं मंगाया",
    "मंगाया ही नहीं",
    "मेरा ऑर्डर नहीं",
    "ऑर्डर ही नहीं",
    "ஆர்டர் செய்யவில்லை",
    "ஆர்டர் பண்ணல",
    "ஆர்டர் பண்ணவில்லை",
    "நான் ஆர்டர் செய்யல",
    "order pannala",
    "order panala",
    "order pannalai",
    "order seiyala",
    "order seiyavillai",
)
_REFUSE = (
    "don't want",
    "dont want",
    "do not want",
    "no longer want",
    "not interested",
    "cancel",
    "cancel it",
    "return it",
    "send it back",
    "take it back",
    "return the parcel",
    "return the order",
    "don't need",
    "dont need",
    "do not need",
    "no need",
    "not needed",
    "rto",
    "reject",
    "nahi chahiye",
    "nahin chahiye",
    "nai chahiye",
    "nhi chahiye",
    "wapas le jao",
    "wapas le jaao",
    "wapas bhej",
    "vapas le jao",
    "vapas bhej",
    "cancel karo",
    "cancel kar do",
    "cancel kardo",
    "rehne do",
    "nahi lena",
    "nahi lunga",
    "nahi lungi",
    "zarurat nahi",
    "नहीं चाहिए",
    "नही चाहिए",
    "वापस ले",
    "वापस भेज",
    "रद्द",
    "कैंसल",
    "नहीं लेना",
    "जरूरत नहीं",
    "ज़रूरत नहीं",
    "வேண்டாம்",
    "திருப்பி அனுப்பு",
    "திருப்பி எடுத்து",
    "ரத்து",
    "தேவையில்லை",
    "vendam",
    "vendaam",
    "venaam",
    "thiruppi anuppunga",
    "thiruppi eduthutu",
    "cancel pannunga",
    "thevai illai",
    "thevaiyilla",
)


def is_not_ordered(norm: str) -> bool:
    return has_any(norm, _NOT_ORDERED)


def is_refusal(norm: str) -> bool:
    return has_any(norm, _REFUSE)


# ---------------------------------------------------------------- prepaid / cash

_PREPAID = (
    "upi",
    "gpay",
    "google pay",
    "phonepe",
    "phone pe",
    "paytm",
    "online",
    "payment link",
    "pay link",
    "link bhej",
    "link send",
    "send link",
    "send me a link",
    "prepaid",
    "pre-paid",
    "pre paid",
    "card",
    "net banking",
    "netbanking",
    "pay now",
    "pay karta",
    "pay karti",
    "pay kar dunga",
    "pay kar dungi",
    "qr code",
    "bhim",
    "ऑनलाइन",
    "यूपीआई",
    "पेमेंट लिंक",
    "लिंक भेज",
    "ஆன்லைன",
    "யுபிஐ",
    "லிங்க",
    "online la",
    "link anuppunga",
)
_CASH_ISSUE = (
    "no cash",
    "didn't have cash",
    "did not have cash",
    "don't have cash",
    "dont have cash",
    "not have cash",
    "cash not ready",
    "no money",
    "cash nahi",
    "paise nahi",
    "paisa nahi",
    "nakad nahi",
    "cash nahin",
    "नकद नहीं",
    "पैसे नहीं",
    "कैश नहीं",
    "பணம் இல்லை",
    "காசு இல்லை",
    "பணம் இல்ல",
    "காசு இல்ல",
    "panam illa",
    "kaasu illa",
    "cash illa",
)


def wants_prepaid(norm: str) -> bool:
    return has_any(norm, _PREPAID)


def has_cash_issue(norm: str) -> bool:
    return has_any(norm, _CASH_ISSUE)


# ---------------------------------------------------------------- off-topic / human / smalltalk

_OFF_TOPIC = (
    "cricket",
    "score",
    "match",
    "ipl",
    "weather",
    "movie",
    "film",
    "news",
    "joke",
    "recommend",
    "suggest a",
    "suggest me",
    "which phone",
    "good phone",
    "best phone",
    "stock",
    "share price",
    "who won",
    "kaun jeeta",
    "kon jeeta",
    "batao koi",
    "accha phone",
    "acha phone",
    "election",
    "मैच",
    "क्रिकेट",
    "मौसम",
    "फिल्म",
    "जीता",
    "மேட்ச்",
    "கிரிக்கெட்",
    "ஜெயித்தார்",
    "வானிலை",
    "படம்",
    "poem",
    "song",
    "recipe",
    "homework",
    "capital of",
    "translate",
)
_HUMAN = (
    "human",
    "real person",
    "agent",
    "customer care",
    "customer service",
    "manager",
    "supervisor",
    "talk to someone",
    "speak to someone",
    "call me",
    "phone karo",
    "baat karni",
    "baat karao",
    "insaan",
    "kisi se baat",
    "बात करनी",
    "बात कराओ",
    "किसी इंसान",
    "மனிதர்",
    "அழையுங்கள்",
    "pesanum",
)
_GREETING = (
    "hi",
    "hello",
    "hey",
    "namaste",
    "namaskar",
    "vanakkam",
    "नमस्ते",
    "வணக்கம்",
    "good morning",
    "good evening",
    "hii",
    "helo",
)
_THANKS = (
    "thanks",
    "thank you",
    "thx",
    "ty",
    "shukriya",
    "dhanyavaad",
    "dhanyawad",
    "धन्यवाद",
    "शुक्रिया",
    "நன்றி",
    "nandri",
    "great",
    "awesome",
    "cool",
)
_QUESTION_ORDER = (
    "what is this",
    "who is this",
    "which order",
    "what order",
    "kaun sa order",
    "kya hai ye",
    "ye kya hai",
    "यह क्या है",
    "कौन सा ऑर्डर",
    "இது என்ன",
    "எந்த ஆர்டர்",
    "where is my order",
    "kab aayega",
    "when will it come",
    "status",
)

_WANT_DELIVERY = (
    "want it",
    "i want",
    "need it",
    "i need",
    "deliver",
    "send it",
    "bring it",
    "come",
    "re-attempt",
    "reattempt",
    "try again",
    "please send",
    "chahiye",
    "bhej do",
    "bhej dijiye",
    "bhejo",
    "le aao",
    "aa jao",
    "aa jaiye",
    "de do",
    "de jao",
    "चाहिए",
    "भेज दीजिए",
    "भेज दो",
    "आ जाइए",
    "आ जाओ",
    "दे दीजिए",
    "வேண்டும்",
    "வாருங்கள்",
    "அனுப்புங்கள்",
    "கொண்டு வாருங்கள்",
    "venum",
    "vendum",
    "vaanga",
    "anuppunga",
    "kondu vaanga",
)


def is_off_topic(norm: str) -> bool:
    return has_any(norm, _OFF_TOPIC)


def wants_human(norm: str) -> bool:
    return has_any(norm, _HUMAN)


def wants_delivery(norm: str) -> bool:
    return has_any(norm, _WANT_DELIVERY) and not is_refusal(norm)


def is_greeting(norm: str) -> bool:
    return has_any(norm, _GREETING)


def is_thanks(norm: str) -> bool:
    return has_any(norm, _THANKS)


_CONFUSED = (
    "didn't understand",
    "dont understand",
    "don't understand",
    "didnt understand",
    "not clear",
    "what do you mean",
    "samajh nahi aaya",
    "samajh nahi aya",
    "samjha nahi",
    "samjhi nahi",
    "समझ नहीं आया",
    "समझ नहीं",
    "புரியவில்லை",
    "புரியல",
    "puriyala",
    "puriyavillai",
)


def is_confused(norm: str) -> bool:
    return has_any(norm, _CONFUSED)


def asks_about_order(norm: str) -> bool:
    return has_any(norm, _QUESTION_ORDER)


# ---------------------------------------------------------------- confirmations

_YES = {
    "yes",
    "y",
    "yeah",
    "yea",
    "yep",
    "yup",
    "ok",
    "okay",
    "okk",
    "k",
    "sure",
    "correct",
    "confirm",
    "confirmed",
    "right",
    "done",
    "perfect",
    "fine",
    "haan",
    "haa",
    "han",
    "ha",
    "hanji",
    "haanji",
    "ji",
    "theek",
    "thik",
    "sahi",
    "bilkul",
    "ekdum",
    "हां",
    "हाँ",
    "जी",
    "सही",
    "ठीक",
    "बिल्कुल",
    "ஆம்",
    "ஆமாம்",
    "சரி",
    "சரியே",
    "ஆமா",
    "aama",
    "aamam",
    "aamaa",
    "sari",
    "seri",
    "absolutely",
    "proceed",
    "agreed",
}
_YES_PHRASES = (
    "go ahead",
    "please do",
    "do it",
    "that's right",
    "thats right",
    "that is right",
    "sounds good",
    "looks good",
    "kar do",
    "kardo",
    "कर दो",
    "कर दीजिए",
    "pannunga",
    "பண்ணுங்கள்",
    "seiyungal",
    "செய்யுங்கள்",
)
_FILLER = {
    "is",
    "it",
    "it's",
    "its",
    "that",
    "that's",
    "thats",
    "all",
    "good",
    "please",
    "pls",
    "plz",
    "go",
    "ahead",
    "sir",
    "madam",
    "mam",
    "thank",
    "thanks",
    "you",
    "hai",
    "he",
    "h",
    "ji",
    "ke",
    "bhai",
    "bhaiya",
    "very",
    "much",
    "the",
    "address",
    "date",
    "time",
    "slot",
    "details",
    "everything",
    "this",
    "है",
    "जी",
    "धन्यवाद",
    "உள்ளது",
    "நன்றி",
    "nandri",
    "dhanyavad",
    "shukriya",
    "and",
    "also",
    "so",
    "do",
    "it.",
    "true",
    "both",
    "are",
    "looks",
    "sounds",
    "fine",
}
_NO = {
    "no",
    "nope",
    "nah",
    "n",
    "nahi",
    "nahin",
    "nai",
    "nhi",
    "नहीं",
    "नही",
    "ना",
    "இல்லை",
    "இல்ல",
    "illai",
    "illa",
    "wrong",
    "galat",
    "गलत",
    "ग़लत",
    "தவறு",
    "thappu",
    "incorrect",
    "not",
}


def confirmation(norm: str) -> tuple[bool, bool, bool]:
    """(yes, no, pure): `pure` = the message is only a confirmation ("Yes, correct")."""
    toks = tokens(norm)
    if not toks:
        return False, False, False
    yes = any(t in _YES for t in toks) or has_any(norm, _YES_PHRASES)
    no = any(t in _NO for t in toks) or has_any(
        norm, ("not correct", "not right", "sahi nahi", "सही नहीं", "சரி இல்லை", "sari illa")
    )
    if yes and no:
        # "no problem", "haan nahi" style noise: treat as neither, let entities/LLM decide
        if has_any(norm, ("no problem", "no issues", "koi baat nahi")):
            return (
                True,
                False,
                all(t in _YES or t in _FILLER or t in {"no", "problem", "issues"} for t in toks),
            )
        return False, True, False
    vocab = _YES | _FILLER
    pure = yes and all(t in vocab for t in toks) and len(toks) <= 8
    return yes, no, pure


_ADDRESS_WORDS = (
    "address",
    "addr",
    "adress",
    "pata",
    "पता",
    "முகவரி",
    "mugavari",
    "house no",
    "house number",
    "flat no",
    "landmark",
    "pincode",
    "pin code",
    "पिनकोड",
    "பின்கோடு",
    "location",
    "ghar ka number",
    "wrong location",
    "shifted",
    "moved to",
    "new address",
)


def mentions_address(norm: str) -> bool:
    return has_any(norm, _ADDRESS_WORDS)


def norm(text: str) -> str:
    return normalize(text)
