"""The OpenAI-compatible provider (xAI Grok, Groq, ...) against a fake /chat/completions endpoint."""

from __future__ import annotations

import datetime as dt
import json
from typing import Any

import httpx
import pytest

from app.agent import nlu
from app.agent.llm import LlmUsage, OpenAICompatProvider, build_provider, llm_problem
from app.config import Settings

GOOD = {
    "intent": "reschedule",
    "confidence": 0.9,
    "day_offset": 1,
    "weekday": "none",
    "date_iso": "",
    "slot": "evening",
    "beyond_window": False,
}


def fake(replies: list[Any], seen: list[dict[str, Any]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "grok-b"}, {"id": "grok-a"}]})
        seen.append({"auth": request.headers.get("Authorization"), **json.loads(request.content)})
        r = replies.pop(0)
        if isinstance(r, int):
            return httpx.Response(r, json={"error": {"message": "nope"}})
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": r}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 120, "completion_tokens": 30},
            },
        )

    return httpx.MockTransport(handler)


def provider(replies: list[Any], seen: list[dict[str, Any]], usage: list[LlmUsage]) -> OpenAICompatProvider:
    async def sink(u: LlmUsage) -> None:
        usage.append(u)

    return OpenAICompatProvider(
        "xai-test",
        base_url="https://llm.test/v1",
        model_nlu="m-nlu",
        model_nlg="m-nlg",
        timeout_s=5,
        sink=sink,
        transport=fake(replies, seen),
    )


async def test_classify_parses_json_and_records_usage() -> None:
    seen: list[dict[str, Any]] = []
    usage: list[LlmUsage] = []
    p = provider([json.dumps(GOOD)], seen, usage)
    out = await p.classify("kal sham ko aa jao", {"bot_last_question": "date"})
    assert out == GOOD
    body = seen[0]
    assert body["model"] == "m-nlu" and body["response_format"] == {"type": "json_object"}
    assert body["auth"] == "Bearer xai-test"
    assert usage[0].ok and usage[0].tokens_in == 120 and usage[0].tokens_out == 30


async def test_classify_tolerates_think_tags_fences_and_loose_types() -> None:
    raw = '<think>hmm</think>\n```json\n{"intent": "pay_online", "confidence": "0.8", "day_offset": "2", "slot": "MORNING"}\n```'
    out = await provider([raw], [], []).classify("UPI chalega?", {})
    assert out is not None
    assert out["intent"] == "pay_online" and out["day_offset"] == 2 and out["slot"] == "morning"
    assert out["weekday"] == "none" and out["date_iso"] == "" and out["beyond_window"] is False


async def test_bad_json_retries_once_then_gives_up() -> None:
    seen: list[dict[str, Any]] = []
    assert await provider(["not json", '{"intent": "dance"}'], seen, []).classify("hmm", {}) is None
    assert len(seen) == 2
    assert await provider(["not json", json.dumps(GOOD)], [], []).classify("hmm", {}) == GOOD


@pytest.mark.parametrize("status", [401, 429, 500])
async def test_http_errors_fall_back_to_rules(status: int) -> None:
    usage: list[LlmUsage] = []
    assert await provider([status], [], usage).classify("hmm", {}) is None
    assert usage[0].error == f"http_{status}" and not usage[0].ok


async def test_unmasked_text_is_never_sent() -> None:
    seen: list[dict[str, Any]] = []
    p = provider([json.dumps(GOOD)], seen, [])
    assert await p.classify("call me on 9876543210", {}) is None
    assert await p.rewrite("Draft", "my number is 9876543210", "en") is None
    assert seen == []


async def test_rewrite_and_list_models() -> None:
    seen: list[dict[str, Any]] = []
    p = provider(["Sure, which day works for you?"], seen, [])
    assert await p.rewrite("Which day works?", "hello", "en") == "Sure, which day works for you?"
    assert seen[0]["model"] == "m-nlg" and "response_format" not in seen[0]
    assert await p.list_models() == ["grok-a", "grok-b"]


async def test_nlu_uses_the_provider_only_when_rules_cannot_place_the_message() -> None:
    seen: list[dict[str, Any]] = []
    p = provider([json.dumps(GOOD)], seen, [])
    today = dt.date(2026, 12, 21)
    u = await nlu.understand(
        "tomorrow evening",
        today=today,
        expect="date",
        prev_lang="en",
        llm=p,
        masked_text="tomorrow evening",
        llm_context={},
    )
    assert u.intent == nlu.RESCHEDULE and seen == []  # rules handled it
    u = await nlu.understand(
        "abhi office mein hoon, baad mein dekhte hain",
        today=today,
        expect="date",
        prev_lang="hinglish",
        llm=p,
        masked_text="abhi office mein hoon, baad mein dekhte hain",
        llm_context={},
    )
    assert len(seen) == 1 and u.source == "llm"


def test_config_and_factory() -> None:
    base = {"_env_file": None, "llm_enabled": True}
    assert llm_problem(Settings(**base, llm_provider="xai")) == "set LLM_API_KEY"
    s = Settings(**base, llm_provider="xai", llm_api_key="k")
    assert "LLM_MODEL_NLU" in (llm_problem(s) or "")
    s = Settings(**base, llm_provider="groq", llm_api_key="k", llm_model_nlu="m", llm_model_nlg="m")
    assert llm_problem(s) is None and isinstance(build_provider(s), OpenAICompatProvider)
    assert "LLM_BASE_URL" in (llm_problem(Settings(**base, llm_provider="openai")) or "")
    local = Settings(
        **base,
        llm_provider="openai",
        llm_base_url="http://localhost:11434/v1",
        llm_model_nlu="m",
        llm_model_nlg="m",
    )
    assert llm_problem(local) is None  # a local server needs no key
    assert build_provider(Settings(**base, llm_provider="xai")) is None
    assert llm_problem(Settings(**base, llm_provider="anthropic")) == "set ANTHROPIC_API_KEY"
    assert llm_problem(Settings(_env_file=None, llm_enabled=False)) == "LLM_ENABLED=false"


def test_env_example_parses() -> None:
    s = Settings(_env_file=".env.example")
    assert s.llm_provider == "groq" and s.llm_api_key == "" and s.llm_model_nlu == ""


async def test_reasoning_effort_is_sent_when_set() -> None:
    seen: list[dict[str, Any]] = []
    p = provider([json.dumps(GOOD)], seen, [])
    p.reasoning_effort = "low"
    await p.classify("hmm", {})
    assert seen[0]["reasoning_effort"] == "low"
