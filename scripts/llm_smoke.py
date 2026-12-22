"""Exercise the configured LLM once, for real: NLU fallback + guarded rephrasing.

Usage:  python -m scripts.llm_smoke                 # ~10 small requests
        python -m scripts.llm_smoke --list-models   # which model ids your key can use
Reads LLM_PROVIDER / LLM_API_KEY / LLM_MODEL_NLU / LLM_MODEL_NLG from .env (or ANTHROPIC_API_KEY
with LLM_PROVIDER=anthropic). Sends masked text only; never prints the key.
"""

from __future__ import annotations

import argparse
import asyncio
import datetime as dt
import sys

from app.agent import guard, nlu
from app.agent.llm import PRESETS, LlmUsage, OpenAICompatProvider, build_provider, cost_inr, llm_problem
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--list-models", action="store_true")
    args = ap.parse_args()
    s = get_settings()
    if args.list_models:
        if s.llm_provider == "anthropic":
            print("Claude models: claude-opus-5-5, claude-sonnet-5-5, claude-haiku-5-5")
            return 0
        base = s.llm_base_url or PRESETS.get(s.llm_provider, "")
        if not (base and s.llm_api_key):
            print("Set LLM_PROVIDER and LLM_API_KEY (and LLM_BASE_URL for 'openai') in .env first.")
            return 2
        lister = OpenAICompatProvider(s.llm_api_key, base_url=base, model_nlu="", model_nlg="", timeout_s=20)
        print("\n".join(await lister.list_models()))
        return 0
    if (why := llm_problem(s)) is not None:
        print(f"LLM not configured: {why}.")
        return 2
    usages: list[LlmUsage] = []

    async def sink(u: LlmUsage) -> None:
        usages.append(u)

    llm = build_provider(s, sink=sink)
    assert llm is not None
    print(
        f"provider={s.llm_provider} nlu={s.llm_model_nlu or 'default'} nlg={s.llm_model_nlg or 'default'}\n"
    )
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
    price = (s.llm_price_usd_in, s.llm_price_usd_out)
    inr = sum(cost_inr(u.model, u.tokens_in, u.tokens_out, s.usd_inr, price) for u in usages)
    errors = sorted({u.error for u in usages if u.error})
    print(
        f"\ncalls={len(usages)} ok={ok} tokens_in={tin} tokens_out={tout} cost=₹{inr:.2f} "
        f"p50_latency={sorted(u.latency_ms for u in usages)[len(usages) // 2] if usages else 0}ms errors={errors}"
    )
    return 0 if usages and ok == len(usages) else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(asyncio.run(main()))
