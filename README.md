# Dellivery NDR Rescue Agent

AI agent that rescues failed cash-on-delivery shipments (NDRs) for Dellivery: it reaches the
customer on a WhatsApp-style chat in their own language, fixes the delivery problem, and writes
the result back to Dellivery's TMS.

> Status: Phases 1-5 done (discovery, foundation, agent, evaluation, product). Phase 6 (deploy)
> is ready to go: see [`docs/deploy.md`](docs/deploy.md). Live URLs will be listed here.

**The rule that shapes everything:** the LLM understands and talks; deterministic code decides
and acts. Every TMS write, date, slot, pincode check and refusal comes from code. The LLM only
classifies turns the rules can't place and rephrases some non-transactional replies. It sees
masked text only, and the bot works with it switched off (ADR-016).

## How it fits together

```mermaid
flowchart LR
  subgraph TMS["Dellivery TMS (sandbox)"]
    NDRS[(open NDRs)]
    WRITE[reattempt / address /<br/>payment-mode / rto]
  end
  subgraph App["FastAPI service (one instance)"]
    IN[Intake<br/>poller + webhook + test button]
    AG[Conversation engine<br/>rules-first NLU, guard]
    LLM[[LLM fallback<br/>masked text only]]
    OB[(Outbox<br/>idempotency keys)]
    DR[Drainer<br/>reconcile before resend]
    SCH[Scheduler<br/>1 reminder in 08-21 IST,<br/>then desk queue]
    DB[(Postgres / SQLite<br/>PII encrypted)]
    BUS{{Event bus<br/>ids only}}
  end
  CUST([Customer<br/>/chat/&lt;id&gt;])
  DESK([Ops desk<br/>/console])

  NDRS -- new NDRs --> IN --> AG
  CUST <-- messages --> AG
  AG <-. unclear turns .-> LLM
  AG -- confirmed outcome --> OB --> DR --> WRITE
  SCH --> AG
  AG --> DB
  AG --> BUS -- SSE --> CUST & DESK
  DESK -- takeover / reply / reveal (logged) --> AG
```

- **Customer chat** (`/chat/<id>`): WhatsApp-style, in English, Hindi, Hinglish, Tamil or
  Tanglish. It updates live, shows a banner when a person from the desk takes over, and shuts
  after STOP.
- **Ops console** (`/console`): a filterable list (state, outcome, brand, reason, language,
  needs a person, AWB search). Each conversation has its masked transcript and one timeline of
  agent events, TMS writes (with idempotency key and how each was confirmed), raw TMS calls and
  LLM calls. The desk can take over, reply and hand back. "Show contact details" reveals PII and
  logs the reveal. There are also live metrics (funnel, outcomes, timing, cost per rescue,
  safety counters) and the brand rules in force.
- **Exactly-once writes** to a TMS that sometimes loses responses to writes that succeeded:
  outbox first, a content-derived idempotency key, a per-AWB lock, and a read-back to reconcile
  before any resend (ADR-002, ADR-010, ADR-014).

## Docs
- [`docs/discovery.md`](docs/discovery.md): users, today's process, success metrics, scope, risks, assumptions
- [`docs/pack_analysis.md`](docs/pack_analysis.md): schemas, distributions, transcript requirements, edge cases
- [`docs/tms_observed.md`](docs/tms_observed.md): how the TMS sandbox really behaves (probed, not guessed)
- [`docs/decisions.md`](docs/decisions.md): ADR log (ADR-020 covers the chat, console, reminders and intake)
- [`docs/deploy.md`](docs/deploy.md): deploying with the Render blueprint, or anywhere that runs a container
- [`docs/eval_report.md`](docs/eval_report.md): latest `make eval` results (golden, hold-out and pack suites, clean and faulty TMS)

## Running locally

```bash
python -m venv .venv && .venv/Scripts/python -m pip install -e ".[dev]"   # or .venv/bin/python
cp .env.example .env
make web          # build the React UI into web/dist (needs Node 20+)
make demo         # UI + API on :8000 against an in-memory fake TMS: no key needed
```

Open http://localhost:8000/console and press **+ Test NDR**. That opens the customer's chat in a
new tab; reply there and watch the console update live.

To use the real TMS sandbox instead, put `TMS_API_KEY` in `.env` and run `make dev`. The poller
then picks up NDRs created in the last 24 hours, and **+ Test NDR** creates them in the sandbox.

```bash
make check        # ruff + mypy + pytest (includes the 500-run chaos test)
make eval         # eval suites -> docs/eval_report.md (about 40 s)
make web-dev      # Vite on :5173 with hot reload, proxying /api to :8000
docker build -t ndr-rescue . && docker run -p 8000:8000 -e TMS_FAKE=true ndr-rescue
RUN_LIVE_TMS=1 .venv/Scripts/python -m pytest -m live   # optional: against the real sandbox
```

## Configuration
Everything is an environment variable, documented in [`.env.example`](.env.example). The ones
that matter most:

| Variable | What it does |
|---|---|
| `TMS_API_KEY` | Key for the poller, webhook and test button (eval hooks bring their own) |
| `PII_ENCRYPTION_KEY` | Fernet key for raw PII columns; required when `APP_ENV=prod` |
| `CONSOLE_TOKEN` | If set, the console and its API need it (the console asks once and keeps it in the browser) |
| `TMS_WEBHOOK_TOKEN` | Turns on `POST /api/tms/webhook/<token>` |
| `CONTACT_WINDOW_IST`, `REMINDER_DELAY_SECONDS` | When reminders may go out, and after how long |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL_NLU` | Optional LLM fallback (Groq by default; ADR-019) |
| `EVAL_HOOKS_ENABLED` | Exposes the grader endpoints `POST /api/eval/conversations[/{id}/messages]` |
| `TMS_FAKE` | Demo only: in-memory TMS; refused when `APP_ENV=prod` |

Per-brand rules (display name, prepaid allowed, re-attempt window, slots) live in
[`config/brands.yaml`](config/brands.yaml).

## API
- `GET /healthz`
- Customer: `GET /api/chat/{id}`, `POST /api/chat/{id}/messages`, `GET /api/chat/{id}/events` (SSE)
- Console: `GET /api/console/conversations`, `GET /api/console/conversations/{id}`,
  `POST .../takeover | handback | messages | reveal`, `GET /api/console/metrics`,
  `GET /api/console/brands`, `GET /api/console/events` (SSE), `POST /api/console/sandbox/ndr`
- TMS webhook: `POST /api/tms/webhook/{token}`
- Grader hooks (when enabled): `POST /api/eval/conversations`, `POST /api/eval/conversations/{id}/messages`

## Scripts
- `python scripts/probe_tms.py`: re-run the TMS probe (about 8 minutes; stays under the rate limit)
- `python scripts/dump_tms_ndrs.py`: dump a fresh tenant's 2,000 seeded NDRs to `data/`
- `make eval ARGS="--llm --suites golden,hold-out --out docs/eval_report_llm.md"`: eval with the LLM fallback on
- `python -m scripts.llm_smoke`: one live check of the configured LLM (`--list-models` lists the model ids your key can use)

## Input pack
Put `dellivery_pack_v1.1.zip` in `pack/` and unzip it there. The pack is not committed.
