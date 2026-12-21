# Discovery note: Dellivery NDR rescue pilot

*FDE placement, 5 days. Sources: client brief, kick-off call, 2,000 NDRs, 300 sample
conversations, a probe of the TMS sandbox ([pack_analysis.md](pack_analysis.md),
[tms_observed.md](tms_observed.md)).*

## Problem in one paragraph
18% of COD shipments fail on the first attempt. Today a 40-person desk in Gurugram calls
customers from a spreadsheet, reaches about 35% of them, and usually gets there *after* the
courier has marked the parcel for return. Each RTO costs the brand ₹150–200 in two-way
freight, and brands are leaving over RTO rates (31% on pilot brands). The fix window is
short: the next courier run.

## Users

| user | job to be done | what they need from us |
|---|---|---|
| **Customer** (COD buyer; Hindi, Hinglish, Tamil or English, often on a cheap phone) | get the parcel, or get rid of it, with the least effort | a short chat in their language and script; one question at a time; no spam; STOP works |
| **NDR desk agent** (Fatima's team of 40) | rescue as many shipments as possible; handle the hard cases | one queue of conversations needing a human, full context, jump in and hand back |
| **Ops head** (Ritu) | RTO rate down, brands kept, finance happy | rescued count, RTO trend, cost per rescue, proof nothing was promised or double-booked |
| **Brands** (2,000 D2C; 10 in the data) | fewer RTOs, no unauthorised promises in their name | their display name and tone; per-brand rules (e.g. no prepaid switch) |
| **TMS team / couriers** (Karan) | a stable TMS; no duplicate runs | ≤30 req/min per key, idempotent writes, no retry storms |
| **Legal** | no PII in third-party AI logs; STOP honoured | masking before every LLM call and log line; opt-out is permanent |

## Today's process
NDR lands in the TMS → it appears in the desk's spreadsheet hours later → an agent dials →
about 65% of customers are never reached → anything unresolved goes to RTO by default. Writes
back to the TMS are manual. No language routing, and no record of what was said.

## Target process (pilot)
NDR event (poller every 2 min, webhook as accelerator) → conversation opens within minutes in
the customer's language → the agent collects one structured outcome → reads it back → on an
explicit "yes" writes it to the TMS idempotently → confirms to the customer. No reply → one
reminder → desk queue. Abuse, deadlocks and anything the bot can't settle → desk queue, with
the full transcript and timeline.

## Outcomes the agent can produce
Re-attempt (date + slot, today..+3 IST, no Sunday) · address fix (house no., landmark,
pincode, serviceability-checked; followed by a re-attempt) · switch to prepaid (the TMS sends
the link) · RTO with reason · opt-out. Mapped from 5 TMS reason codes and 8 courier remarks
(ADR-001).

## Success metrics

| metric | definition | pilot target | source |
|---|---|---|---|
| **RTO rate** (north star) | RTO'd ÷ NDR'd shipments, pilot brands vs holdout | 31% → **<24%** in 4 weeks | brief |
| **Re-attempt success** | delivered ÷ re-attempts we scheduled | **>70%** | brief |
| **Time to resolve** | NDR event → outcome written, median / p90 | median **<2 h** | brief |
| Time to first contact | NDR event → first message out | **<30 min** (p95) | brief |
| Contact rate | conversations with ≥1 message delivered ÷ NDRs | ~100% (vs 35% today) | brief |
| Reply rate | customers who replied ÷ contacted | baseline in week 1 | ours |
| Resolution rate | outcome written ÷ replied | baseline in week 1 | ours |
| Rescued | re-attempt / address / prepaid written ÷ NDRs | — | ours |
| **Cost per rescued shipment** | (LLM tokens × price + channel cost) ÷ rescued | **<₹10** | Ritu, call |
| ₹ saved | rescued × delivered-rate × ₹175 (mid RTO cost) − run cost | — | ours |
| Safety | promises made, double-writes, messages after STOP | **0 / 0 / 0** | brief, call |
| Takeover rate, opt-out rate | human takeovers ÷ convs; opt-outs ÷ contacted | watch | ours |

## Scope (pilot)
- NDR intake from the TMS (poll + webhook), deduped by AWB + NDR id.
- WhatsApp-style web chat we host (no Meta Business API in the pilot), in English, Hindi
  (Devanagari), Hinglish and Tamil; Tanglish as a bonus.
- Agent: deterministic guards → masked NLU → deterministic validation and state machine →
  idempotent TMS write-back → guarded NLG with template fallback (works with the LLM off).
- Ops console: live list and filters, transcript + timeline, takeover and hand-back, metrics.
- One reminder; per-brand config; eval harness on the samples plus a hand-written golden set.

## Not in scope
Real WhatsApp/SMS delivery and template approval · real voice calls (a mock behind an
interface only) · payment collection or reconciliation (the TMS owns the link) · changing
courier SLAs or RTO decisions the courier already made · refunds, discounts, compensation in
any form · brand-side order verification ("did your brother order it?") beyond a polite
check · multi-shipment customers · analytics warehouse.

## Risks and mitigations

| risk | impact | mitigation |
|---|---|---|
| Double-booked re-attempt (retries, lost responses, concurrent messages) | courier penalty; trust | deterministic Idempotency-Key, outbox written first, reconcile via timeline before any resend, per-AWB lock, chaos test |
| TMS key reuse returns a *stale* result silently (observed) | write believed done but isn't | key includes awb+action+payload; verify every response against the request |
| TMS accepts contradictory writes (re-attempt after RTO, observed) | wrong parcel movement | our state machine is the only guard; terminal states refuse writes |
| Unauthorised promise (discount/refund/free delivery/guarantee) | brand bills Dellivery (happened last year) | the LLM never decides; output guard in 4 languages; templates as fallback; eval counts violations |
| PII to a third-party LLM | Legal | mask name/phone/email/address before the LLM; token map server-side only; a test asserts it over a full run |
| Messaging after STOP | Legal | anchored STOP detector in all scripts before the LLM; opt-out is terminal and checked on every send path |
| Misreading "stop wasting my time" as opt-out, or "yes I want it" as a confirmation | wrong action | anchored rules; confirmation only counts when a readback is pending |
| Wrong language or script | low reply rate | detect per message (script + lexicon), mirror it |
| Rate limit (30/min/key) at 2,000 NDRs/day | backlog | token bucket at 25/min per key; batch reads; writes prioritised over polls |
| LLM cost above ₹10/rescue | finance pushback | small model for NLU, deterministic parsing first, templates for most replies; cost per call on the timeline |
| Webhook drops events | missed NDRs | poller is the source of truth |

## Assumptions (taken from the call; to confirm with Ritu)
1. "Rescued" = a re-attempt, address fix or prepaid switch written to the TMS; final delivery
   is measured later from the TMS.
2. A no-reply after one reminder goes to the desk queue; we never close it silently (T13).
3. "Not ordered" gets one polite check (amount + brand), then RTO on insistence; no
   argument (T8).
4. The desk wants a one-line, polite close on abuse, plus a review flag (T7); a customer who
   later writes on-topic may continue.
5. The payment link comes from the TMS; we only call `payment-mode` and tell the customer a
   link is on its way.
6. An address fix is followed by a re-attempt booking, since the TMS does not schedule one
   (observed).
7. Brand display names and rules come from per-brand config; unknown brands get safe
   defaults (all actions allowed, neutral tone).
8. Contact time windows (no messages late at night) follow the reference products' practice
   and are configurable; the pilot uses 08:00–21:00 IST for reminders.

*Reference products consulted: InboxAI "Kabir", RecoverAgent NDR recovery, DigitalCallers NDR
calls (vendor claims not used as targets). Ideas borrowed are listed in ADR-003.*
