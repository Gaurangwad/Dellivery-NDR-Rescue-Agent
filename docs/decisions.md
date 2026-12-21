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

**Consequences.** Remark matching is a lookup table with a substring fallback; unknown
remarks under `CUSTOMER_REFUSED` default to `refused` (asking "why" covers both).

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
