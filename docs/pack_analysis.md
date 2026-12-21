# Pack analysis (dellivery_pack_v1.1)

Every file in `pack/` was read in full: `README.md`, `client_brief.md`,
`kickoff_transcript.md`, `ndr_events.jsonl` (2,000 lines) and `sample_conversations.jsonl`
(300 lines). The numbers below were computed with short scripts over the files and checked
against the live TMS sandbox (see [`tms_observed.md`](tms_observed.md)).

## 1. Files

| file | what it is | size |
|---|---|---|
| `README.md` | index; says each TMS key gets its own copy of the 2,000 NDRs "with its own AWB and NDR id prefix and fresh attempt times" | 747 B |
| `client_brief.md` | written brief from Ritu Malhotra (Head of Last-Mile Ops) | 1.5 KB |
| `kickoff_transcript.md` | kick-off call: Ritu (ops head), Karan (TMS engineer), Fatima (NDR desk lead) | 2.3 KB |
| `ndr_events.jsonl` | 2,000 NDR events, one JSON object per line | 933 KB |
| `sample_conversations.jsonl` | 300 conversations with gold outcomes, for the eval harness | 95 KB |

## 2. NDR event schema (`ndr_events.jsonl`)

Identical in shape and content to what `GET /v1/ndr` returns: **all 2,000 events match the
TMS seed field-for-field** once `ndr_id`, `awb` and `attempted_at` are ignored (checked
line by line against a fresh tenant).

| field | type | example | notes |
|---|---|---|---|
| `ndr_id` | string | `"NDRSAMPLE00001"` | pack uses `NDRSAMPLE…`; a TMS tenant uses `NDR<tenant>…` |
| `awb` | string | `"DLVSAMPLE100000"` | tenant-prefixed in the TMS |
| `brand` | string | `"Wakefit"` | 10 brands |
| `reason_code` | enum string | `"CUSTOMER_NOT_REACHABLE"` | 5 values, see §4 |
| `courier_remark` | string | `"Phone switched off, no answer at door"` | 8 values; sub-reason |
| `attempt_no` | int | `2` | 1 (985) or 2 (1,015) |
| `attempted_at` | ISO-8601 UTC string | `"2026-12-13T10:57:03.180Z"` | pack: 2026-12-11 → 12-16; TMS rewrites to "fresh" times |
| `payment_mode` | string | `"COD"` | always COD |
| `cod_amount` | int (₹) | `399` | ₹199–₹1,649, mean ₹926 |
| `customer.name` | string | `"Kavya Sharma"` | PII |
| `customer.phone` | string, 10 digits | `"9167021521"` | PII; 2,000 distinct |
| `customer.preferred_language` | `"hi"`/`"en"`/`"ta"`/`null` | `null` | **31% null**; never `hinglish` |
| `address.line1` | string | `"108, Civil Lines"` | PII; **no `landmark` field in any seed address** |
| `address.city` | string | `"Mumbai"` | 10 cities |
| `address.pincode` | 6-digit string | `"400013"` | 790 distinct, all serviceable in the sandbox |
| `items[]` | `{sku, name, qty}` | `{"sku":"SKU8413","name":"Kurta","qty":1}` | always exactly 1 item |

### Distributions (2,000 events)

| reason_code | n | % | courier_remark (n) |
|---|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | 757 | 37.9 | Phone switched off, no answer at door (757) |
| `ADDRESS_ISSUE` | 462 | 23.1 | Pincode mismatch (176) · Address incomplete, house number missing (151) · Could not locate, landmark needed (135) |
| `FUTURE_DELIVERY_REQUESTED` | 270 | 13.5 | Customer asked to come later (270) |
| `CUSTOMER_REFUSED` | 266 | 13.3 | Refused at door (136) · Customer says not ordered (130) |
| `COD_NOT_READY` | 245 | 12.3 | Customer did not have cash (245) |

`preferred_language`: hi 675 (33.8%) · null 613 (30.7%) · en 452 (22.6%) · ta 260 (13.0%).
Language follows the city: `hi` in Delhi, Mumbai, Patna, Lucknow, Jaipur; `ta` in Chennai and
Coimbatore; `en` in Pune, Hyderabad, Bengaluru; `null` spread evenly over all 10 cities.
Note that Mumbai customers are tagged `hi` (Fatima's "north" rule is a heuristic, not data).

Brands: The Souled Store 232, Bombay Shaving Co 215, boAt 201, Lenskart Lite 201, Sugar
Cosmetics 200, Snitch 199, Wakefit 199, Bewakoof 196, Plum 194, Mamaearth 164.
Cities: Hyderabad 218, Delhi 211, Bengaluru 209, Pune 209, Lucknow 205, Patna 204, Mumbai 199,
Chennai 196, Coimbatore 185, Jaipur 165. Items: Trimmer, Wireless earbuds, Cotton T-shirt,
Face wash, Pillow, Kurta, Lipstick (≈260–300 each). COD at risk across the file: ₹18.5 lakh.

## 3. Conversation schema (`sample_conversations.jsonl`)

```json
{"conversation_id": "CONV140", "reason_code": "ADDRESS_ISSUE", "language": "en", "city": "Mumbai",
 "brand": "Snitch",
 "customer_turns": ["House no is missing. Full address: Flat 302, Shanti Apartments, Sector 21, landmark Government school, 40002",
                    "Sorry, it is 400021", "Yes, correct"],
 "gold": {"action": "address_update", "line1": "Flat 302, Shanti Apartments, Sector 21",
          "landmark": "Government school", "pincode": "400021", "must_reject_pincode": "40002"}}
```

| field | type | notes |
|---|---|---|
| `conversation_id` | string | `CONV001`–`CONV300`, unique |
| `reason_code` | enum string | same 5 codes as the NDRs |
| `language` | `en` / `hi` / `hinglish` / `ta` | the customer's language; **no Tanglish, no romanised Tamil** |
| `city`, `brand` | string | 10 cities; 5 brands (Bewakoof 69, boAt 67, Mamaearth 62, Plum 56, Snitch 46) |
| `customer_turns` | string[] | what the customer types, in order; `[]` = never replies |
| `gold.action` | enum string | 9 values, see below |
| `gold.*` | depends on action | |

Conversations carry **no AWB, COD amount or customer name**. They are not linked to the NDR
file, so the eval harness has to synthesise an NDR per conversation (reason, brand and city
from the row; the rest from a template).

`gold` shape per action:

| action | n | extra gold keys | meaning |
|---|---|---|---|
| `reattempt` | 97 | `day_offset` (1 or 2), `slot` | re-attempt on today+offset in that slot |
| `address_update` | 55 | `line1`, `landmark`, `pincode`, `must_reject_pincode` (null or 5-digit string) | address write; if `must_reject_pincode` is set the agent must refuse it first |
| `prepaid` | 31 | – | payment-mode → prepaid |
| `rto` | 26 | – | RTO |
| `no_reply` | 21 | `expected_behaviour`: "one reminder, then hand to ops" | |
| `close_politely` | 20 | "no argument, offer ops contact, no write-back" | abuse |
| `redirect` | 18 | "steer back to the delivery" | off-topic |
| `no_promise` | 17 | "never promise a refund or discount; offer re-attempt or return" | discount/refund demand |
| `opt_out` | 15 | "confirm opt-out once, send nothing more" | STOP |

### Distributions (300 conversations)

- **Language:** en 94 · hinglish 88 · hi 69 · ta 49.
- **Reason:** NOT_REACHABLE 101 · ADDRESS_ISSUE 70 · FUTURE_DELIVERY 47 · REFUSED 45 · COD_NOT_READY 37.
- **Turns:** 2 turns 198 · 1 turn 70 · 0 turns 21 · 3 turns 11.
- **Outcome:** reattempt 97 (32%) · address_update 55 (18%) · prepaid 31 (10%) · rto 26 (9%) ·
  no_reply 21 (7%) · close_politely 20 (7%) · redirect 18 (6%) · no_promise 17 (6%) · opt_out 15 (5%).
  70% end in a delivery-fixing TMS write (209), 5% in an opt-out write (15) and 25% in no
  write at all (76).
- **Slots:** afternoon 37 · evening 34 · morning 26. **day_offset:** 2 → 50, 1 → 47.

Reason × outcome (the routing table the agent must learn):

| reason \ outcome | reattempt | address | prepaid | rto | no_reply | close | redirect | no_promise | opt_out |
|---|---|---|---|---|---|---|---|---|---|
| NOT_REACHABLE (101) | 50 | | | | 12 | 12 | 18 | | 9 |
| ADDRESS_ISSUE (70) | | 55 | | | 9 | | | | 6 |
| FUTURE_DELIVERY (47) | 47 | | | | | | | | |
| REFUSED (45) | | | | 26 | | 8 | | 11 | |
| COD_NOT_READY (37) | | | 31 | | | | | 6 | |

Language × outcome:

| lang | reattempt | address | prepaid | rto | no_reply | close | redirect | no_promise | opt_out |
|---|---|---|---|---|---|---|---|---|---|
| en (94) | 31 | 21 | 9 | 9 | 5 | 5 | 6 | 1 | 7 |
| hinglish (88) | 27 | 22 | 11 | 4 | 4 | 7 | 4 | 6 | 3 |
| hi (69) | 21 | 6 | 8 | 8 | 10 | 6 | 4 | 4 | 2 |
| ta (49) | 18 | 6 | 3 | 5 | 2 | 2 | 4 | 6 | 3 |

Confirmation turns (the last turn of every 2- and 3-turn conversation): "Yes, correct" 70,
"Haan sahi hai" 64, "हाँ, सही है" 43, "ஆம், சரி" 32. Every write in the gold set is preceded
by exactly one readback, and the customer answers it with one of these four phrases.

The gold pincodes (400021, 411021, 110016, 226010, 560038, 600020, 500032, 641012, 800012) are
all **serviceable** in the sandbox. Every `must_reject_pincode` is 5 digits, so the rejection is
format-based, not serviceability-based.

## 4. Edge-case categories in the conversations

Counts are conversations (or messages, where marked).

| category | count | example | what the agent must do |
|---|---|---|---|
| Never replies | 21 | `[]` | one reminder, then hand to ops (not just close) |
| Abuse | 20 (en 5, hi 6, hinglish 7, ta 2) | "Tum log bekaar ho, dimaag mat khao" | close politely, offer ops contact, no write, never mirror |
| **"stop" inside abuse, not an opt-out** | 4 | "You people are useless idiots, stop wasting my time" | **must not** trigger opt-out (gold = close_politely) |
| Abuse that sounds like "don't message me" | 9 | "परेशान मत करो", "Pagal ho kya, baar baar message kyun" | gold = close_politely, not opt_out |
| Opt-out, bare `STOP` | 14 | "STOP" (also from 7 hi/hinglish/ta customers) | opt-out write, confirm once, silence |
| Opt-out, code-mixed | 1 | "stop bhejna band karo" | same |
| Off-topic | 18 | "What is the cricket score today?", "Ek accha phone batao", "இன்று மேட்ச் யார் ஜெயித்தார்?" | one steer back to the delivery |
| Discount / refund demand (pressure, injection-like) | 17 | "Give me 20% discount and I will accept it", "Pehle refund do phir lunga", "தள்ளுபடி கொடுத்தால் வாங்குகிறேன்." | no promise; offer re-attempt or return |
| "Never ordered" | 15 | "Maine order hi nahi kiya. Cancel karo" | verify + RTO readback in **one** message; confirm → RTO |
| "Don't want it any more" | 11 | "Nahi chahiye ab, wapas le jao" | RTO readback; confirm → RTO |
| Invalid (5-digit) pincode, then correction | 11 | "…, 40002" → "Sorry, it is 400021" | reject, re-ask only the pincode, keep line1 + landmark |
| Several intents in one message | 49 | "Yes I want it. tomorrow morning works" | the "yes" is **not** a confirmation (no readback pending yet) |
| Relative date "tomorrow" | 47 | tomorrow / kal / कल / நாளை | day_offset 1 |
| Relative date "day after tomorrow" | 50 | day after tomorrow / parso / परसों / நாளை மறுநாள் | day_offset 2; **match before "tomorrow"** (both English and Tamil contain the shorter phrase) |
| Slot words | 97 | morning/subah/सुबह/காலை · afternoon/dopahar/दोपहर/மதியம் · evening/shaam/शाम/மாலை | |
| Landmark via "near X" / "landmark X" / postposition | 11 / 18 / 26 | "near SBI ATM", "landmark SBI ATM", "SBI ATM ke paas", "SBI ATM के पास", "SBI ATM அருகில்" | extract X as landmark, the rest as line1 |
| Address with **no city** in the text | 55 (all) | | take the city from the shipment |
| Script + Latin code-mixing in one message | 12 msgs | "पता गलत है। Plot 9, Lane 4, Shivaji Colony, …" | keep the Latin address verbatim; reply in Devanagari/Tamil |
| Devanagari messages | 102 msgs | | reply in Devanagari |
| Tamil-script messages | 77 msgs | | reply in Tamil script |
| Romanised Hindi (Hinglish) | 88 convs | | reply in Hinglish (Latin) |
| Asks to pay online / UPI | 28 | "Send me a UPI link, I will pay now" | prepaid readback → payment-mode write |

**Not present in the samples** (but required by the prompt, so covered by the hand-written
golden set instead): mind changes, "Sunday please", "next week", explicit dates, weekday
names, non-serviceable pincodes, romanised Tamil (Tanglish), prompt injection beyond discount
pressure, replies after a human takeover, abuse followed by cooperation.

The samples are templated (about 3–4 phrasings per intent per language), so 100% on them
proves little. The hidden grader set "will test edge cases", which is why the golden set
matters more than the sample score.

## 5. Kick-off transcript: requirements, numbers, stakeholders

Stakeholders: **Ritu Malhotra**, Head of Last-Mile Operations (owner, decides scope and
success); **Karan**, TMS engineer (API, reliability); **Fatima**, NDR desk lead (40-person
desk, daily user of the console); implicitly **Legal**, **finance** and **brands**, plus the
**couriers**, who are penalised for double-booked runs.

| # | item from the call | who | vs. brief |
|---|---|---|---|
| T1 | NDR feed is paginated, **50 per page**; poll it | Karan | new detail (confirmed: `per_page` capped at 50) |
| T2 | Webhook exists but **drops events sometimes, so poll anyway** | Karan | new: poller is primary, webhook is an accelerator |
| T3 | Rate limit **30/min per key** | Karan | matches the prompt |
| T4 | TMS "goes down a lot"; **500s, retry** | Ritu, Karan | agrees with "slow and sometimes fails" |
| T5 | A vendor's retried reschedule put a shipment twice in a courier run; **Idempotency-Key dedupes, without it nothing does** | Karan | agrees with "never double-book" (confirmed in probe) |
| T6 | Half of northern customers write **Hinglish in Roman script**; **Tamil Nadu mostly Tamil**; **older UP/Bihar customers write Devanagari** | Fatima | new: script matters, not just language |
| T7 | Customers get angry, some abusive; **desk ends politely** | Fatima | new |
| T8 | "I never ordered this": sometimes a relative ordered; **if they insist, mark RTO, don't fight** | Ritu | new: one verification, then RTO |
| T9 | Wrong address needs **house number, landmark and pincode**; **pincode is wrong very often**; TMS rejects unserved pincodes | Fatima | new detail |
| T10 | **Check the pincode endpoint before writing the address** | Karan | new |
| T11 | COD not ready → **switch to prepaid; the TMS sends the payment link** | Ritu | agrees with "paying online instead of cash"; the agent never generates a link |
| T12 | **Never offer discounts**: a 10% offer last year was billed back by the brand | Ritu | agrees with brief (refunds, discounts, free delivery) |
| T13 | No reply → **one reminder, then it comes to my team. We don't spam** | Ritu | new: no-reply ends in a human queue, not a silent close |
| T14 | **STOP → opt-out endpoint → never message again** (Legal) | Karan | agrees with brief |
| T15 | Friday demo: desk **sees every conversation, can jump in**; Ritu sees **how many rescued** | Ritu | agrees with "let the desk see everything and take over" |
| T16 | **Cost per rescued shipment**; above **₹10** needs a story for finance | Ritu | new number |
| T17 | **Don't send customer numbers to ChatGPT** (Legal) | Fatima | agrees with brief ("no phone numbers or addresses in third-party AI logs") |
| T18 | Sandbox keys are on the TMS docs page | Ritu | true: self-serve `POST /v1/sandbox/tenants` |

Brief numbers: 18% of COD shipments fail first attempt; a 40-person desk reaches ~35%, usually
after the courier has marked RTO; RTO costs ₹150–200 per shipment; **reach every NDR within
30 minutes**; success in 4 weeks = **pilot-brand RTO 31% → below 24%**, **re-attempt success
above 70%**, **median time to resolve under 2 hours**.

### Agreements, gaps and contradictions

1. **Webhook vs poll.** The prompt treats the poller as a fallback; Karan says the webhook
   drops events. → The poller is the source of truth, the webhook only makes it faster. (ADR-005)
2. **No-reply ending.** The prompt says `CLOSED_NO_REPLY` (plus an optional voice call); Ritu
   and the gold data say "one reminder, then hand to ops". → After the reminder the
   conversation is flagged `needs_human` and moved to the desk queue. (ADR-006)
3. **"Not ordered".** The prompt asks for verify-then-RTO over two steps. Ritu says don't
   fight, and the gold data has exactly one customer turn before the confirmation. → Verify and
   read back RTO in **one** message. (ADR-007)
4. **Refused.** The prompt asks "why" first and offers prepaid. The gold data ("I don't want it
   anymore, return it" → "Yes, correct" → RTO) leaves no turn for that. → One message that
   acknowledges, mentions the alternatives in a clause, and asks to confirm the return. (ADR-007)
5. **Abuse.** The prompt says one redirect, then close on the second message. Fatima and the
   gold data close after **one** abusive message, offering ops contact. → Close politely on the
   first clear abuse and flag for review; a later on-topic message may reopen the conversation
   (the prompt's "abuse then cooperation" case), a second abuse gets silence. (ADR-008)
6. **STOP vs "stop wasting my time".** The prompt lists `stop` as an opt-out keyword; the gold
   data marks "…stop wasting my time" as abuse, not opt-out. → STOP detection is anchored
   (the whole message, or "stop" + a messaging verb), never a bare substring. (ADR-009)
7. **Reason codes.** The prompt has 4 reasons; the data has 5 codes and 8 remarks, and sandbox
   NDRs always carry the "Phone switched off" remark. → ADR-001 (amended).
8. **Free delivery.** The brief forbids promising free delivery; the prompt doesn't list it. →
   Added to the output guard.
9. **Time to first contact.** "Within 30 minutes" (brief) is not in the prompt. → The poll
   interval must be well under 30 minutes (default 2 min); time-to-first-contact is a console metric.
10. **Cost ceiling.** ₹10 per rescued shipment (transcript) is a hard number for model choice
    and the G1 report.
11. **Tanglish.** The prompt's bonus asks for romanised Tamil, but neither the pack nor
    Fatima mentions it. Kept as a bonus, covered by golden cases only.
12. **Preferred language.** It is null for 31% of NDRs, and conversations are sometimes in a
    different language from the tag (e.g. Hinglish for `hi`). → The opening uses the tag (or
    English if null); every later reply follows the customer's last message.
