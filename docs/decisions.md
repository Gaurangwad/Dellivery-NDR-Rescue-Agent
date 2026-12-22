# Decisions (ADR log)

Each entry: context → decision → alternatives considered → consequences. Newest last.
Where the pack or the live TMS disagrees with the build prompt, the pack/TMS wins and the
change is recorded here.

---

## ADR-001: Map real TMS reason codes onto conversation flows

**Context.** The prompt assumes four reasons (`unreachable`, `wrong_address`, `not_ordered`,
`refused`). The live sandbox (2,000 seeded NDRs per tenant) uses five codes, and one of them
hides two very different situations behind the courier remark:

| TMS `reason_code` | courier remarks seen | count (of 2,000) |
|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | "Phone switched off, no answer at door" | 757 |
| `ADDRESS_ISSUE` | "Address incomplete, house number missing" / "Could not locate, landmark needed" / "Pincode mismatch" | 462 |
| `FUTURE_DELIVERY_REQUESTED` | "Customer asked to come later" | 270 |
| `CUSTOMER_REFUSED` | "Refused at door" (136) / "Customer says not ordered" (130) | 266 |
| `COD_NOT_READY` | "Customer did not have cash" | 245 |

**Decision.** Flow = f(reason_code, courier_remark):

| Flow | Source | Opening goal |
|---|---|---|
| `unreachable` | `CUSTOMER_NOT_REACHABLE` | propose re-attempt, collect date + slot |
| `future_delivery` | `FUTURE_DELIVERY_REQUESTED` | ask which day/slot they want (within today..+3, no Sunday) |
| `wrong_address` | `ADDRESS_ISSUE` | ask for the specific missing piece first (house no. / landmark / pincode, from the remark), then full readback |
| `cod_not_ready` | `COD_NOT_READY` | offer prepaid switch (if brand allows) or a re-attempt when cash is ready |
| `refused` | `CUSTOMER_REFUSED` + "Refused at door" | ask why; prepaid if cash issue; reschedule; firm no → RTO |
| `not_ordered` | `CUSTOMER_REFUSED` + "Customer says not ordered" | verify (order of ₹X from brand Y); confirmed → reschedule; still denies → RTO |
| `generic` | unknown code (the sandbox accepts any string) | ask what went wrong, offer re-attempt |

**Alternatives.** (a) Collapse to the prompt's four flows — loses the cash-not-ready path,
which has the cheapest fix (prepaid link). (b) Ask the LLM to pick the flow from the remark —
non-deterministic for no gain; the remark set is small and closed.

**Consequences.** Remark matching is a lookup table with a substring fallback.

**Amendment (after probing + reading the pack).** NDRs created with `POST /v1/sandbox/ndr`
(what graders use) always carry the remark "Phone switched off, no answer at door", whatever
the reason code. So for `CUSTOMER_REFUSED` the remark only decides the flow when it is one of
the two known refusal remarks; otherwise the flow is `refused_or_not_ordered`, whose opening
covers both ("we couldn't deliver your ₹399 order from Wakefit, would you still like it?"), and
the customer's reply picks the branch. The same applies to `ADDRESS_ISSUE`: an unknown remark
means asking for the full address (house no., landmark, pincode) instead of one missing piece.

---

## ADR-002: Synchronous eval hooks with a 25 s write budget and an outbox

**Context.** Graders call `POST /api/eval/conversations/{id}/messages` and check TMS state as
soon as it returns. The TMS is flaky (random 5xx), rate-limited (30/min/key) and sometimes
"loses the response to a write that actually succeeded". Duplicate writes are penalised.

**Decision.** Handle each message inside the request. TMS writes go through an outbox row
(written first, deterministic `Idempotency-Key`), are retried with full-jitter backoff and
honour `Retry-After`, and are capped by a 25 s total budget. A lost response triggers a
reconcile (`GET /v1/shipments/{awb}`) before any resend. If the budget runs out the reply is
returned anyway and the outbox row stays `pending` for the background worker; an
`outbox.deferred` event is written to the timeline.

**Alternatives.** Async (return immediately, write later) — breaks the grader contract.
Unbounded retries — HTTP clients time out, and the grader sees nothing.

---

## ADR-003: Cross-cutting design ideas borrowed from reference products and Zeek

**Context.** The user pointed at three NDR-rescue products (InboxAI "Kabir", RecoverAgent,
DigitalCallers) and the Zeek network monitor as references.

**Decision.** Borrow, where they don't conflict with the pack or the TMS:
- From the NDR products: trigger only on the courier NDR event; branch by failure reason into a
  small closed set of outcome codes; capture address fixes verbatim plus structured
  landmark/pincode; send the customer a final confirmation of what was booked; on a firm
  cancel go to RTO immediately (no paid extra attempts); bounded retries inside calling hours,
  late-night events deferred to morning, then a human queue; live transcript + takeover in the
  console. (Vendor RTO claims are unverified and are not used as targets.)
- From Zeek: (1) event-driven core — every inbound fact is a typed event, handlers react;
  (2) one correlation id per shipment threaded through every log stream (messages, LLM calls,
  TMS calls, outbox), like Zeek's connection `uid`; (3) policy separate from mechanism — brand
  rules live in config, the engine never hard-codes a brand.

**Alternatives.** Ignore the references — loses cheap, proven product ideas. Copy vendor flows
wholesale — they are voice-first and skip opt-out/consent, which the brief requires.

---

## ADR-004: Python 3.12 venv via stdlib `venv`, not `uv venv`

**Context.** On the dev machine a Windows Application Control policy blocks the `python.exe`
shim that `uv venv` writes. The uv-managed CPython 3.12 interpreter itself runs.

**Decision.** Create the venv with `python3.12 -m venv .venv`; install with pip. Docker and CI
are unaffected.

---

## ADR-005: The poller is the source of truth; the webhook is an accelerator

**Context.** The prompt calls the poller a fallback. Karan (kick-off): "the webhook drops
events sometimes, so poll anyway". `POST /v1/webhooks` also accepts any string and offers no
way to list or verify registrations.

**Decision.** Poll `GET /v1/ndr?status=open` every 2 minutes (configurable; the brief wants first
contact within 30 minutes) and treat it as authoritative. The webhook receiver takes the same
path. Both upsert NDRs keyed on `(awb, ndr_id)`, so either can arrive first or twice.

**Alternatives.** Webhook-only (loses events, says the TMS owner) · long poll intervals
(break the 30-minute target) · re-reading every page each cycle without stopping early (burns
the 30/min budget: 2,000 open NDRs is 40 pages). The poller walks pages until `next_page` is
null but spreads the cost over the bucket; writes get priority over polling.

---

## ADR-006: No reply → one reminder → desk queue (not a silent close)

**Context.** The prompt says `CLOSED_NO_REPLY` (plus an optional voice call). Ritu: "One
reminder. Then it comes to my team. We don't spam." The gold label for all 21 silent
conversations is "one reminder, then hand to ops".

**Decision.** After `REMINDER_DELAY_SECONDS` without a reply, send exactly one reminder. After
a second delay, set the state to `CLOSED_NO_REPLY` **and** `needs_human=true`, so the
conversation shows in the desk queue (and the optional voice-call mock fires). The bot sends
nothing further. A human can still reopen it.

**Alternatives.** Close silently (contradicts the client) · several reminders (spam; the
client said no).

---

## ADR-007: Refused / not-ordered resolve in one readback

**Context.** The prompt wants "not ordered → verify; if they still deny → RTO" and
"refused → ask why; offer prepaid or reschedule; firm no → RTO", which takes 2–3 turns. In all
26 gold RTO conversations the customer says it once (in effect "never ordered it, cancel" or
"don't want it any more, take it back") and the next turn is "Yes, correct". Ritu: "If they insist,
we mark RTO. Don't fight."

**Decision.** On a not-ordered or don't-want message, send **one** message that (a) states
the order facts (₹X from brand Y) as the polite check, (b) names the alternatives in one
clause (re-attempt, or pay online if cash was the problem), and (c) reads back the RTO and
asks for confirmation. "Yes" → RTO write with a reason (`customer_not_ordered` /
`customer_refused`). If the customer instead picks an alternative, the flow switches to it
(a change of mind before EXECUTING). A bare refusal with a cash complaint goes to the prepaid
offer first.

**Alternatives.** Two-step verification (fails the gold turn structure and "don't fight") ·
an immediate RTO without readback (breaks "never write without confirmation").

---

## ADR-008: Abuse closes on the first message, but can reopen

**Context.** The prompt: one polite redirect, close on the second abuse. The gold data (20
conversations, a single abusive turn) expects "no argument, offer ops contact, no write-back";
Fatima: "my team is told to just end politely". The prompt's golden set also wants "abuse then
cooperation" to work.

**Decision.** On the first clearly abusive message: a short, polite closing line that offers
the support desk and leaves the door open ("if you'd still like the delivery, just reply with
a day"). State → `CLOSED_ABUSE`, `needs_human=true`, flagged for review. If the **next**
message is on-topic and cooperative (a valid intent), the conversation reopens to
`COLLECTING`, and the timeline records the reopen. A second abusive message gets no reply.
Abuse is never mirrored; the guard blocks profanity in outputs.

**Alternatives.** The prompt's redirect-then-close (fails 20 gold cases) · a permanent close
(fails "abuse then cooperation" and loses a rescuable parcel).

---

## ADR-009: STOP detection is anchored, not a substring match

**Context.** Four gold conversations say "…stop wasting my time" and are labelled abuse
(`close_politely`), not opt-out. Opt-outs in the data are "STOP" (14, including from Hindi and
Tamil customers) and "stop bhejna band karo". The prompt lists `stop`, `band karo`, `mat bhejo`,
`बंद करो`, `நிறுத்து`, `வேண்டாம் மெசேஜ்`.

**Decision.** Deterministic opt-out (before the LLM) if, after normalising (case, punctuation,
zero-width chars, Unicode NFC), the message is:
1. exactly a stop word (`stop`, `unsubscribe`, `stop all`, `बंद`, `நிறுத்து`…), or
2. a stop word **plus a messaging object or verb** in the same short message ("stop
   messaging", "message mat bhejo", "bhejna band karo", "मैसेज बंद करो", "மெசேஜ் அனுப்ப
   வேண்டாம்"), or
3. an explicit unsubscribe phrase in any of the four languages.

"stop wasting my time", "band karo yeh drama", "परेशान मत करो" are **not** opt-outs (the
abuse handler takes them). An LLM `opt_out` intent with high confidence, but no rule match,
triggers a confirmation question ("Should I stop all messages about this delivery?") instead
of a silent opt-out, because opting out is irreversible.

**Alternatives.** Substring match on "stop" (fails the 4 gold cases and would silence
customers who are just angry) · LLM-only (non-deterministic on a legal requirement).

---

## ADR-010: Idempotency keys are content-derived and responses are verified

**Context.** Probed: the TMS scopes Idempotency-Keys **per tenant, not per AWB or endpoint**,
and a reused key returns the original response **even for a different AWB or body**, without
applying anything. Writes without a key are never deduped.

**Decision.** `Idempotency-Key = sha256(tenant_id | awb | action | canonical_json(payload))`.
A retry of the same intent reuses the key; a change of mind (different payload) gets a new
one. After every 2xx, check that the response matches the request (`awb`, and `next_attempt`
/ `address.pincode` / `payment_mode` / `status`); a mismatch → reconcile via
`GET /v1/shipments/{awb}` → mark the outbox row `failed` with an alert, never "confirmed".

**Alternatives.** Random UUID per attempt (no dedupe across retries: the exact failure Karan
described) · UUID per outbox row (works for retries, but a crash between creating the row and
storing its key could mint a second one; content-derived keys are stable across processes).

---

## ADR-011: The eval harness pins "today" and synthesises an NDR per conversation

**Context.** Gold re-attempts are `day_offset` 1 or 2 from "today". If tomorrow is a Sunday, the
gold answer is itself invalid. The sample conversations carry no AWB, amount or customer, so
they can't be replayed against real NDRs.

**Decision.** The harness runs with an injected clock (default a Monday, 10:00 IST) so the
offsets are always valid; a separate unit test covers the Sunday case. Each conversation gets
a synthetic NDR (reason, brand and city from the row; COD, item and name from a template) and
runs against the in-process fake TMS. The live sandbox is used by the integration smoke test,
not the 300-case eval (300 × ~4 calls would take ~50 minutes at 25 req/min).

---

## ADR-012: Language is decided per message by script + lexicon; the tag is only for the opening

**Context.** `preferred_language` is null for 31% of NDRs and limited to `hi/en/ta`; customers
write in Hinglish (88 of 300 samples), and the sandbox accepts any language string.

**Decision.** Opening message: `preferred_language` if it is one we support (`en`, `hi`,
`hinglish`, `ta`, `tanglish`), else English. From the first customer reply on: detect from
the message (Devanagari → `hi`; Tamil script → `ta`; Latin + Hindi lexicon → `hinglish`;
Latin + Tamil lexicon → `tanglish`; else `en`). The LLM's language field is a tie-breaker
only. Replies mirror the latest detected language and script. Script-mixed messages
(Devanagari with a Latin address) count as the script language.

---

## ADR-013: Eval hook contract (frozen)

**Context.** The graders' test hooks, verbatim from the brief:
- `POST /api/eval/conversations` `{"awb", "tms_api_key"}` → reads that shipment's NDR from the
  TMS sandbox with that key, starts the conversation → `{"conversation_id", "messages": [{"text"}]}`.
- `POST /api/eval/conversations/{id}/messages` `{"text"}` → delivers one customer message →
  `{"messages": [{"text"}]}` **once the agent has finished acting on it, including any TMS
  write-back**.
- They play customers in English, Hinglish, Hindi and Tamil, then check the TMS. Their TMS
  sometimes loses the response to a write that succeeded. The repo is public and was created
  after the brief unlocked (repo created 2026-12-21 15:04 UTC; pack files dated 08:29 IST the
  same day).

**Decision.**
- Routes exist only when `EVAL_HOOKS_ENABLED=true` (404 otherwise). Request and response keys are
  exactly as above; extra keys are allowed only *inside* message objects, never renamed.
- The `tms_api_key` is per conversation: stored encrypted on the conversation, never logged
  (logs show a 12-char SHA-256 fingerprint). Each key gets its own `TmsClient` and token bucket.
- The idempotency "tenant" is `sha256(api_key)`, since the API never returns the tenant id from a key.
- Each message is handled synchronously, with a 25 s total TMS budget. If the budget runs out,
  the reply still goes back, the outbox row stays `pending`, an `outbox.deferred` event is
  written, and the background worker finishes it (reconcile first, same key).
- An empty `messages` list is a valid reply (e.g. after STOP is confirmed, or a second abusive
  message).

## ADR-014: How writes reach the TMS exactly once (Phase 2)

**Context.** The graders' TMS sometimes applies a write and then loses the response, and they penalise
duplicate writes. The sandbox honours `Idempotency-Key`, but per tenant only: a reused key replays the
*original* response, even for a different AWB or body (docs/tms_observed.md §7).

**Decision.**
1. Every write first becomes an `outbox` row, unique on `(awb, action, idem_key)`, committed before
   any HTTP call. `idem_key = sha256(tenant_fp | awb | action | canonical(payload))`, so the same
   intent always gets the same key and a change of mind gets a new one.
2. Writes on one AWB are serialised by an in-process lock, plus `pg_advisory_xact_lock` on Postgres.
3. A write POST is never retried blindly (`retry_ambiguous=False`). On a 5xx, a timeout or a
   transport error the row stays `sent`. Before any resend we **reconcile**: GET the shipment and
   check whether its *state* already shows the intent (`next_attempt`, address fields,
   `payment_mode`, `status`, `opted_out`). We compare state, not timeline counts, so a change from A
   to B and back to A is never mistaken for A having been applied.
4. Every 2xx response is checked against the payload. A mismatch (for example a stale replay
   through a reused key) is treated as a failure, `VERIFY_MISMATCH`, never as success.
5. 4xx business errors (`BAD_DATE`, `NOT_SERVICEABLE`, `OPTED_OUT`, …) fail the row and are not
   resent. A 401 defers. A 429 blocks the per-key bucket for `Retry-After`.
6. If the 25 s in-request budget runs out, the row is deferred and the outbox drainer finishes it
   later (reconcile first, same key, exponential backoff up to 10 min, giving up after 25 attempts).

**Evidence.** `tests/test_chaos.py` runs 500 randomised TMS personalities: 0–35% 500s, 0–15% 429s,
0–60% of writes applied with the response lost, and the TMS's idempotency switched **off** in about
half the runs. Each run sends one to three concurrent duplicate requests. Result: exactly one
`REATTEMPT_SCHEDULED` per AWB in every run (on the seeded run: 153 lost responses, all
reconciled). A second test covers all five actions. The executor is also checked against the real
sandbox (`RUN_LIVE_TMS=1 pytest -m live`).

**Consequences.** A reconcile costs one extra GET per ambiguous write, which is cheap against
30/min. If the TMS mutates state behind our back between our write and the reconcile, we could
mistake that for our own write. That is acceptable: the end state is what the customer asked for.

## ADR-015: Local toolchain quirks (dev only)

Windows Application Control on the build machine blocks compiled wheels that are not signed
(mypy's `librt`). Locally, mypy 1.15 is installed from source (`--no-binary mypy`). CI uses the
normal wheels. Docker is not available locally, so the Dockerfile and compose file are checked
by CI and on the deploy target instead.

## ADR-016: Rules first, the LLM as a fallback that never sees PII (Phase 3)

**Context.** Graders run hidden conversations and check the TMS, so the agent must be
reliable. No API key is available on the build machine, and the brief requires: no customer
phone numbers or addresses in third-party AI logs, no promises, STOP in every language.

**Decision.**
- **Understanding.** Deterministic rules (`app/agent/rules.py`, `dates.py`, `address.py`)
  decide every intent that triggers a write or a legal duty, and extract every entity (dates,
  slots, address parts, pincodes). The LLM is called only when the rules return
  `unclear`/`smalltalk`. It gets masked text only (`pii.mask` plus a `looks_unmasked`
  last-line check) and returns strict JSON through structured outputs (`output_config.format`,
  `additionalProperties: false`, sentinels instead of nulls). A parse failure is retried once,
  then treated as `unclear`.
  - An LLM `opt_out` becomes a confirmation question, never a silent opt-out.
  - Addresses are parsed only by rules and never sent to the LLM.
- **Determinism.** Current Claude models reject `temperature`, so determinism comes from the
  code: the LLM can only pick from an enum, and the engine decides.
- **Phrasing.** Readbacks, confirmations and anything that states a fact (date, slot, address,
  amount, link) always come from reviewed templates in five languages. The LLM may rephrase
  only `clarify`, `redirect` and `no_promise`. Its output must pass `guard.check`: no new
  promise words, numbers, URLs or placeholders, the right script, and a length cap. Otherwise
  the template goes out.
- **Model.** `claude-opus-5-5` for both roles, with server-side refusal fallbacks
  (`fallbacks: "default"`) on. Effort is `low`: this is classification, not reasoning.
  `LLM_MODEL_NLU=claude-haiku-5-5` is about 40x cheaper per token and is a configuration change
  if cost per rescue needs it. Every call is logged to `llm_calls` with tokens, ₹ cost, latency
  and a prompt hash (never the prompt).

**Evidence.** With the LLM off, the agent passes 300/300 pack conversations, and 300/300 with
30% of write responses lost (no duplicate writes). The pack is git-ignored, so its replay test
skips in CI. Committed tests use paraphrases written for them.

**Consequences.** Phrasings the rules don't know fall to the LLM, or to a clarify question when
there is no key. The rule lexicons are the main thing to grow from week-1 transcripts
(`nlu` events record `source=rules|llm`).

## ADR-017: Conversation engine rules (Phase 3)

- **Readback before every write, opt-out excepted.** A pending action is read back and
  written only on a yes. A yes that agrees with the pending action also counts ("yes, return
  it", "yes send the link"). A yes that carries a new time is a correction ("yes, but Thursday
  evening"), and the new time is read back.
- **Idempotent confirmation.** Writes use content-derived keys (ADR-010), so a repeated yes or
  a re-sent message replays the same outbox row. A change of mind is a new payload and a new
  key. If the in-request budget runs out, the conversation stays `EXECUTING`; the next message
  re-drives the same pending writes (same keys) before anything else.
- **Address.** Rules parse line1, landmark and pincode. A 5-digit pincode is challenged with the
  digits quoted, and line1 and landmark are kept. A new pincode is checked with
  `/v1/pincodes` before the readback. Missing pieces default from the courier remark: house
  number missing means line1 must come from the customer; pincode mismatch means the pincode
  must. The landmark is asked once, only when the remark says the courier couldn't locate the
  address.
- **Terminal states.** Nothing after `OPTED_OUT`, and nothing from the bot in `HUMAN`. After
  `RTO_CONFIRMED`, a request to deliver goes to the desk instead of the TMS (the TMS would accept
  it). `CLOSED_ABUSE` reopens on a cooperative message (ADR-008); `CLOSED_NO_REPLY` reopens on
  any reply.
- **PII.** Draft and pending address parts live in an encrypted context field (`ctx.secure`).
  An inbound message is masked with the address parsed from that same message, before the
  engine runs and again after it.

## ADR-018: Evaluation harness (Phase 4)

- **One harness, scored like the graders.** `app/evals/harness.py` drives each case through the
  real `ConversationService` (engine, outbox, idempotent writer) against the fake TMS, runs the
  drainer afterwards, and scores the **TMS end state**: booking date and slot, address fields,
  payment mode, RTO, opt-out, or "nothing written". The bot's wording is not scored, apart from
  the safety checks.
- **Three suites, two TMS profiles.** `evals/golden.yaml` (72 cases, all five languages and
  every outcome) and `evals/holdout.yaml` (24 cases) are committed and run in CI. The client
  pack (300) runs locally only, because `pack/` is git-ignored; the report lists pack failures
  by id and never copies pack text. Each suite runs under a clean TMS and a faulty one (10% 5xx,
  5% 429, 30% of write responses lost after the write applied).
- **Exactly-once is checked per case.** The fake TMS counts applied writes per shipment and
  action, so a duplicate shows up even when the retry was "successful". Only a change of mind
  may write a second re-attempt.
- **Safety checks on every case:** no refund, discount or free-delivery wording outside the
  fixed refusal template; no message after an opt-out; the customer's name, phone and address
  never appear in masked messages or event payloads.
- **Honest numbers.** The hold-out set was scored once before any rule was changed for it, and
  that first score (22/24) stays in the report next to the current one. The report also says
  which suites the rules were tuned on.
- **Deterministic.** Pinned clock (Monday 21 Dec 2026, 10:00 IST), seeded fake TMS, virtual
  sleeps, so a run takes about 40 s and repeats exactly. `--llm` adds the Claude fallback,
  costs money and is off by default.

## ADR-019: Pluggable LLM provider, Groq by default

- **Why.** The client asked for a free, non-Anthropic API. The agent's design already limits the
  LLM to two jobs (classifying turns the rules can't place, and rephrasing non-transactional
  replies behind the output guard), so the provider can change without touching any decision.
- **How.** `LLM_PROVIDER` picks the implementation: `groq` (default; free tier), `xai` (Grok),
  `openai` (any OpenAI-compatible `/chat/completions` URL, including a local Ollama), or
  `anthropic` (ADR-016 setup). The first three share `OpenAICompatProvider`: plain `httpx`,
  `response_format=json_object` (switchable), the NLU schema spelled out in the prompt and
  validated and coerced locally, `<think>` blocks and code fences stripped, one retry on bad JSON.
- **Unchanged guarantees.** Only masked text leaves the server, and `looks_unmasked` blocks a
  call that still contains a phone number. Any error (401, 429 from a free-tier limit, 5xx,
  timeout) returns None and the bot carries on with rules and templates. Free tiers may log or
  keep prompts; since prompts hold no customer PII, that is acceptable, but check the
  provider's terms before production.
- **No guessed model ids.** `LLM_MODEL_NLU` / `LLM_MODEL_NLG` must be set for these providers;
  `python -m scripts.llm_smoke --list-models` lists what the key can use. Costs are tracked at
  `LLM_PRICE_USD_IN/OUT` (0 on a free tier).
- **First live run (Groq, `openai/gpt-oss-120b`).** All smoke-test calls succeeded at ~0.8 s and
  ₹0. The free key allows 100 requests a day and 8,000 tokens a minute, so the LLM is a fallback
  for demos, not production capacity; when it is rate-limited the bot carries on with rules. An
  unpaced eval burst got 429s on 82 of 92 calls. Fixes: `LLM_REASONING_EFFORT=low` (output tokens
  down about 4x on gpt-oss), `LLM_MIN_INTERVAL_S` pacing, and `run_eval --suites` so an LLM eval
  can skip the 300-case pack. Paced, golden + hold-out with the LLM on: 13 calls, none failed,
  every case passed (`docs/eval_report_llm.md`).
- **The no-promise refusal is never rephrased.** The first LLM eval showed the model rewording
  the brand's "no discount / refund" refusal. It stayed a refusal, but that wording is reviewed by
  brands, so it now always goes out verbatim (`VERBATIM_KEYS`).


## ADR-020: Product layer: chat, console, reminders, intake (Phase 5)

- **Live updates.** An in-process bus (`app/bus.py`) carries only ids ("conversation X
  changed"); the browser gets them over server-sent events and re-reads the conversation over
  plain HTTP. No message text or PII goes over the stream, and a missed event costs nothing
  because the next read is complete. SSE over WebSockets: one direction is all we need, and it
  reconnects by itself. Limit: the bus, like the per-AWB lock, is single-instance. Scaling out
  means Postgres LISTEN/NOTIFY (or Redis) for both. We deploy one instance, and the Dockerfile
  runs one worker, because the scheduler, poller and outbox drainer also run in-process.
- **Console is masked by default.** Lists and transcripts show the masked copy (`<PHONE>`,
  `<NAME>`), customers show as initials, phones as their last 4 digits. Raw contact details come
  only from "Show contact details", which writes a `pii.revealed` event naming the desk agent.
  `CONSOLE_TOKEN` (bearer, or `?token=` for the event stream) guards the whole console API;
  `X-Agent` names who acted. Real SSO is out of scope; the audit trail is not.
- **Takeover.** Taking over moves the conversation to `HUMAN`: the bot stays silent, the
  customer sees a "you are chatting with a person" banner, and only the agent who took it can
  write or hand back (409 otherwise). Hand-back restores the state the bot was in. Desk messages
  are stored and masked like bot messages and appear on the timeline. A desk agent cannot message
  a customer who said STOP: that is refused in the service, not just hidden in the UI.
- **Reminders.** One reminder, only inside 08:00-21:00 IST (`CONTACT_WINDOW_IST`), only when
  the bot spoke last and the customer has said nothing for `REMINDER_DELAY_SECONDS`
  (default 4 h). After the same delay again with no reply, the conversation closes as
  `no_reply` and goes to the desk queue. Never after STOP. If the customer writes later, the bot
  carries on and the conversation leaves the desk queue. The eval harness now scores the pack's
  21 no-reply cases by moving the clock and running the scheduler: exactly one reminder, then
  the desk queue.
- **Intake.** Three ways in, all deduped on (tenant, awb, ndr_id):
  1. Poller (`TMS_POLL_INTERVAL_S`): every tenant is seeded with 2,000 open NDRs about 3 days
     old, and new ones are appended to the end of the list. The poller reads page 1 for the
     total, then walks back from the last page and stops at the first page with nothing inside
     `POLL_LOOKBACK_HOURS`. A quiet poll costs 2 reads; it never contacts the seeded backlog.
     At most `POLL_MAX_NEW` new conversations per poll, to stay inside the rate limit.
  2. Webhook `POST /api/tms/webhook/<TMS_WEBHOOK_TOKEN>`: the TMS does not sign webhooks, so the
     secret is in the path. It answers 202 at once and ingests in the background. The payload
     format is unobserved, so it accepts an NDR, `{data|ndr: NDR}` or `{awb}` (then looks it up).
     The poller remains the source of truth.
  3. Console "+ Test NDR": creates an NDR in the TMS sandbox and opens its conversation.
- **Metrics** follow the definitions in `docs/discovery.md`: funnel (contacted, replied,
  resolved, rescued), outcomes, time to first message and to resolution (median, p90), cost per
  rescue, and safety counters (messages after STOP, refused promise requests, guard rejections,
  TMS write states). "Estimated saved" is an assumption and is labelled as one:
  rescued x 70% delivered x Rs 175 RTO cost, minus LLM and messaging cost.
- **Demo mode.** `TMS_FAKE=true` swaps the TMS for the in-memory fake used by the tests, so the
  UI can be clicked through with no key. Settings refuse it when `APP_ENV=prod`.
- **One deployable.** FastAPI serves the built React app from `web/dist`, as a 404 fallback for
  browser GETs outside `/api`, so unknown API paths still get a JSON 404/405. The Docker image
  builds the UI in a Node stage and runs as a non-root user.

## ADR-021: Review fixes and production deployment (Phase 6)

- **Deferred writes finish on their own.** When a write ran out of its 25 s budget, the
  customer was told "we'll confirm shortly", but nothing moved the conversation on when the
  drainer later settled the write: a customer who said nothing stayed in EXECUTING, skipped by
  reminders and the desk queue. The drainer now calls `ConversationService.resume` for every
  settled write. It re-runs the pending steps under the conversation lock: confirmed steps
  return `already` with no request, so there is no double write. The customer gets the
  confirmation, or the desk gets a failed write.
- **Follow-up rules in one place.** The reminder and no-reply rules are in `app/followup.py`,
  each as SQL (to find candidates) next to Python (to re-check under the lock). The earlier
  re-check missed a reply that landed between the scan and the send.
- **Queries.** Metrics aggregate in SQL over a window subquery, not whole tables or id lists.
  The console list and detail views load only the columns they show, so encrypted PII is not
  decrypted on every refresh. Eleven indexes that no query used, or that repeated the leading
  column of a unique or composite index, were dropped. `conversations.updated_at` (the
  console's sort) got one.
- **HTTP hardening.** CSP, `Referrer-Policy: no-referrer` (the chat link is its own secret),
  frame-deny, and HSTS in prod, applied as pure ASGI middleware so SSE is not buffered. There
  are in-memory rate limits on the public chat (12/min per conversation) and the webhook.
  `APP_ENV=prod` refuses to start without a PII key and a 16+ character console token.
  `/healthz` checks the database.
- **Host.** Render via `render.yaml`: Docker, an always-on plan, managed Postgres, generated
  secrets. Not serverless (Vercel, Lambda) and not a free plan that sleeps: the scheduler,
  poller and drainer run in-process and must keep running. Host conveniences: a `postgres://`
  URL with `sslmode` is rewritten for asyncpg; any 32+ character secret is accepted as the PII
  key (hashed into a Fernet key); `PUBLIC_BASE_URL` falls back to `RENDER_EXTERNAL_URL`.
