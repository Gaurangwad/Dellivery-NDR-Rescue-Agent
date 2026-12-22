"""Every reviewed template renders in every language, in the right script, without promises."""

from __future__ import annotations

import string

import pytest

from app.agent.guard import _PROMISE, check
from app.agent.templates import T
from app.agent.text import LANGS, script_of

SCRIPT = {"hi": "devanagari", "ta": "tamil", "en": "latin", "hinglish": "latin", "tanglish": "latin"}
ALLOWED_PROMISE_WORDS = {"no_promise"}  # it names what we *can't* do


@pytest.mark.parametrize("key", sorted(T))
def test_template_complete_and_safe(key: str) -> None:
    fields = {f for v in T[key].values() for _, f, _, _ in string.Formatter().parse(v) if f}
    params = dict.fromkeys(fields, "X")
    for lang in LANGS:
        assert lang in T[key], f"{key} missing {lang}"
        text = T[key][lang].format(**params)
        if key not in ALLOWED_PROMISE_WORDS:
            assert not _PROMISE.search(text), f"{key}/{lang}: {_PROMISE.search(text)}"
        if len(text) > 12 and not key.startswith("why_"):
            assert script_of(text) == SCRIPT[lang], f"{key}/{lang} script"


def test_guard_blocks_new_promises_and_numbers() -> None:
    draft = "Sorry, I didn't quite get that. Which day suits you?"
    assert (
        check("No worries! We'll give you free delivery. Which day suits you?", draft, "en") == "promise_word"
    )
    assert check("Which day suits you? Call 9876543210.", draft, "en") is not None
    assert check("कौन सा दिन ठीक रहेगा?", draft, "en") == "script"
    assert check("Sorry, I didn't catch that. Which day works for you?", draft, "en") is None
