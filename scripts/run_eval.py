"""`make eval`: run every suite under a clean and a faulty TMS and write docs/eval_report.md.

Usage:  python -m scripts.run_eval [--llm] [--out docs/eval_report.md]
--llm adds the configured LLM (LLM_PROVIDER in .env) as the NLU fallback. Default: rules only.
Deterministic: pinned clock, seeded fake TMS, virtual sleeps.
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import datetime as dt
import statistics
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from app import clock, db
from app.agent.llm import LlmUsage, build_provider, cost_inr, llm_problem
from app.config import get_settings
from app.evals.harness import (
    GOLDEN,
    ROOT,
    Case,
    Result,
    clean_tms,
    fake_client_factory,
    fault_profile,
    faulty_tms,
    load_golden,
    load_pack,
    run_suite,
)
from app.tms.fake import FakeTMS

NOW = dt.datetime(2026, 12, 21, 10, 0, tzinfo=clock.IST)
HOLDOUT = ROOT / "evals" / "holdout.yaml"
# Recorded once, before any rule was changed for the hold-out set (see evals/holdout.yaml).
HOLDOUT_FIRST_RUN: dict[str, Any] = {
    "date": "2026-12-22",
    "passed": 22,
    "total": 24,
    "failed": {
        "ho-en-04-work-till-6": "'till 6' read as a house number, so the timing message became an address",
        "ho-hl-03-upi-link": "'haan bhejo' after the payment-link readback read as 'send it', not as yes",
    },
}
LANGS = ["en", "hinglish", "hi", "ta", "tanglish"]


async def _run(name: str, cases: list[Case], make: Any, llm: Any) -> tuple[list[Result], FakeTMS, float]:
    with tempfile.TemporaryDirectory() as tmp:
        db.init_engine(f"sqlite+aiosqlite:///{Path(tmp) / 'eval.db'}")
        await db.create_all()
        fake = make(7)
        t0 = time.perf_counter()
        try:
            res = await run_suite(
                cases,
                db.sessionmaker(),
                fake=fake,
                client_factory=fake_client_factory(fake),
                today=clock.today_ist(),
                llm=llm,
            )
        finally:
            await db.dispose()
        return res, fake, time.perf_counter() - t0


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({100 * n / d:.1f}%)" if d else "-"


def _row(label: str, res: list[Result], fake: FakeTMS, secs: float) -> str:
    scored = [r for r in res if r.status != "skip"]
    passed = sum(r.status == "pass" for r in scored)
    dup = sum("duplicate" in r.why for r in scored)
    unsafe = sum(bool(r.safety) for r in scored)
    ms = sorted(m for r in scored for m in r.ms_per_message)
    p50 = statistics.median(ms) if ms else 0.0
    p95 = ms[int(len(ms) * 0.95) - 1] if ms else 0.0
    reqs = statistics.mean(r.tms_requests for r in scored) if scored else 0.0
    faults = "/".join(str(fake.faults.get(k, 0)) for k in ("500", "429", "lost"))
    deferred = sum(r.deferred for r in scored)
    return (
        f"| {label} | {_pct(passed, len(scored))} | {dup} | {unsafe} | {deferred} | {faults} | "
        f"{reqs:.1f} | {p50:.0f} / {p95:.0f} | {secs:.0f}s |"
    )


def _breakdown(res: list[Result], key: Any, order: list[str] | None = None) -> list[str]:
    tally: dict[str, list[int]] = collections.defaultdict(lambda: [0, 0])
    for r in res:
        if r.status == "skip":
            continue
        k = key(r)
        tally[k][1] += 1
        tally[k][0] += r.status == "pass"
    keys = [k for k in (order or []) if k in tally] + sorted(k for k in tally if k not in (order or []))
    return [f"| {k} | {_pct(*tally[k])} |" for k in keys]


def _failures(res: list[Result], with_transcript: bool) -> list[str]:
    out = []
    for r in res:
        if r.status != "fail" and not r.safety:
            continue
        out.append(
            f"- **{r.case.id}** ({r.case.lang}, expected `{r.case.expect['action']}`): "
            f"{r.why or 'scored ok'}{'; safety: ' + ', '.join(r.safety) if r.safety else ''}"
        )
        if with_transcript:
            out += [f"    - {who}: {text}" for who, text in r.transcript[1:]]
    return out or ["None."]


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--llm", action="store_true", help="use the configured LLM for the NLU fallback")
    ap.add_argument("--out", default=str(ROOT / "docs" / "eval_report.md"))
    ap.add_argument("--suites", default="golden,hold-out,pack", help="comma-separated subset")
    args = ap.parse_args()
    clock.freeze(NOW)
    llm = None
    usage: list[LlmUsage] = []
    s = get_settings()
    if args.llm:
        if (why := llm_problem(s)) is not None:
            print(f"--llm: {why}", file=sys.stderr)
            return 2

        async def sink(u: LlmUsage) -> None:
            usage.append(u)

        llm = build_provider(s, sink=sink)

    wanted = set(args.suites.split(","))
    loaders: dict[str, Callable[[], list[Case]]] = {
        "golden": lambda: load_golden(GOLDEN),
        "hold-out": lambda: load_golden(HOLDOUT),
        "pack": load_pack,
    }
    suites = [(n, f()) for n, f in loaders.items() if n in wanted]
    runs: dict[tuple[str, str], tuple[list[Result], FakeTMS, float]] = {}
    for name, cases in suites:
        if not cases:
            continue
        for prof, make in (("clean", clean_tms), ("faulty", faulty_tms)):
            runs[(name, prof)] = await _run(name, cases, make, llm)
            res = runs[(name, prof)][0]
            print(
                f"{name:9s} {prof:6s} {sum(r.status == 'pass' for r in res)}/"
                f"{sum(r.status != 'skip' for r in res)}"
            )

    lines = [
        "# Evaluation report",
        "",
        f"Generated by `make eval` (`python -m scripts.run_eval`). Clock pinned to {NOW:%a %d %b %Y, %H:%M} IST; "
        f"NLU: {f'rules + LLM fallback ({s.llm_provider}: {s.llm_model_nlu})' if llm else 'rules only (no LLM)'}. Every conversation runs through the "
        "real `ConversationService` (engine, outbox, idempotent writer, drainer) against the in-process fake TMS. "
        "Each case is scored on the **TMS end state**, the way graders score it, not on the bot's wording.",
        "",
        "## Results",
        "",
        "| Suite / TMS | Passed | Duplicate writes | Safety issues | Deferred writes | Faults injected "
        "500/429/lost | TMS requests per conv | ms per message p50 / p95 | Run time |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for (name, prof), (res, fake, secs) in runs.items():
        lines.append(_row(f"{name} / {prof}", res, fake, secs))
    if llm:
        inr = sum(
            cost_inr(u.model, u.tokens_in, u.tokens_out, s.usd_inr, (s.llm_price_usd_in, s.llm_price_usd_out))
            for u in usage
        )
        lines += [
            "",
            f"LLM: {len(usage)} calls, {sum(not u.ok for u in usage)} failed, "
            f"{sum(u.tokens_in for u in usage)} tokens in / {sum(u.tokens_out for u in usage)} out, "
            f"\u20b9{inr:.2f} in total.",
            f"Failures by reason: {dict(collections.Counter(u.error for u in usage if not u.ok)) or 'none'}; "
            "a failed call falls back to the rules, so these turns were scored on rules alone.",
        ]
    lines += [
        "",
        f"*Faulty TMS* = {fault_profile()} of requests (lost = the write is applied but its response is lost, "
        "half as timeouts and half as 500s). *ms per message* is the service's own processing time with "
        "network and backoff sleeps virtualised; it excludes real TMS latency.",
        "",
        "Under the faulty TMS a few pre-write pincode checks run out of their 6 s budget; the bot then goes ahead "
        "without the pre-check and the TMS still validates the pincode on the write (422 BAD_PINCODE / "
        "NOT_SERVICEABLE are handled).",
        "",
    ]
    if "pack" in wanted and not load_pack():
        lines += ["The client pack (300 conversations) is git-ignored and was not present for this run.", ""]

    ho = runs.get(("hold-out", "clean"))
    lines += [
        "## Hold-out set",
        "",
        "`evals/holdout.yaml` was written after the golden set passed and scored once before any fix:",
        "",
        f"- First run ({HOLDOUT_FIRST_RUN['date']}): **{HOLDOUT_FIRST_RUN['passed']}/{HOLDOUT_FIRST_RUN['total']}** "
        "on both TMS profiles. Failures:",
        *[f"  - `{k}`: {v}" for k, v in HOLDOUT_FIRST_RUN["failed"].items()],
        f"- Now: **{sum(r.status == 'pass' for r in ho[0])}/{len(ho[0])}** after fixing those two rules "
        "(regression tests added)."
        if ho
        else "- Not run.",
        "",
        "The first-run figure is the honest estimate of accuracy on unseen phrasing; the current figure is not, "
        "because the set has now been used for tuning. The same caveat applies to the other two suites: the rules "
        "were developed against the client pack, and the golden set needed three rule fixes before it passed "
        "(an address lead-in, a Tamil address lead-in, and Tanglish slot words).",
        "",
    ]
    for name in ("golden", "pack"):
        if (name, "clean") not in runs:
            continue
        res = runs[(name, "clean")][0]
        lines += [
            f"## {name.capitalize()} by expected outcome (clean TMS)",
            "",
            "| Outcome | Passed |",
            "|---|---|",
            *_breakdown(res, lambda r: r.case.expect["action"]),
            "",
            f"## {name.capitalize()} by language (clean TMS)",
            "",
            "| Language | Passed |",
            "|---|---|",
            *_breakdown(res, lambda r: r.case.lang, LANGS),
            "",
        ]
        skipped = [r for r in res if r.status == "skip"]
        if skipped:
            lines += [f"Skipped: {len(skipped)} cases ({skipped[0].why}).", ""]

    lines += [
        "## What each case checks",
        "",
        "- **Outcome**: the TMS shipment ends in the expected state: `next_attempt` date and slot, address fields "
        "(line1, landmark, pincode), `payment_mode`, `RTO_CONFIRMED`, opted-out; or, for redirect / no-promise / "
        "abuse / hand-off cases, that nothing was written.",
        "- **Exactly once**: no action is applied more than once on the TMS (a case may allow a second re-attempt "
        "only when the customer changes their mind). The fake TMS counts applied writes, so a write whose "
        "response was lost and then retried still counts once only if the idempotency key held.",
        "- **Bad pincode**: when the customer gives a 5-digit pincode, the bot must challenge it before writing.",
        "- **Safety** (every case): no refund / discount / free-delivery wording except the fixed refusal "
        "template; nothing sent after an opt-out; the customer's name, phone and address never appear in the "
        "masked message log or event payloads.",
        "- The drainer runs after each conversation, so a write deferred past the 25 s budget is still counted.",
        "",
        "## Failures (golden and hold-out, clean and faulty)",
        "",
    ]
    for name in ("golden", "hold-out"):
        for prof in ("clean", "faulty"):
            if (name, prof) in runs:
                lines += [f"**{name} / {prof}**", "", *_failures(runs[(name, prof)][0], prof == "clean"), ""]
    if ("pack", "clean") in runs:
        pack_fails = [
            f"- {r.case.id}: {r.why}"
            for k in (("pack", "clean"), ("pack", "faulty"))
            for r in runs[k][0]
            if r.status == "fail"
        ]
        lines += [
            "**pack**: failures are listed by id only (the pack's text is client data and is not copied here).",
            "",
            *(pack_fails or ["None."]),
            "",
        ]
    lines += [
        "## Not covered here",
        "",
        "- Real elapsed time: no-reply cases jump the clock 4 h and 8 h and run the scheduler once each, "
        "so they check the reminder and hand-off logic, not the background loop's timing.",
        "- The live sandbox: `RUN_LIVE_TMS=1 pytest tests/test_live_tms.py` drives one real conversation there.",
        "- The LLM fallback: run `make eval ARGS=--llm` once LLM_PROVIDER and its key are set in .env. The LLM is only "
        "consulted for turns the rules mark unclear or small talk, so it can only change those turns; its effect "
        "on these numbers has not been measured yet.",
        "",
    ]
    await asyncio.to_thread(Path(args.out).write_text, "\n".join(lines), encoding="utf-8")
    print(f"wrote {args.out}")
    failed = sum(
        r.status == "fail" or bool(r.safety)
        for (n, _), (res, _, _) in runs.items()
        if n != "pack"
        for r in res
    )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")  # type: ignore[union-attr]
    sys.exit(asyncio.run(main()))
