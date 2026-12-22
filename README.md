# Dellivery NDR Rescue Agent

AI agent that rescues failed cash-on-delivery shipments (NDRs) for Dellivery: it reaches the
customer on a WhatsApp-style chat in their own language, fixes the delivery problem, and writes
the result back to Dellivery's TMS.

> Work in progress. Done: Phase 1 (discovery), 2 (foundation: DB, TMS client, outbox, chaos test), 3 (conversation agent and eval hooks), 4 (evaluation). Next: Phase 5 (chat UI, ops console, reminders, brand config).

## Docs
- [`docs/discovery.md`](docs/discovery.md): users, today's process, success metrics, scope, risks, assumptions
- [`docs/pack_analysis.md`](docs/pack_analysis.md): schemas, distributions, transcript requirements, edge cases
- [`docs/tms_observed.md`](docs/tms_observed.md): how the TMS sandbox really behaves (probed, not guessed)
- [`docs/decisions.md`](docs/decisions.md): ADR log
- [`docs/eval_report.md`](docs/eval_report.md): latest `make eval` results (golden, hold-out and pack suites, clean and faulty TMS)

## Scripts
- `python scripts/probe_tms.py`: re-run the TMS probe (about 8 minutes; stays under the rate limit)
- `python scripts/probe_tms.py --only-extra`: follow-up experiments only
- `python scripts/dump_tms_ndrs.py`: dump a fresh tenant's 2,000 seeded NDRs to `data/`
- `make eval` (`python -m scripts.run_eval`): run the eval suites and rewrite `docs/eval_report.md`; `make eval ARGS="--llm --suites golden,hold-out --out docs/eval_report_llm.md"` adds the configured LLM fallback (keeps a free-tier quota in budget)
- `python -m scripts.llm_smoke`: one live check of the configured LLM (`--list-models` shows the model ids your key can use). Set `LLM_PROVIDER` (groq, xai, openai, anthropic), `LLM_API_KEY` and `LLM_MODEL_NLU/NLG` in `.env`; see ADR-019

## Input pack
Put `dellivery_pack_v1.1.zip` in `pack/` and unzip it there. The pack is not committed.

## Running locally (so far)

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"   # or .venv/bin/python
cp .env.example .env
make check        # ruff + mypy + pytest (includes the 500-run chaos test)
make chaos        # just the chaos tests, with fault stats printed
make eval         # eval suites -> docs/eval_report.md (about 40 s)
RUN_LIVE_TMS=1 .venv/Scripts/python -m pytest -m live   # optional: against the real sandbox
make dev          # API on :8000 (GET /healthz)
```
