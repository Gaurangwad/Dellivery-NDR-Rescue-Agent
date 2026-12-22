"""Exercise the Claude path once, for real: NLU fallback + guarded rephrasing.

Usage:  python -m scripts.llm_smoke
Needs ANTHROPIC_API_KEY (in .env) or LLM_USE_PROFILE=true after `ant auth login`.
Sends about 10 small requests (a few rupees). Prints intents, guard verdicts, tokens and cost;
never prints credentials or unmasked text.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import sys

from app.agent import guard, nlu
from app.agent.llm import AnthropicProvider, LlmUsage, cost_inr
from app.agent.pii import mask
from app.config import get_settings

TODAY = dt.date.today()

# Messages the rules can't place on their own (checked below), across the languages.
MESSAGES = [
    ("en", "please don't bother me again about this"),
    ("en", "can the delivery person leave it with the security guard downstairs?"),
    ("en", "what does COD even mean"),
    ("hinglish", "abhi office mein hoon, baad mein dekhte hain"),
    ("hinglish", "kuch samajh nahi aaya, kaunsa parcel?"),
    ("hi", "मैं अभी शहर से बाहर हूँ, अगले मंगलवार तक लौटूँगा"),
    ("ta", "இப்போ வேலையில் இருக்கேன், அப்புறம் பேசலாம்"),
    ("en", "my number is 9876543210, ring me when you're close"),
]
REWRITES = [
    ("hinglish", "Sorry, main samajh nahi paaya. Kaunsa din aur time theek rahega?", "kya bol rahe ho"),
    ("ta", "இங்கே உங்கள் Wakefit டெலிவரிக்கு மட்டுமே உதவ முடியும். எந்த நாள் வசதி?", "இன்று மழை வருமா?"),
]


async def main() -> int:
    s = get_settings()
    if not (s.anthropic_api_key or s.llm_use_profile):
        print("No credential: set ANTHROPIC_API_KEY in .env, or LLM_USE_PROFILE=true after `ant auth login`.")
        return 2
    usages: list[LlmUsage] = []

    async def sink(u: LlmUsage) -> None:
        usages.append(u)

    llm = AnthropicProvider(
        s.anthropic_api_key or None,
        model_nlu=s.llm_model_nlu,
        model_nlg=s.llm_model_nlg,
        timeout_s=max(s.llm_timeout_s, 30.0),
        sink=sink,
    )
    print(f"model nlu={s.llm_model_nlu} nlg={s.llm_model_nlg}\n")
    for lang, text in MESSAGES:
        masked = mask(text)
        rules = nlu.understand_rules(text, today=TODAY, expect="date", prev_lang=lang)
        u = await nlu.understand(
            text,
            today=TODAY,
            expect="date",
            prev_lang=lang,
            llm=llm,
            masked_text=masked,
            llm_context={"bot_last_question": "date", "flow": "unreachable", "today": TODAY.isoformat()},
        )
        print(f"[{lang}] {masked}")
        print(f"    rules={rules.intent}  final={u.intent} via {u.source}  llm={u.llm}")
    print()
    for lang, draft, customer in REWRITES:
        out = await llm.rewrite(draft, customer, lang)
        verdict = guard.check(out, draft, lang) if out else "no output"
        print(f"[{lang}] draft:   {draft}\n       rewrite: {out}\n       guard:   {verdict or 'ok'}")
    ok = sum(u.ok for u in usages)
    tin, tout = sum(u.tokens_in for u in usages), sum(u.tokens_out for u in usages)
    inr = sum(cost_inr(u.model, u.tokens_in, u.tokens_out, s.usd_inr) for u in usages)
    errors = sorted({u.error for u in usages if u.error})
    print(
        f"\ncalls={len(usages)} ok={ok} tokens_in={tin} tokens_out={tout} cost=₹{inr:.2f} "
        f"p50_latency={sorted(u.latency_ms for u in usages)[len(usages) // 2] if usages else 0}ms errors={errors}"
    )
    return 0 if usages and ok == len(usages) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    sys.exit(asyncio.run(main()))
