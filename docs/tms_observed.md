# TMS sandbox: observed behaviour

Probed on 2026-12-21 (IST) with `scripts/probe_tms.py` (full run, ~190 calls) and
`scripts/probe_tms.py --only-extra` (follow-up experiments, ~70 calls; raw output in
[`tms_observed_extra.md`](tms_observed_extra.md)). Raw exchanges for the full run are below
the marker at the end of this file; `tms_observed.json` has the same data in machine form.
API keys are redacted everywhere.

**The TMS client is built from this page, not from the docs.**

## 1. Tenants and auth

`POST /v1/sandbox/tenants {"name"}` → `201`
```json
{"tenant_id": "t95b882e8", "api_key": "tms_<36 hex>", "ndr_events": 2000}
```
- `name` is optional (an empty body also works).
- **Every new tenant is seeded with the same 2,000 open NDRs** (`ndr_events: 2000`); AWBs and
  NDR ids are tenant-prefixed (`DLV95B8100000`, `NDR95B800001`), but contents are the same.
- Missing/invalid key → `401 {"error":{"code":"UNAUTHORIZED","message":"Missing or invalid API key"}}`.

## 2. Error format (uniform)

`{"error": {"code": "<UPPER_SNAKE>", "message": "<human text>"}}`

| HTTP | `code` | when |
|---|---|---|
| 400 | `BAD_JSON` | body is not JSON |
| 401 | `UNAUTHORIZED` | missing/invalid key |
| 404 | `NOT_FOUND` | unknown AWB ("No such shipment") or unknown route ("No such route", e.g. `/v1/pincodes/abcdef`, `GET /v1/webhooks`) |
| 409 | `OPTED_OUT` | re-attempt on a shipment whose customer opted out |
| 422 | `BAD_DATE` | re-attempt date outside today..today+3 IST, Sunday, bad format or missing. Message names the window: `"date must be between 2026-12-21 and 2026-12-24"` |
| 422 | `BAD_SLOT` | slot not in morning/afternoon/evening |
| 422 | `BAD_PINCODE` | address pincode missing or not 6 digits |
| 422 | `NOT_SERVICEABLE` | address pincode not serviceable ("We do not deliver to this pincode") |
| 422 | `BAD_MODE` | payment-mode other than `prepaid` ("Only prepaid is supported") |
| 429 | `RATE_LIMITED` | over the limit; `Retry-After` header in **seconds** (saw `37`) |
| 500 | `INTERNAL` | random, message always `"Upstream timeout"` |

4xx are deterministic → **never retry 4xx except 429**. 409/422 are business outcomes the agent
must handle (re-ask the customer, offer alternatives).

## 3. Reliability and rate limit

- **5xx:** 9 of ~260 calls (≈3–6% per run) returned `500 INTERNAL "Upstream timeout"`, every
  one on a **GET**; 0 of ~75 writes failed. A retry always succeeded on the 2nd attempt.
  We did **not** reproduce a "write applied but response lost" in the sandbox (30 un-retried
  opt-outs → 30 × 200 and 30 timeline events). The grader says their TMS does lose write
  responses, so the client is still built for it (reconcile-before-resend, §7).
- **Rate limit:** a rolling ~60 s window of 30 requests per key. A burst right after a
  throttled sequence hit `429` on request 21 (the earlier calls were still in the window).
  `Retry-After: 37`. No `X-RateLimit-*` headers. → token bucket at 25/min **and** honour
  `Retry-After`.
- Latency: 15–60 ms per call from Bengaluru (CloudFront `BLR50`).

## 4. NDR list

`GET /v1/ndr?status=open|closed&page=&per_page=&awb=`
```json
{"data": [NDR...], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}
```
- `per_page` is **capped at 50** (asking for 100 or 1000 returns 50); `per_page=0` → 1.
- Past the end → `data: []`, `next_page: null`. Unknown `status` → empty list (no error).
- `awb=` returns 0 or 1 item, `per_page` becomes 1.
- A fresh tenant has 0 closed NDRs. **An NDR moves to `closed` once a re-attempt is scheduled**
  (seen after the first `REATTEMPT_SCHEDULED`). Sandbox-created NDRs appear in `open` and add
  to `total`.

NDR object (all seen fields):
```json
{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit",
 "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door",
 "attempt_no": 2, "attempted_at": "2026-12-18T07:33:21.592Z", "payment_mode": "COD", "cod_amount": 399,
 "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null},
 "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
 "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

### Reason codes (seed, 2,000 NDRs)

| `reason_code` | n | `courier_remark` values |
|---|---|---|
| `CUSTOMER_NOT_REACHABLE` | 757 | Phone switched off, no answer at door |
| `ADDRESS_ISSUE` | 462 | Pincode mismatch (176) · Address incomplete, house number missing (151) · Could not locate, landmark needed (135) |
| `FUTURE_DELIVERY_REQUESTED` | 270 | Customer asked to come later |
| `CUSTOMER_REFUSED` | 266 | Refused at door (136) · Customer says not ordered (130) |
| `COD_NOT_READY` | 245 | Customer did not have cash |

Other seed facts: `preferred_language` hi 675 / null 613 / en 452 / ta 260; all `COD`;
`attempt_no` 1 or 2; one item per order; COD ₹199–₹1,649 (mean ₹926); 10 brands
(The Souled Store, Bombay Shaving Co, boAt, Lenskart Lite, Sugar Cosmetics, Snitch, Wakefit,
Bewakoof, Plum, Mamaearth); 10 cities; 790 distinct pincodes; addresses have **no landmark**.

## 5. Sandbox NDR creation

`POST /v1/sandbox/ndr {"reason_code","language","customer_name"}` → `201` + an NDR object.
- **No validation:** any `reason_code` (`"bogus"`), any `language` (`"xx"`, `"hinglish"`,
  `"tanglish"`) is accepted and echoed into `reason_code` / `customer.preferred_language`.
  An empty body creates a `CUSTOMER_NOT_REACHABLE` NDR copying seed customer #1.
- **Everything else is cloned from seed NDR #1**: brand Wakefit, ₹399, Kurta, phone
  9167021521, Mumbai 400013 — and **`courier_remark` is always "Phone switched off, no answer
  at door", whatever the reason code.** So for sandbox NDRs (which the graders use) the remark
  cannot tell "Refused at door" from "Customer says not ordered". → ADR-001 amended.
- AWB format `DLVS` + 8 hex; NDR id `NDRS` + 8 hex.

## 6. Shipment

`GET /v1/shipments/{awb}`
```json
{"awb": "DLVS2022811B", "brand": "Wakefit", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD",
 "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"},
 "next_attempt": {"date": "2026-12-21", "slot": "morning"}, "opted_out": false,
 "payment_link": "https://pay.dellivery.example/<awb>",   // only after payment-mode
 "timeline": [{"at": "...Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"},
              {"at": "...Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-24 evening"}]}
```
Statuses seen: `NDR`, `REATTEMPT_SCHEDULED`, `RTO_CONFIRMED`. Payment modes: `COD`, `PREPAID_PENDING`.

Timeline events and `detail` formats (used for reconciliation):

| write | event | detail |
|---|---|---|
| reattempt | `REATTEMPT_SCHEDULED` | `"{date} {slot}"` or `"{date} {slot}: {note}"` |
| address | `ADDRESS_UPDATED` | `"{line1}, {pincode}"` |
| payment-mode | `PAYMENT_LINK_SENT` | the payment link URL |
| rto | `RTO_CONFIRMED` | the reason (or `""`) |
| opt-out | `CUSTOMER_OPTED_OUT` | `""` |

## 7. Writes

All return `200` with a **shipment summary** (no timeline):
`{"awb","status","next_attempt","address","payment_mode","payment_link","opted_out"}`.

- **reattempt** `{date, slot, note?}` — `note` optional. Window enforced server-side in IST
  (today..today+3, no Sunday). Sets `status=REATTEMPT_SCHEDULED`, overwrites `next_attempt`.
- **address** `{line1, landmark?, city, pincode}` — 6-digit check, then serviceability check
  (422 `NOT_SERVICEABLE`). **Status stays `NDR` and `next_attempt` stays `null`** → an address
  fix must be followed by a re-attempt to actually get the parcel moving. Omitting `landmark`
  overwrites it to `null`.
- **payment-mode** `{mode:"prepaid"}` → `payment_mode=PREPAID_PENDING`, returns `payment_link`.
  Status unchanged (still needs a re-attempt for delivery).
- **rto** `{reason?}` → `status=RTO_CONFIRMED`; `reason` optional.
- **opt-out** `{}` → `opted_out=true`. After it, **re-attempt returns 409 `OPTED_OUT`**.

**The TMS does not enforce business state.** A re-attempt *after* RTO is accepted and flips
the status back to `REATTEMPT_SCHEDULED`. Every write without an Idempotency-Key is applied
again on repeat (3 identical re-attempts → 3 timeline events; RTO ×3, opt-out ×2, payment ×2).
→ our state machine is the only guard against contradictory or duplicate writes.

## 8. Idempotency-Key semantics (the important one)

| experiment | result |
|---|---|
| same key + same body | `200`, **byte-identical original response**, no new timeline event |
| same key + **different body** (slot changed) | `200`, **original response replayed**, new body silently ignored (no 409/422) |
| same key on a **different AWB** | `200`, **the other AWB's original response** — nothing applied to this AWB |
| payment-mode replay | original replayed, one `PAYMENT_LINK_SENT` |
| 12 distinct keys, RTO | 12 events (keys are not deduped by content) |

So keys are **scoped per tenant, not per AWB or endpoint**, and a reused key silently returns a
stale result. Consequences for the client:
1. Key = `sha256(tenant | awb | action | canonical_json(payload))` — unique per real intent,
   stable across retries of that intent.
2. A deliberate change of mind (new date) must produce a **new** key (payload differs), or it
   would be silently swallowed.
3. Never treat a `200` as proof that *this* payload was applied: verify the returned
   `awb`/`next_attempt`/`address` match the request; if not, reconcile via GET.

## 9. Pincodes

`GET /v1/pincodes/{pin}` → `{"pincode","valid","serviceable"}`.
- `valid` = "is 6 digits" (`000000` and `999999` are "valid"); 5 digits → `valid:false`;
  non-digits → `404 NOT_FOUND "No such route"`.
- Serviceable: all seeded pincodes sampled, and their +1 neighbours (e.g. 411045/411046,
  400013/400014). Not serviceable: 110001, 560001, 600001, 744101, 194101, 799001, 000000,
  999999. So the city alone doesn't decide it; always ask the API.

## 10. Webhooks

`POST /v1/webhooks {"url"}` → `200` echoing the body. **No validation** (`"not-a-url"` and `{}`
are accepted); no `GET` to list. Delivery of `ndr.created` could not be observed from a CLI
(no public receiver); it is verified against the deployed app in Phase 6. Until then the
poller (`status=open`, deduped by `awb + ndr_id`) is the source of truth.

## 11. What this changes in the design

- Rate limiter: token bucket 25/min per key + `Retry-After` + retry only 429/5xx/transport.
- Write path: outbox row → deterministic key → POST → verify response matches intent →
  on 5xx/timeout **reconcile with GET timeline** (match the event + detail format in §6)
  before resending with the **same** key.
- Address flow = `address` write, then a `reattempt` write (two outbox rows, both keyed).
- Our state machine forbids re-attempt after RTO/opt-out (the TMS won't).
- Sandbox NDRs: flow chosen by `reason_code`; for `CUSTOMER_REFUSED` the opening covers both
  "refused" and "not ordered" because the remark is unreliable.
- `preferred_language` may be `null` or any string → map known values, else detect from the
  customer's first reply (default English opening, plus a one-line Hindi hint if the brand allows).

<!-- RAW PROBE OUTPUT BELOW: regenerated by scripts/probe_tms.py -->

# TMS sandbox: observed behaviour (raw)

Generated by `scripts/probe_tms.py` on 2026-12-21T20:51:00+05:30 against `https://d2fx6o52qv8n2b.cloudfront.net`.
API keys are redacted. Every attempt is listed, including retried 5xx/429 responses.
The human-written summary of these findings is in the first section of this file.

## Derived facts

```json
{
  "tenant_response_keys": [
    "api_key",
    "ndr_events",
    "tenant_id"
  ],
  "ndr_list_keys": [
    "data",
    "next_page",
    "page",
    "per_page",
    "total"
  ],
  "walked_events": 2000,
  "reason_codes": {
    "CUSTOMER_NOT_REACHABLE": 757,
    "ADDRESS_ISSUE": 462,
    "FUTURE_DELIVERY_REQUESTED": 270,
    "CUSTOMER_REFUSED": 266,
    "COD_NOT_READY": 245
  },
  "preferred_language": {
    "hi": 675,
    "None": 613,
    "en": 452,
    "ta": 260
  },
  "brands": {
    "The Souled Store": 232,
    "Bombay Shaving Co": 215,
    "boAt": 201,
    "Lenskart Lite": 201,
    "Sugar Cosmetics": 200,
    "Snitch": 199,
    "Wakefit": 198,
    "Bewakoof": 196,
    "Plum": 194,
    "Mamaearth": 164
  },
  "payment_mode": {
    "COD": 2000
  },
  "attempt_no": {
    "2": 1015,
    "1": 985
  },
  "remarks_by_reason": {
    "CUSTOMER_NOT_REACHABLE": [
      "Phone switched off, no answer at door"
    ],
    "COD_NOT_READY": [
      "Customer did not have cash"
    ],
    "CUSTOMER_REFUSED": [
      "Customer says not ordered",
      "Refused at door"
    ],
    "FUTURE_DELIVERY_REQUESTED": [
      "Customer asked to come later"
    ],
    "ADDRESS_ISSUE": [
      "Address incomplete, house number missing",
      "Could not locate, landmark needed",
      "Pincode mismatch"
    ]
  },
  "unique_awbs": 2000,
  "unique_ndr_ids": 2000,
  "sandbox_created": {
    "CUSTOMER_NOT_REACHABLE": "DLVS2022811B",
    "COD_NOT_READY": "DLVS41AE3055",
    "CUSTOMER_REFUSED": "DLVS934C662F",
    "FUTURE_DELIVERY_REQUESTED": "DLVS3C43215C",
    "ADDRESS_ISSUE": "DLVSC2C366A9"
  },
  "seed_pincodes_count": 790,
  "ist_today": "2026-12-21",
  "shipment_after_reattempts": {
    "awb": "DLVS2022811B",
    "brand": "Wakefit",
    "status": "REATTEMPT_SCHEDULED",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": {
      "date": "2026-12-21",
      "slot": "morning"
    },
    "opted_out": false,
    "timeline": [
      {
        "at": "2026-12-21T15:17:25.057Z",
        "event": "DELIVERY_FAILED",
        "detail": "CUSTOMER_NOT_REACHABLE"
      },
      {
        "at": "2026-12-21T15:18:47.661Z",
        "event": "REATTEMPT_SCHEDULED",
        "detail": "2026-12-24 evening"
      },
      {
        "at": "2026-12-21T15:18:50.090Z",
        "event": "REATTEMPT_SCHEDULED",
        "detail": "2026-12-21 morning: customer asked"
      },
      {
        "at": "2026-12-21T15:18:52.519Z",
        "event": "REATTEMPT_SCHEDULED",
        "detail": "2026-12-21 morning: customer asked"
      }
    ]
  },
  "idem_first": {
    "awb": "DLVSFD8E5EF5",
    "status": "REATTEMPT_SCHEDULED",
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "afternoon"
    },
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "payment_mode": "COD",
    "payment_link": null,
    "opted_out": false
  },
  "idem_replay_same": {
    "awb": "DLVSFD8E5EF5",
    "status": "REATTEMPT_SCHEDULED",
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "afternoon"
    },
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "payment_mode": "COD",
    "payment_link": null,
    "opted_out": false
  },
  "idem_replay_identical": true,
  "idem_replay_diff_body": {
    "awb": "DLVSFD8E5EF5",
    "status": "REATTEMPT_SCHEDULED",
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "afternoon"
    },
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "payment_mode": "COD",
    "payment_link": null,
    "opted_out": false
  },
  "idem_other_awb": {
    "awb": "DLVSFD8E5EF5",
    "status": "REATTEMPT_SCHEDULED",
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "afternoon"
    },
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "payment_mode": "COD",
    "payment_link": null,
    "opted_out": false
  },
  "shipment_after_idem": {
    "awb": "DLVSFD8E5EF5",
    "brand": "Wakefit",
    "status": "REATTEMPT_SCHEDULED",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "afternoon"
    },
    "opted_out": false,
    "timeline": [
      {
        "at": "2026-12-21T15:17:42.072Z",
        "event": "DELIVERY_FAILED",
        "detail": "CUSTOMER_NOT_REACHABLE"
      },
      {
        "at": "2026-12-21T15:19:02.266Z",
        "event": "REATTEMPT_SCHEDULED",
        "detail": "2026-12-24 afternoon: idem test"
      }
    ]
  },
  "shipment_after_address": {
    "awb": "DLVS41AE3055",
    "brand": "Wakefit",
    "status": "NDR",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": null,
    "opted_out": false,
    "timeline": [
      {
        "at": "2026-12-21T15:17:27.488Z",
        "event": "DELIVERY_FAILED",
        "detail": "COD_NOT_READY"
      }
    ]
  },
  "shipment_after_payment": {
    "awb": "DLVS934C662F",
    "brand": "Wakefit",
    "status": "NDR",
    "payment_mode": "PREPAID_PENDING",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": null,
    "opted_out": false,
    "timeline": [
      {
        "at": "2026-12-21T15:17:29.916Z",
        "event": "DELIVERY_FAILED",
        "detail": "CUSTOMER_REFUSED"
      },
      {
        "at": "2026-12-21T15:19:41.152Z",
        "event": "PAYMENT_LINK_SENT",
        "detail": "https://pay.dellivery.example/DLVS934C662F"
      },
      {
        "at": "2026-12-21T15:19:43.579Z",
        "event": "PAYMENT_LINK_SENT",
        "detail": "https://pay.dellivery.example/DLVS934C662F"
      }
    ],
    "payment_link": "https://pay.dellivery.example/DLVS934C662F"
  },
  "shipment_after_rto": {
    "awb": "DLVS3C43215C",
    "brand": "Wakefit",
    "status": "REATTEMPT_SCHEDULED",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": {
      "date": "2026-12-24",
      "slot": "morning"
    },
    "opted_out": false,
    "timeline": [
      {
        "at": "2026-12-21T15:17:32.346Z",
        "event": "DELIVERY_FAILED",
        "detail": "FUTURE_DELIVERY_REQUESTED"
      },
      {
        "at": "2026-12-21T15:19:48.459Z",
        "event": "RTO_CONFIRMED",
        "detail": ""
      },
      {
        "at": "2026-12-21T15:19:50.888Z",
        "event": "RTO_CONFIRMED",
        "detail": "customer denied ordering"
      },
      {
        "at": "2026-12-21T15:19:53.316Z",
        "event": "RTO_CONFIRMED",
        "detail": "customer denied ordering"
      },
      {
        "at": "2026-12-21T15:19:55.761Z",
        "event": "REATTEMPT_SCHEDULED",
        "detail": "2026-12-24 morning"
      }
    ]
  },
  "shipment_after_optout": {
    "awb": "DLVSC2C366A9",
    "brand": "Wakefit",
    "status": "NDR",
    "payment_mode": "COD",
    "cod_amount": 399,
    "address": {
      "line1": "108, Civil Lines",
      "city": "Mumbai",
      "pincode": "400013"
    },
    "next_attempt": null,
    "opted_out": true,
    "timeline": [
      {
        "at": "2026-12-21T15:17:34.774Z",
        "event": "DELIVERY_FAILED",
        "detail": "ADDRESS_ISSUE"
      },
      {
        "at": "2026-12-21T15:20:03.062Z",
        "event": "CUSTOMER_OPTED_OUT",
        "detail": ""
      },
      {
        "at": "2026-12-21T15:20:05.491Z",
        "event": "CUSTOMER_OPTED_OUT",
        "detail": ""
      }
    ]
  },
  "first_429_at_request": 21,
  "429_headers": {
    "content-type": "application/json",
    "transfer-encoding": "chunked",
    "connection": "keep-alive",
    "retry-after": "37",
    "date": "Mon, 21 Dec 2026 15:20:23 GMT",
    "x-cache": "Error from cloudfront",
    "via": "1.1 6cbb5ab0cde2993e0fb6176991d8fd62.cloudfront.net (CloudFront)",
    "x-amz-cf-pop": "BLR50-P3",
    "x-amz-cf-id": "ytT6rXPsdp5Ovs1iv_bhjlU7aivLROMo-TQFyX21IfBDvtsDpDIJ8Q=="
  },
  "429_body": {
    "error": {
      "code": "RATE_LIMITED",
      "message": "Too many requests"
    }
  },
  "status_counts": {
    "201": 10,
    "401": 2,
    "200": 111,
    "500": 7,
    "404": 4,
    "422": 12,
    "400": 1,
    "409": 1,
    "429": 1
  }
}
```

## Raw exchanges

### Tenant creation

**create tenant** — `POST /v1/sandbox/tenants`

```
> {"name": "probe-cbd2a1"}
< 201  (141 ms)  content-type=application/json
{"tenant_id": "t95b882e8", "api_key": "tms_1e45…(redacted)", "ndr_events": 2000}
```

**create tenant: empty body** — `POST /v1/sandbox/tenants`

```
> {}
< 201  (47 ms)  content-type=application/json
{"tenant_id": "t7ee62b4b", "api_key": "tms_5efd…(redacted)", "ndr_events": 2000}
```


### Auth errors

**bad key** — `GET /v1/ndr`

```
< 401  (16 ms)  content-type=application/json
{"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}}
```

**no auth header** — `GET /v1/ndr`

```
< 401  (31 ms)  content-type=application/json
{"error": {"code": "UNAUTHORIZED", "message": "Missing or invalid API key"}}
```


### NDR listing and pagination

**default page (no params)** — `GET /v1/ndr`

```
< 200  (62 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B800002", "awb": "DLV95B8100001", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:12:12.083Z", "payment_mode": "COD", "cod_amount": 749, "customer": {"name": "Sneha Yadav", "phone": "9215336851", "preferred_language": null}, "address": {"line1": "332, Gandhi Nagar", "city": "Delhi", "pincode": "110033"}, "items": [{"sku": "SKU1376", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}
```

**per_page=1000 (cap?)** — `GET /v1/ndr` params=`{"status": "open", "per_page": 1000}`

```
< 200  (46 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B800002", "awb": "DLV95B8100001", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:12:12.083Z", "payment_mode": "COD", "cod_amount": 749, "customer": {"name": "Sneha Yadav", "phone": "9215336851", "preferred_language": null}, "address": {"line1": "332, Gandhi Nagar", "city": "Delhi", "pincode": "110033"}, "items": [{"sku": "SKU1376", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}
```

**page past the end** — `GET /v1/ndr` params=`{"status": "open", "page": 9999}`

```
< 200  (47 ms)  content-type=application/json
{"data": [], "page": 9999, "per_page": 50, "total": 2000, "next_page": null}
```

**closed list on fresh tenant** — `GET /v1/ndr` params=`{"status": "closed"}`

```
< 200  (16 ms)  content-type=application/json
{"data": [], "page": 1, "per_page": 50, "total": 0, "next_page": null}
```

**invalid status** — `GET /v1/ndr` params=`{"status": "bogus"}`

```
< 200  (47 ms)  content-type=application/json
{"data": [], "page": 1, "per_page": 50, "total": 0, "next_page": null}
```

**per_page=0** — `GET /v1/ndr` params=`{"per_page": 0}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2000, "next_page": 2}
```

**walk page 1** — `GET /v1/ndr` params=`{"status": "open", "page": 1, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B800002", "awb": "DLV95B8100001", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:12:12.083Z", "payment_mode": "COD", "cod_amount": 749, "customer": {"name": "Sneha Yadav", "phone": "9215336851", "preferred_language": null}, "address": {"line1": "332, Gandhi Nagar", "city": "Delhi", "pincode": "110033"}, "items": [{"sku": "SKU1376", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 1, "per_page": 50, "total": 2000, "next_page": 2}
```

**walk page 2** — `GET /v1/ndr` params=`{"status": "open", "page": 2, "per_page": 100}`

```
< 500  (31 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**walk page 2** — `GET /v1/ndr` params=`{"status": "open", "page": 2, "per_page": 100}` (attempt 2)

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800051", "awb": "DLV95B8100050", "brand": "Mamaearth", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-17T15:03:14.685Z", "payment_mode": "COD", "cod_amount": 1149, "customer": {"name": "Pooja Mishra", "phone": "9566345980", "preferred_language": "hi"}, "address": {"line1": "315, Gandhi Nagar", "city": "Jaipur", "pincode": "302085"}, "items": [{"sku": "SKU8995", "name": "Face wash", "qty": 1}]}, {"ndr_id": "NDR95B800052", "awb": "DLV95B8100051", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T23:28:31.984Z", "payment_mode": "COD", "cod_amount": 299, "customer": {"name": "Priya Rao", "phone": "9434239411", "preferred_language": "en"}, "address": {"line1": "286, Anna Salai", "city": "Hyderabad", "pincode": "500066"}, "items": [{"sku": "SKU4943", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 2, "per_page": 50, "total": 2000, "next_page": 3}
```

**walk page 3** — `GET /v1/ndr` params=`{"status": "open", "page": 3, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800101", "awb": "DLV95B8100100", "brand": "Sugar Cosmetics", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 1, "attempted_at": "2026-12-17T12:29:16.494Z", "payment_mode": "COD", "cod_amount": 849, "customer": {"name": "Vikram Verma", "phone": "9689307978", "preferred_language": "hi"}, "address": {"line1": "101, Sector 12", "city": "Lucknow", "pincode": "226018"}, "items": [{"sku": "SKU2890", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B800102", "awb": "DLV95B8100101", "brand": "Snitch", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 1, "attempted_at": "2026-12-20T04:52:56.259Z", "payment_mode": "COD", "cod_amount": 1349, "customer": {"name": "Rahul Nair", "phone": "9265994727", "preferred_language": "en"}, "address": {"line1": "375, Indiranagar 2nd Stage", "city": "Pune", "pincode": "411051"}, "items": [{"sku": "SKU1225", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 3, "per_page": 50, "total": 2000, "next_page": 4}
```

**walk page 4** — `GET /v1/ndr` params=`{"status": "open", "page": 4, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800151", "awb": "DLV95B8100150", "brand": "Snitch", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 2, "attempted_at": "2026-12-20T08:22:29.898Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Imran Yadav", "phone": "9798229972", "preferred_language": null}, "address": {"line1": "127, Station Road", "city": "Lucknow", "pincode": "226073"}, "items": [{"sku": "SKU3926", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B800152", "awb": "DLV95B8100151", "brand": "Lenskart Lite", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-18T09:59:37.040Z", "payment_mode": "COD", "cod_amount": 749, "customer": {"name": "Lakshmi Reddy", "phone": "9807358215", "preferred_language": "en"}, "address": {"line1": "22, Gandhi Nagar", "city": "Bengaluru", "pincode": "560075"}, "items": [{"sku": "SKU6129", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 4, "per_page": 50, "total": 2000, "next_page": 5}
```

**walk page 5** — `GET /v1/ndr` params=`{"status": "open", "page": 5, "per_page": 100}`

```
< 200  (62 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800201", "awb": "DLV95B8100200", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 2, "attempted_at": "2026-12-18T22:38:01.418Z", "payment_mode": "COD", "cod_amount": 299, "customer": {"name": "Suresh Reddy", "phone": "9561233568", "preferred_language": "hi"}, "address": {"line1": "394, Station Road", "city": "Lucknow", "pincode": "226062"}, "items": [{"sku": "SKU7998", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B800202", "awb": "DLV95B8100201", "brand": "Bewakoof", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-17T21:01:04.865Z", "payment_mode": "COD", "cod_amount": 899, "customer": {"name": "Divya Yadav", "phone": "9070137941", "preferred_language": "hi"}, "address": {"line1": "185, Sector 12", "city": "Lucknow", "pincode": "226089"}, "items": [{"sku": "SKU8580", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 5, "per_page": 50, "total": 2000, "next_page": 6}
```

**walk page 6** — `GET /v1/ndr` params=`{"status": "open", "page": 6, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800251", "awb": "DLV95B8100250", "brand": "Bewakoof", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 1, "attempted_at": "2026-12-17T20:32:25.977Z", "payment_mode": "COD", "cod_amount": 1149, "customer": {"name": "Sneha Iyer", "phone": "9976145848", "preferred_language": "en"}, "address": {"line1": "227, MG Road", "city": "Bengaluru", "pincode": "560095"}, "items": [{"sku": "SKU4011", "name": "Face wash", "qty": 1}]}, {"ndr_id": "NDR95B800252", "awb": "DLV95B8100251", "brand": "Sugar Cosmetics", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Could not locate, landmark needed", "attempt_no": 2, "attempted_at": "2026-12-18T04:48:56.404Z", "payment_mode": "COD", "cod_amount": 699, "customer": {"name": "Karthik Yadav", "phone": "9827548157", "preferred_language": null}, "address": {"line1": "300, MG Road", "city": "Coimbatore", "pincode": "641052"}, "items": [{"sku": "SKU9298", "name": "Face wash", "qty": 1}]}, "... 48 more"], "page": 6, "per_page": 50, "total": 2000, "next_page": 7}
```

**walk page 7** — `GET /v1/ndr` params=`{"status": "open", "page": 7, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800301", "awb": "DLV95B8100300", "brand": "Wakefit", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Could not locate, landmark needed", "attempt_no": 2, "attempted_at": "2026-12-18T02:30:27.149Z", "payment_mode": "COD", "cod_amount": 1199, "customer": {"name": "Kavya Nair", "phone": "9206591368", "preferred_language": null}, "address": {"line1": "256, Gandhi Nagar", "city": "Bengaluru", "pincode": "560072"}, "items": [{"sku": "SKU5334", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B800302", "awb": "DLV95B8100301", "brand": "Bewakoof", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Could not locate, landmark needed", "attempt_no": 2, "attempted_at": "2026-12-21T13:31:51.550Z", "payment_mode": "COD", "cod_amount": 1249, "customer": {"name": "Meena Singh", "phone": "9765265586", "preferred_language": null}, "address": {"line1": "359, Civil Lines", "city": "Bengaluru", "pincode": "560084"}, "items": [{"sku": "SKU6336", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 7, "per_page": 50, "total": 2000, "next_page": 8}
```

**walk page 8** — `GET /v1/ndr` params=`{"status": "open", "page": 8, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800351", "awb": "DLV95B8100350", "brand": "boAt", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Could not locate, landmark needed", "attempt_no": 1, "attempted_at": "2026-12-16T18:22:46.404Z", "payment_mode": "COD", "cod_amount": 299, "customer": {"name": "Sneha Sharma", "phone": "9375313763", "preferred_language": "hi"}, "address": {"line1": "165, Gandhi Nagar", "city": "Delhi", "pincode": "110088"}, "items": [{"sku": "SKU5010", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B800352", "awb": "DLV95B8100351", "brand": "Bombay Shaving Co", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 2, "attempted_at": "2026-12-16T23:28:55.541Z", "payment_mode": "COD", "cod_amount": 899, "customer": {"name": "Pooja Yadav", "phone": "9811822262", "preferred_language": "hi"}, "address": {"line1": "216, Station Road", "city": "Delhi", "pincode": "110046"}, "items": [{"sku": "SKU9860", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 8, "per_page": 50, "total": 2000, "next_page": 9}
```

**walk page 9** — `GET /v1/ndr` params=`{"status": "open", "page": 9, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800401", "awb": "DLV95B8100400", "brand": "Plum", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 1, "attempted_at": "2026-12-17T17:17:25.487Z", "payment_mode": "COD", "cod_amount": 1199, "customer": {"name": "Rahul Yadav", "phone": "9778716234", "preferred_language": null}, "address": {"line1": "339, Station Road", "city": "Delhi", "pincode": "110031"}, "items": [{"sku": "SKU5446", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B800402", "awb": "DLV95B8100401", "brand": "Bombay Shaving Co", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 2, "attempted_at": "2026-12-17T23:38:24.974Z", "payment_mode": "COD", "cod_amount": 699, "customer": {"name": "Priya Sharma", "phone": "9031757767", "preferred_language": null}, "address": {"line1": "166, MG Road", "city": "Mumbai", "pincode": "400094"}, "items": [{"sku": "SKU2400", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 9, "per_page": 50, "total": 2000, "next_page": 10}
```

**walk page 10** — `GET /v1/ndr` params=`{"status": "open", "page": 10, "per_page": 100}`

```
< 200  (63 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800451", "awb": "DLV95B8100450", "brand": "Bewakoof", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T07:09:26.696Z", "payment_mode": "COD", "cod_amount": 649, "customer": {"name": "Priya Singh", "phone": "9350867966", "preferred_language": null}, "address": {"line1": "145, Gandhi Nagar", "city": "Bengaluru", "pincode": "560087"}, "items": [{"sku": "SKU8424", "name": "Face wash", "qty": 1}]}, {"ndr_id": "NDR95B800452", "awb": "DLV95B8100451", "brand": "Snitch", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Could not locate, landmark needed", "attempt_no": 1, "attempted_at": "2026-12-21T05:02:24.636Z", "payment_mode": "COD", "cod_amount": 499, "customer": {"name": "Vikram Reddy", "phone": "9762805280", "preferred_language": "hi"}, "address": {"line1": "225, Station Road", "city": "Delhi", "pincode": "110095"}, "items": [{"sku": "SKU3209", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 10, "per_page": 50, "total": 2000, "next_page": 11}
```

**walk page 11** — `GET /v1/ndr` params=`{"status": "open", "page": 11, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800501", "awb": "DLV95B8100500", "brand": "Snitch", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-16T23:59:41.454Z", "payment_mode": "COD", "cod_amount": 349, "customer": {"name": "Suresh Verma", "phone": "9827293882", "preferred_language": "hi"}, "address": {"line1": "31, Anna Salai", "city": "Lucknow", "pincode": "226053"}, "items": [{"sku": "SKU3806", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B800502", "awb": "DLV95B8100501", "brand": "Wakefit", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 2, "attempted_at": "2026-12-21T10:16:55.255Z", "payment_mode": "COD", "cod_amount": 849, "customer": {"name": "Sneha Singh", "phone": "9827799920", "preferred_language": null}, "address": {"line1": "400, Sector 12", "city": "Coimbatore", "pincode": "641027"}, "items": [{"sku": "SKU3131", "name": "Lipstick", "qty": 1}]}, "... 48 more"], "page": 11, "per_page": 50, "total": 2000, "next_page": 12}
```

**walk page 12** — `GET /v1/ndr` params=`{"status": "open", "page": 12, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800551", "awb": "DLV95B8100550", "brand": "Bombay Shaving Co", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-20T18:53:28.188Z", "payment_mode": "COD", "cod_amount": 1499, "customer": {"name": "Divya Yadav", "phone": "9751247911", "preferred_language": "ta"}, "address": {"line1": "251, Indiranagar 2nd Stage", "city": "Chennai", "pincode": "600025"}, "items": [{"sku": "SKU5634", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B800552", "awb": "DLV95B8100551", "brand": "Snitch", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 2, "attempted_at": "2026-12-21T02:25:10.352Z", "payment_mode": "COD", "cod_amount": 1099, "customer": {"name": "Karthik Nair", "phone": "9215474410", "preferred_language": null}, "address": {"line1": "354, Anna Salai", "city": "Bengaluru", "pincode": "560015"}, "items": [{"sku": "SKU8461", "name": "Lipstick", "qty": 1}]}, "... 48 more"], "page": 12, "per_page": 50, "total": 2000, "next_page": 13}
```

**walk page 13** — `GET /v1/ndr` params=`{"status": "open", "page": 13, "per_page": 100}`

```
< 200  (46 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800601", "awb": "DLV95B8100600", "brand": "Mamaearth", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-20T02:13:16.151Z", "payment_mode": "COD", "cod_amount": 1649, "customer": {"name": "Arjun Yadav", "phone": "9540365285", "preferred_language": null}, "address": {"line1": "90, Indiranagar 2nd Stage", "city": "Jaipur", "pincode": "302020"}, "items": [{"sku": "SKU1180", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B800602", "awb": "DLV95B8100601", "brand": "The Souled Store", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-18T13:28:23.539Z", "payment_mode": "COD", "cod_amount": 349, "customer": {"name": "Pooja Sharma", "phone": "9664346185", "preferred_language": "hi"}, "address": {"line1": "351, Civil Lines", "city": "Delhi", "pincode": "110087"}, "items": [{"sku": "SKU5270", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 13, "per_page": 50, "total": 2000, "next_page": 14}
```

**walk page 14** — `GET /v1/ndr` params=`{"status": "open", "page": 14, "per_page": 100}`

```
< 200  (63 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800651", "awb": "DLV95B8100650", "brand": "Plum", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-21T14:57:12.458Z", "payment_mode": "COD", "cod_amount": 1199, "customer": {"name": "Pooja Nair", "phone": "9102097187", "preferred_language": "ta"}, "address": {"line1": "150, Sector 12", "city": "Chennai", "pincode": "600040"}, "items": [{"sku": "SKU2315", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B800652", "awb": "DLV95B8100651", "brand": "Snitch", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 2, "attempted_at": "2026-12-21T07:03:55.710Z", "payment_mode": "COD", "cod_amount": 1399, "customer": {"name": "Rohit Sharma", "phone": "9663001581", "preferred_language": null}, "address": {"line1": "365, Indiranagar 2nd Stage", "city": "Lucknow", "pincode": "226035"}, "items": [{"sku": "SKU8657", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 14, "per_page": 50, "total": 2000, "next_page": 15}
```

**walk page 15** — `GET /v1/ndr` params=`{"status": "open", "page": 15, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800701", "awb": "DLV95B8100700", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-17T16:15:55.230Z", "payment_mode": "COD", "cod_amount": 1099, "customer": {"name": "Suresh Mishra", "phone": "9264651377", "preferred_language": "hi"}, "address": {"line1": "92, Indiranagar 2nd Stage", "city": "Lucknow", "pincode": "226062"}, "items": [{"sku": "SKU6944", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B800702", "awb": "DLV95B8100701", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T17:44:44.695Z", "payment_mode": "COD", "cod_amount": 1249, "customer": {"name": "Suresh Pillai", "phone": "9560746854", "preferred_language": "ta"}, "address": {"line1": "372, Civil Lines", "city": "Coimbatore", "pincode": "641074"}, "items": [{"sku": "SKU9900", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 15, "per_page": 50, "total": 2000, "next_page": 16}
```

**walk page 16** — `GET /v1/ndr` params=`{"status": "open", "page": 16, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800751", "awb": "DLV95B8100750", "brand": "Lenskart Lite", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 2, "attempted_at": "2026-12-16T23:35:26.354Z", "payment_mode": "COD", "cod_amount": 949, "customer": {"name": "Kavya Mishra", "phone": "9388795250", "preferred_language": "hi"}, "address": {"line1": "66, Station Road", "city": "Delhi", "pincode": "110076"}, "items": [{"sku": "SKU2813", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B800752", "awb": "DLV95B8100751", "brand": "Bombay Shaving Co", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-19T23:57:18.100Z", "payment_mode": "COD", "cod_amount": 599, "customer": {"name": "Karthik Mishra", "phone": "9327322304", "preferred_language": "hi"}, "address": {"line1": "23, Gandhi Nagar", "city": "Jaipur", "pincode": "302062"}, "items": [{"sku": "SKU5596", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 16, "per_page": 50, "total": 2000, "next_page": 17}
```

**walk page 17** — `GET /v1/ndr` params=`{"status": "open", "page": 17, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800801", "awb": "DLV95B8100800", "brand": "Mamaearth", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 1, "attempted_at": "2026-12-19T10:12:13.000Z", "payment_mode": "COD", "cod_amount": 499, "customer": {"name": "Pooja Nair", "phone": "9257323072", "preferred_language": null}, "address": {"line1": "329, Sector 12", "city": "Mumbai", "pincode": "400095"}, "items": [{"sku": "SKU9192", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B800802", "awb": "DLV95B8100801", "brand": "The Souled Store", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 1, "attempted_at": "2026-12-20T08:46:33.136Z", "payment_mode": "COD", "cod_amount": 1299, "customer": {"name": "Lakshmi Pillai", "phone": "9071664869", "preferred_language": "en"}, "address": {"line1": "76, Sector 12", "city": "Pune", "pincode": "411083"}, "items": [{"sku": "SKU1176", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 17, "per_page": 50, "total": 2000, "next_page": 18}
```

**walk page 18** — `GET /v1/ndr` params=`{"status": "open", "page": 18, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800851", "awb": "DLV95B8100850", "brand": "Mamaearth", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T10:58:47.669Z", "payment_mode": "COD", "cod_amount": 1249, "customer": {"name": "Suresh Verma", "phone": "9515746979", "preferred_language": null}, "address": {"line1": "304, Civil Lines", "city": "Lucknow", "pincode": "226016"}, "items": [{"sku": "SKU2435", "name": "Wireless earbuds", "qty": 1}]}, {"ndr_id": "NDR95B800852", "awb": "DLV95B8100851", "brand": "boAt", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-18T23:07:15.413Z", "payment_mode": "COD", "cod_amount": 499, "customer": {"name": "Rahul Nair", "phone": "9290056081", "preferred_language": null}, "address": {"line1": "115, Gandhi Nagar", "city": "Pune", "pincode": "411056"}, "items": [{"sku": "SKU2663", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 18, "per_page": 50, "total": 2000, "next_page": 19}
```

**walk page 19** — `GET /v1/ndr` params=`{"status": "open", "page": 19, "per_page": 100}`

```
< 500  (62 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**walk page 19** — `GET /v1/ndr` params=`{"status": "open", "page": 19, "per_page": 100}` (attempt 2)

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800901", "awb": "DLV95B8100900", "brand": "The Souled Store", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 2, "attempted_at": "2026-12-18T19:34:42.151Z", "payment_mode": "COD", "cod_amount": 1649, "customer": {"name": "Pooja Yadav", "phone": "9872341601", "preferred_language": "hi"}, "address": {"line1": "277, Station Road", "city": "Delhi", "pincode": "110088"}, "items": [{"sku": "SKU5709", "name": "Wireless earbuds", "qty": 1}]}, {"ndr_id": "NDR95B800902", "awb": "DLV95B8100901", "brand": "Plum", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 1, "attempted_at": "2026-12-17T14:20:01.762Z", "payment_mode": "COD", "cod_amount": 649, "customer": {"name": "Priya Iyer", "phone": "9025906391", "preferred_language": "en"}, "address": {"line1": "257, MG Road", "city": "Pune", "pincode": "411071"}, "items": [{"sku": "SKU5862", "name": "Lipstick", "qty": 1}]}, "... 48 more"], "page": 19, "per_page": 50, "total": 2000, "next_page": 20}
```

**walk page 20** — `GET /v1/ndr` params=`{"status": "open", "page": 20, "per_page": 100}`

```
< 200  (63 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800951", "awb": "DLV95B8100950", "brand": "Bewakoof", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 1, "attempted_at": "2026-12-21T10:27:01.421Z", "payment_mode": "COD", "cod_amount": 999, "customer": {"name": "Kavya Yadav", "phone": "9770555037", "preferred_language": "hi"}, "address": {"line1": "304, MG Road", "city": "Delhi", "pincode": "110019"}, "items": [{"sku": "SKU1872", "name": "Cotton T-shirt", "qty": 1}]}, {"ndr_id": "NDR95B800952", "awb": "DLV95B8100951", "brand": "Plum", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 1, "attempted_at": "2026-12-20T11:48:30.296Z", "payment_mode": "COD", "cod_amount": 1099, "customer": {"name": "Karthik Rao", "phone": "9249403374", "preferred_language": "ta"}, "address": {"line1": "197, Gandhi Nagar", "city": "Chennai", "pincode": "600058"}, "items": [{"sku": "SKU1319", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 20, "per_page": 50, "total": 2000, "next_page": 21}
```

**walk page 21** — `GET /v1/ndr` params=`{"status": "open", "page": 21, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801001", "awb": "DLV95B8101000", "brand": "Snitch", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-20T13:18:39.103Z", "payment_mode": "COD", "cod_amount": 1449, "customer": {"name": "Kavya Krishnan", "phone": "9634494151", "preferred_language": "hi"}, "address": {"line1": "274, MG Road", "city": "Lucknow", "pincode": "226046"}, "items": [{"sku": "SKU3130", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B801002", "awb": "DLV95B8101001", "brand": "The Souled Store", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 2, "attempted_at": "2026-12-20T10:40:44.033Z", "payment_mode": "COD", "cod_amount": 699, "customer": {"name": "Priya Yadav", "phone": "9867790431", "preferred_language": "ta"}, "address": {"line1": "342, MG Road", "city": "Coimbatore", "pincode": "641073"}, "items": [{"sku": "SKU9925", "name": "Cotton T-shirt", "qty": 1}]}, "... 48 more"], "page": 21, "per_page": 50, "total": 2000, "next_page": 22}
```

**walk page 22** — `GET /v1/ndr` params=`{"status": "open", "page": 22, "per_page": 100}`

```
< 200  (63 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801051", "awb": "DLV95B8101050", "brand": "Bewakoof", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-20T20:29:36.773Z", "payment_mode": "COD", "cod_amount": 1649, "customer": {"name": "Kavya Mishra", "phone": "9871200047", "preferred_language": "hi"}, "address": {"line1": "302, MG Road", "city": "Jaipur", "pincode": "302012"}, "items": [{"sku": "SKU6185", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B801052", "awb": "DLV95B8101051", "brand": "The Souled Store", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 1, "attempted_at": "2026-12-21T09:23:22.539Z", "payment_mode": "COD", "cod_amount": 999, "customer": {"name": "Rohit Iyer", "phone": "9418644148", "preferred_language": null}, "address": {"line1": "304, MG Road", "city": "Coimbatore", "pincode": "641056"}, "items": [{"sku": "SKU9125", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 22, "per_page": 50, "total": 2000, "next_page": 23}
```

**walk page 23** — `GET /v1/ndr` params=`{"status": "open", "page": 23, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801101", "awb": "DLV95B8101100", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-19T13:27:54.990Z", "payment_mode": "COD", "cod_amount": 1449, "customer": {"name": "Rahul Reddy", "phone": "9904249825", "preferred_language": "hi"}, "address": {"line1": "348, MG Road", "city": "Patna", "pincode": "800065"}, "items": [{"sku": "SKU1879", "name": "Wireless earbuds", "qty": 1}]}, {"ndr_id": "NDR95B801102", "awb": "DLV95B8101101", "brand": "Bombay Shaving Co", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-20T01:31:29.165Z", "payment_mode": "COD", "cod_amount": 499, "customer": {"name": "Lakshmi Yadav", "phone": "9741682538", "preferred_language": "hi"}, "address": {"line1": "80, Station Road", "city": "Mumbai", "pincode": "400021"}, "items": [{"sku": "SKU5714", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 23, "per_page": 50, "total": 2000, "next_page": 24}
```

**walk page 24** — `GET /v1/ndr` params=`{"status": "open", "page": 24, "per_page": 100}`

```
< 200  (46 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801151", "awb": "DLV95B8101150", "brand": "Bewakoof", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-20T16:11:14.571Z", "payment_mode": "COD", "cod_amount": 1499, "customer": {"name": "Vikram Krishnan", "phone": "9424353581", "preferred_language": "en"}, "address": {"line1": "391, Gandhi Nagar", "city": "Hyderabad", "pincode": "500094"}, "items": [{"sku": "SKU9080", "name": "Face wash", "qty": 1}]}, {"ndr_id": "NDR95B801152", "awb": "DLV95B8101151", "brand": "Mamaearth", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 1, "attempted_at": "2026-12-17T13:09:39.582Z", "payment_mode": "COD", "cod_amount": 799, "customer": {"name": "Anjali Iyer", "phone": "9331862960", "preferred_language": "hi"}, "address": {"line1": "393, Station Road", "city": "Patna", "pincode": "800094"}, "items": [{"sku": "SKU5447", "name": "Lipstick", "qty": 1}]}, "... 48 more"], "page": 24, "per_page": 50, "total": 2000, "next_page": 25}
```

**walk page 25** — `GET /v1/ndr` params=`{"status": "open", "page": 25, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801201", "awb": "DLV95B8101200", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-19T06:29:22.253Z", "payment_mode": "COD", "cod_amount": 649, "customer": {"name": "Sneha Rao", "phone": "9086560910", "preferred_language": "hi"}, "address": {"line1": "197, Sector 12", "city": "Delhi", "pincode": "110051"}, "items": [{"sku": "SKU4698", "name": "Cotton T-shirt", "qty": 1}]}, {"ndr_id": "NDR95B801202", "awb": "DLV95B8101201", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-19T18:42:00.447Z", "payment_mode": "COD", "cod_amount": 1599, "customer": {"name": "Rahul Verma", "phone": "9710317555", "preferred_language": "hi"}, "address": {"line1": "273, MG Road", "city": "Patna", "pincode": "800085"}, "items": [{"sku": "SKU4476", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 25, "per_page": 50, "total": 2000, "next_page": 26}
```

**walk page 26** — `GET /v1/ndr` params=`{"status": "open", "page": 26, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801251", "awb": "DLV95B8101250", "brand": "Bombay Shaving Co", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-19T04:39:35.505Z", "payment_mode": "COD", "cod_amount": 249, "customer": {"name": "Rahul Krishnan", "phone": "9872948961", "preferred_language": "en"}, "address": {"line1": "250, Gandhi Nagar", "city": "Pune", "pincode": "411055"}, "items": [{"sku": "SKU1406", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B801252", "awb": "DLV95B8101251", "brand": "The Souled Store", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Pincode mismatch", "attempt_no": 2, "attempted_at": "2026-12-21T13:08:55.144Z", "payment_mode": "COD", "cod_amount": 549, "customer": {"name": "Imran Nair", "phone": "9572525625", "preferred_language": "en"}, "address": {"line1": "173, Gandhi Nagar", "city": "Pune", "pincode": "411023"}, "items": [{"sku": "SKU2234", "name": "Cotton T-shirt", "qty": 1}]}, "... 48 more"], "page": 26, "per_page": 50, "total": 2000, "next_page": 27}
```

**walk page 27** — `GET /v1/ndr` params=`{"status": "open", "page": 27, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801301", "awb": "DLV95B8101300", "brand": "Sugar Cosmetics", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 1, "attempted_at": "2026-12-20T17:33:26.874Z", "payment_mode": "COD", "cod_amount": 749, "customer": {"name": "Rohit Singh", "phone": "9586734461", "preferred_language": "en"}, "address": {"line1": "87, MG Road", "city": "Bengaluru", "pincode": "560020"}, "items": [{"sku": "SKU7858", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B801302", "awb": "DLV95B8101301", "brand": "Bewakoof", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 2, "attempted_at": "2026-12-21T03:37:46.687Z", "payment_mode": "COD", "cod_amount": 949, "customer": {"name": "Anjali Verma", "phone": "9747536432", "preferred_language": "en"}, "address": {"line1": "264, Gandhi Nagar", "city": "Hyderabad", "pincode": "500019"}, "items": [{"sku": "SKU4240", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 27, "per_page": 50, "total": 2000, "next_page": 28}
```

**walk page 28** — `GET /v1/ndr` params=`{"status": "open", "page": 28, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801351", "awb": "DLV95B8101350", "brand": "Wakefit", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 2, "attempted_at": "2026-12-19T01:12:58.901Z", "payment_mode": "COD", "cod_amount": 849, "customer": {"name": "Suresh Rao", "phone": "9261134869", "preferred_language": null}, "address": {"line1": "130, MG Road", "city": "Delhi", "pincode": "110077"}, "items": [{"sku": "SKU9095", "name": "Wireless earbuds", "qty": 1}]}, {"ndr_id": "NDR95B801352", "awb": "DLV95B8101351", "brand": "Plum", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 1, "attempted_at": "2026-12-19T12:02:45.984Z", "payment_mode": "COD", "cod_amount": 1599, "customer": {"name": "Rohit Iyer", "phone": "9690532437", "preferred_language": null}, "address": {"line1": "68, Sector 12", "city": "Coimbatore", "pincode": "641056"}, "items": [{"sku": "SKU6504", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 28, "per_page": 50, "total": 2000, "next_page": 29}
```

**walk page 29** — `GET /v1/ndr` params=`{"status": "open", "page": 29, "per_page": 100}`

```
< 200  (62 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801401", "awb": "DLV95B8101400", "brand": "Wakefit", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 1, "attempted_at": "2026-12-17T17:38:16.222Z", "payment_mode": "COD", "cod_amount": 299, "customer": {"name": "Priya Gupta", "phone": "9966499194", "preferred_language": "hi"}, "address": {"line1": "73, Sector 12", "city": "Lucknow", "pincode": "226088"}, "items": [{"sku": "SKU8371", "name": "Face wash", "qty": 1}]}, {"ndr_id": "NDR95B801402", "awb": "DLV95B8101401", "brand": "Bombay Shaving Co", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 1, "attempted_at": "2026-12-18T02:45:36.786Z", "payment_mode": "COD", "cod_amount": 1349, "customer": {"name": "Anjali Pillai", "phone": "9396062110", "preferred_language": "en"}, "address": {"line1": "376, Anna Salai", "city": "Pune", "pincode": "411054"}, "items": [{"sku": "SKU4327", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 29, "per_page": 50, "total": 2000, "next_page": 30}
```

**walk page 30** — `GET /v1/ndr` params=`{"status": "open", "page": 30, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801451", "awb": "DLV95B8101450", "brand": "Plum", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-20T12:45:22.136Z", "payment_mode": "COD", "cod_amount": 599, "customer": {"name": "Arjun Reddy", "phone": "9394736777", "preferred_language": "en"}, "address": {"line1": "174, Station Road", "city": "Bengaluru", "pincode": "560066"}, "items": [{"sku": "SKU5983", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B801452", "awb": "DLV95B8101451", "brand": "Bombay Shaving Co", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-17T00:24:36.786Z", "payment_mode": "COD", "cod_amount": 449, "customer": {"name": "Arjun Verma", "phone": "9823372952", "preferred_language": "en"}, "address": {"line1": "182, Gandhi Nagar", "city": "Hyderabad", "pincode": "500086"}, "items": [{"sku": "SKU8439", "name": "Cotton T-shirt", "qty": 1}]}, "... 48 more"], "page": 30, "per_page": 50, "total": 2000, "next_page": 31}
```

**walk page 31** — `GET /v1/ndr` params=`{"status": "open", "page": 31, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801501", "awb": "DLV95B8101500", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 1, "attempted_at": "2026-12-16T22:54:52.531Z", "payment_mode": "COD", "cod_amount": 949, "customer": {"name": "Pooja Reddy", "phone": "9003392693", "preferred_language": "en"}, "address": {"line1": "295, Anna Salai", "city": "Pune", "pincode": "411048"}, "items": [{"sku": "SKU8792", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B801502", "awb": "DLV95B8101501", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-21T00:03:27.430Z", "payment_mode": "COD", "cod_amount": 299, "customer": {"name": "Divya Mishra", "phone": "9230939461", "preferred_language": null}, "address": {"line1": "13, Gandhi Nagar", "city": "Mumbai", "pincode": "400011"}, "items": [{"sku": "SKU6990", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 31, "per_page": 50, "total": 2000, "next_page": 32}
```

**walk page 32** — `GET /v1/ndr` params=`{"status": "open", "page": 32, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801551", "awb": "DLV95B8101550", "brand": "Mamaearth", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-19T13:06:10.673Z", "payment_mode": "COD", "cod_amount": 699, "customer": {"name": "Rahul Sharma", "phone": "9225351185", "preferred_language": null}, "address": {"line1": "60, Anna Salai", "city": "Patna", "pincode": "800078"}, "items": [{"sku": "SKU8225", "name": "Wireless earbuds", "qty": 1}]}, {"ndr_id": "NDR95B801552", "awb": "DLV95B8101551", "brand": "Mamaearth", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-17T23:14:23.161Z", "payment_mode": "COD", "cod_amount": 999, "customer": {"name": "Imran Yadav", "phone": "9787007339", "preferred_language": "hi"}, "address": {"line1": "222, Civil Lines", "city": "Patna", "pincode": "800012"}, "items": [{"sku": "SKU4218", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 32, "per_page": 50, "total": 2000, "next_page": 33}
```

**walk page 33** — `GET /v1/ndr` params=`{"status": "open", "page": 33, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801601", "awb": "DLV95B8101600", "brand": "Snitch", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-20T20:11:02.006Z", "payment_mode": "COD", "cod_amount": 899, "customer": {"name": "Pooja Krishnan", "phone": "9606593930", "preferred_language": null}, "address": {"line1": "356, Sector 12", "city": "Delhi", "pincode": "110075"}, "items": [{"sku": "SKU3420", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B801602", "awb": "DLV95B8101601", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-20T23:41:53.908Z", "payment_mode": "COD", "cod_amount": 849, "customer": {"name": "Lakshmi Verma", "phone": "9519264287", "preferred_language": "ta"}, "address": {"line1": "239, Station Road", "city": "Coimbatore", "pincode": "641032"}, "items": [{"sku": "SKU2978", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 33, "per_page": 50, "total": 2000, "next_page": 34}
```

**walk page 34** — `GET /v1/ndr` params=`{"status": "open", "page": 34, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801651", "awb": "DLV95B8101650", "brand": "boAt", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 2, "attempted_at": "2026-12-17T08:52:28.729Z", "payment_mode": "COD", "cod_amount": 849, "customer": {"name": "Sneha Iyer", "phone": "9536197667", "preferred_language": "hi"}, "address": {"line1": "241, MG Road", "city": "Jaipur", "pincode": "302047"}, "items": [{"sku": "SKU2258", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B801652", "awb": "DLV95B8101651", "brand": "Lenskart Lite", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-18T12:03:42.784Z", "payment_mode": "COD", "cod_amount": 449, "customer": {"name": "Rahul Iyer", "phone": "9652099290", "preferred_language": null}, "address": {"line1": "224, Indiranagar 2nd Stage", "city": "Coimbatore", "pincode": "641060"}, "items": [{"sku": "SKU1984", "name": "Cotton T-shirt", "qty": 1}]}, "... 48 more"], "page": 34, "per_page": 50, "total": 2000, "next_page": 35}
```

**walk page 35** — `GET /v1/ndr` params=`{"status": "open", "page": 35, "per_page": 100}`

```
< 200  (46 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801701", "awb": "DLV95B8101700", "brand": "Bewakoof", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-19T17:51:09.541Z", "payment_mode": "COD", "cod_amount": 1349, "customer": {"name": "Sneha Gupta", "phone": "9792326098", "preferred_language": null}, "address": {"line1": "337, Anna Salai", "city": "Chennai", "pincode": "600031"}, "items": [{"sku": "SKU4003", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B801702", "awb": "DLV95B8101701", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 1, "attempted_at": "2026-12-19T06:04:54.065Z", "payment_mode": "COD", "cod_amount": 649, "customer": {"name": "Karthik Mishra", "phone": "9716826394", "preferred_language": "en"}, "address": {"line1": "118, Gandhi Nagar", "city": "Bengaluru", "pincode": "560059"}, "items": [{"sku": "SKU3010", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 35, "per_page": 50, "total": 2000, "next_page": 36}
```

**walk page 36** — `GET /v1/ndr` params=`{"status": "open", "page": 36, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801751", "awb": "DLV95B8101750", "brand": "Bewakoof", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-18T00:31:00.562Z", "payment_mode": "COD", "cod_amount": 1349, "customer": {"name": "Anjali Nair", "phone": "9257853741", "preferred_language": "hi"}, "address": {"line1": "156, Indiranagar 2nd Stage", "city": "Delhi", "pincode": "110071"}, "items": [{"sku": "SKU8502", "name": "Kurta", "qty": 1}]}, {"ndr_id": "NDR95B801752", "awb": "DLV95B8101751", "brand": "Snitch", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Customer asked to come later", "attempt_no": 1, "attempted_at": "2026-12-17T10:39:04.653Z", "payment_mode": "COD", "cod_amount": 449, "customer": {"name": "Vikram Pillai", "phone": "9071225489", "preferred_language": null}, "address": {"line1": "47, Sector 12", "city": "Patna", "pincode": "800023"}, "items": [{"sku": "SKU6590", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 36, "per_page": 50, "total": 2000, "next_page": 37}
```

**walk page 37** — `GET /v1/ndr` params=`{"status": "open", "page": 37, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801801", "awb": "DLV95B8101800", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 1, "attempted_at": "2026-12-18T12:09:49.079Z", "payment_mode": "COD", "cod_amount": 199, "customer": {"name": "Suresh Singh", "phone": "9171954754", "preferred_language": "en"}, "address": {"line1": "70, Sector 12", "city": "Hyderabad", "pincode": "500095"}, "items": [{"sku": "SKU3247", "name": "Cotton T-shirt", "qty": 1}]}, {"ndr_id": "NDR95B801802", "awb": "DLV95B8101801", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 1, "attempted_at": "2026-12-18T22:17:15.363Z", "payment_mode": "COD", "cod_amount": 1199, "customer": {"name": "Anjali Mishra", "phone": "9692291715", "preferred_language": "en"}, "address": {"line1": "251, Station Road", "city": "Pune", "pincode": "411025"}, "items": [{"sku": "SKU8443", "name": "Trimmer", "qty": 1}]}, "... 48 more"], "page": 37, "per_page": 50, "total": 2000, "next_page": 38}
```

**walk page 38** — `GET /v1/ndr` params=`{"status": "open", "page": 38, "per_page": 100}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801851", "awb": "DLV95B8101850", "brand": "Lenskart Lite", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-17T21:07:32.384Z", "payment_mode": "COD", "cod_amount": 1099, "customer": {"name": "Vikram Yadav", "phone": "9991997539", "preferred_language": null}, "address": {"line1": "119, Gandhi Nagar", "city": "Hyderabad", "pincode": "500053"}, "items": [{"sku": "SKU9267", "name": "Lipstick", "qty": 1}]}, {"ndr_id": "NDR95B801852", "awb": "DLV95B8101851", "brand": "Snitch", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Address incomplete, house number missing", "attempt_no": 2, "attempted_at": "2026-12-18T00:30:26.466Z", "payment_mode": "COD", "cod_amount": 1449, "customer": {"name": "Divya Krishnan", "phone": "9872686650", "preferred_language": null}, "address": {"line1": "89, Anna Salai", "city": "Patna", "pincode": "800084"}, "items": [{"sku": "SKU8002", "name": "Wireless earbuds", "qty": 1}]}, "... 48 more"], "page": 38, "per_page": 50, "total": 2000, "next_page": 39}
```

**walk page 39** — `GET /v1/ndr` params=`{"status": "open", "page": 39, "per_page": 100}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801901", "awb": "DLV95B8101900", "brand": "Lenskart Lite", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 2, "attempted_at": "2026-12-21T12:16:19.584Z", "payment_mode": "COD", "cod_amount": 999, "customer": {"name": "Suresh Verma", "phone": "9655906275", "preferred_language": "en"}, "address": {"line1": "195, Gandhi Nagar", "city": "Pune", "pincode": "411065"}, "items": [{"sku": "SKU1732", "name": "Pillow", "qty": 1}]}, {"ndr_id": "NDR95B801902", "awb": "DLV95B8101901", "brand": "Bewakoof", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Customer says not ordered", "attempt_no": 1, "attempted_at": "2026-12-21T14:06:15.085Z", "payment_mode": "COD", "cod_amount": 549, "customer": {"name": "Imran Reddy", "phone": "9819548504", "preferred_language": "en"}, "address": {"line1": "189, Sector 12", "city": "Hyderabad", "pincode": "500054"}, "items": [{"sku": "SKU5645", "name": "Pillow", "qty": 1}]}, "... 48 more"], "page": 39, "per_page": 50, "total": 2000, "next_page": 40}
```

**walk page 40** — `GET /v1/ndr` params=`{"status": "open", "page": 40, "per_page": 100}`

```
< 200  (62 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B801951", "awb": "DLV95B8101950", "brand": "Sugar Cosmetics", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Refused at door", "attempt_no": 2, "attempted_at": "2026-12-20T21:41:04.906Z", "payment_mode": "COD", "cod_amount": 1649, "customer": {"name": "Sneha Reddy", "phone": "9571283300", "preferred_language": "ta"}, "address": {"line1": "36, Station Road", "city": "Chennai", "pincode": "600082"}, "items": [{"sku": "SKU2563", "name": "Trimmer", "qty": 1}]}, {"ndr_id": "NDR95B801952", "awb": "DLV95B8101951", "brand": "Lenskart Lite", "reason_code": "COD_NOT_READY", "courier_remark": "Customer did not have cash", "attempt_no": 2, "attempted_at": "2026-12-19T14:12:50.135Z", "payment_mode": "COD", "cod_amount": 949, "customer": {"name": "Lakshmi Yadav", "phone": "9686545115", "preferred_language": null}, "address": {"line1": "183, Sector 12", "city": "Lucknow", "pincode": "226057"}, "items": [{"sku": "SKU9518", "name": "Kurta", "qty": 1}]}, "... 48 more"], "page": 40, "per_page": 50, "total": 2000, "next_page": null}
```

**filter by awb** — `GET /v1/ndr` params=`{"awb": "DLV95B8100000"}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}], "status": "open"}], "page": 1, "per_page": 1, "total": 1, "next_page": null}
```

**filter by unknown awb** — `GET /v1/ndr` params=`{"awb": "DLVNOPE000"}`

```
< 200  (31 ms)  content-type=application/json
{"data": [], "page": 1, "per_page": 1, "total": 0, "next_page": null}
```


### Sandbox NDR creation (one per reason code)

**sandbox ndr CUSTOMER_NOT_REACHABLE** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Asha Probe"}
< 201  (31 ms)  content-type=application/json
{"ndr_id": "NDRS896AF755", "awb": "DLVS2022811B", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:25.057Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "en"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr COD_NOT_READY** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "COD_NOT_READY", "language": "hi", "customer_name": "Asha Probe"}
< 201  (32 ms)  content-type=application/json
{"ndr_id": "NDRS238C7BEA", "awb": "DLVS41AE3055", "brand": "Wakefit", "reason_code": "COD_NOT_READY", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:27.488Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "hi"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr CUSTOMER_REFUSED** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "CUSTOMER_REFUSED", "language": "hinglish", "customer_name": "Asha Probe"}
< 201  (31 ms)  content-type=application/json
{"ndr_id": "NDRS0EA8F74E", "awb": "DLVS934C662F", "brand": "Wakefit", "reason_code": "CUSTOMER_REFUSED", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:29.916Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "hinglish"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr FUTURE_DELIVERY_REQUESTED** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "FUTURE_DELIVERY_REQUESTED", "language": "ta", "customer_name": "Asha Probe"}
< 201  (31 ms)  content-type=application/json
{"ndr_id": "NDRS166D7789", "awb": "DLVS3C43215C", "brand": "Wakefit", "reason_code": "FUTURE_DELIVERY_REQUESTED", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:32.346Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "ta"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr ADDRESS_ISSUE** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "ADDRESS_ISSUE", "language": "tanglish", "customer_name": "Asha Probe"}
< 201  (31 ms)  content-type=application/json
{"ndr_id": "NDRSD394008D", "awb": "DLVSC2C366A9", "brand": "Wakefit", "reason_code": "ADDRESS_ISSUE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:34.774Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "tanglish"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr: unknown reason/language** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "NOT_A_REAL_CODE", "language": "xx", "customer_name": "X"}
< 201  (16 ms)  content-type=application/json
{"ndr_id": "NDRS545B51DD", "awb": "DLVSC625B82C", "brand": "Wakefit", "reason_code": "NOT_A_REAL_CODE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:37.201Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "X", "phone": "9167021521", "preferred_language": "xx"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox ndr: empty body** — `POST /v1/sandbox/ndr`

```
> {}
< 201  (31 ms)  content-type=application/json
{"ndr_id": "NDRS715E58FB", "awb": "DLVS109999D0", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:39.630Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**extra sandbox ndr** — `POST /v1/sandbox/ndr`

```
> {"reason_code": "CUSTOMER_NOT_REACHABLE", "language": "en", "customer_name": "Extra Probe"}
< 201  (47 ms)  content-type=application/json
{"ndr_id": "NDRS4BC6D3BA", "awb": "DLVSFD8E5EF5", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:42.072Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Extra Probe", "phone": "9167021521", "preferred_language": "en"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}
```

**sandbox NDR visible via awb filter?** — `GET /v1/ndr` params=`{"awb": "DLVS2022811B"}`

```
< 200  (16 ms)  content-type=application/json
{"data": [{"ndr_id": "NDRS896AF755", "awb": "DLVS2022811B", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:25.057Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "en"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}], "status": "open"}], "page": 1, "per_page": 1, "total": 1, "next_page": null}
```

**total after sandbox creates** — `GET /v1/ndr` params=`{"status": "open", "per_page": 1}`

```
< 200  (15 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2008, "next_page": 2}
```


### Shipment

**shipment (sandbox)** — `GET /v1/shipments/DLVS2022811B`

```
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS2022811B", "brand": "Wakefit", "status": "NDR", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": null, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:25.057Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}]}
```

**shipment (seed)** — `GET /v1/shipments/DLV95B8100000`

```
< 200  (31 ms)  content-type=application/json
{"awb": "DLV95B8100000", "brand": "Wakefit", "status": "NDR", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": null, "opted_out": false, "timeline": [{"at": "2026-12-18T07:41:26.579Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}]}
```

**unknown shipment** — `GET /v1/shipments/DLVNOPE000`

```
< 404  (31 ms)  content-type=application/json
{"error": {"code": "NOT_FOUND", "message": "No such shipment"}}
```


### Pincodes

**pincode 400013** — `GET /v1/pincodes/400013`

```
< 200  (16 ms)  content-type=application/json
{"pincode": "400013", "valid": true, "serviceable": true}
```

**pincode 110001** — `GET /v1/pincodes/110001`

```
< 500  (16 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**pincode 110001** — `GET /v1/pincodes/110001` (attempt 2)

```
< 200  (32 ms)  content-type=application/json
{"pincode": "110001", "valid": true, "serviceable": false}
```

**pincode 600001** — `GET /v1/pincodes/600001`

```
< 200  (15 ms)  content-type=application/json
{"pincode": "600001", "valid": true, "serviceable": false}
```

**pincode 560001** — `GET /v1/pincodes/560001`

```
< 200  (31 ms)  content-type=application/json
{"pincode": "560001", "valid": true, "serviceable": false}
```

**pincode 744101** — `GET /v1/pincodes/744101`

```
< 200  (16 ms)  content-type=application/json
{"pincode": "744101", "valid": true, "serviceable": false}
```

**pincode 194101** — `GET /v1/pincodes/194101`

```
< 500  (31 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**pincode 194101** — `GET /v1/pincodes/194101` (attempt 2)

```
< 200  (31 ms)  content-type=application/json
{"pincode": "194101", "valid": true, "serviceable": false}
```

**pincode 799001** — `GET /v1/pincodes/799001`

```
< 200  (31 ms)  content-type=application/json
{"pincode": "799001", "valid": true, "serviceable": false}
```

**pincode 000000** — `GET /v1/pincodes/000000`

```
< 200  (31 ms)  content-type=application/json
{"pincode": "000000", "valid": true, "serviceable": false}
```

**pincode 999999** — `GET /v1/pincodes/999999`

```
< 500  (32 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**pincode 999999** — `GET /v1/pincodes/999999` (attempt 2)

```
< 200  (16 ms)  content-type=application/json
{"pincode": "999999", "valid": true, "serviceable": false}
```

**pincode 12345** — `GET /v1/pincodes/12345`

```
< 200  (31 ms)  content-type=application/json
{"pincode": "12345", "valid": false, "serviceable": false}
```

**pincode abcdef** — `GET /v1/pincodes/abcdef`

```
< 404  (47 ms)  content-type=application/json
{"error": {"code": "NOT_FOUND", "message": "No such route"}}
```


### Re-attempt validation

**reattempt invalid: yesterday** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-20", "slot": "morning", "note": "probe"}
< 422  (31 ms)  content-type=application/json
{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}
```

**reattempt invalid: today+4** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-25", "slot": "morning", "note": "probe"}
< 422  (15 ms)  content-type=application/json
{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}
```

**reattempt invalid: next Sunday 2026-12-27** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-27", "slot": "morning", "note": "probe"}
< 422  (15 ms)  content-type=application/json
{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}
```

**reattempt invalid: invalid slot** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-24", "slot": "night", "note": "probe"}
< 422  (16 ms)  content-type=application/json
{"error": {"code": "BAD_SLOT", "message": "slot must be morning, afternoon or evening"}}
```

**reattempt invalid: bad date format** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "21-12-2026", "slot": "morning"}
< 422  (47 ms)  content-type=application/json
{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}
```

**reattempt invalid: missing date** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"slot": "morning"}
< 422  (31 ms)  content-type=application/json
{"error": {"code": "BAD_DATE", "message": "date must be between 2026-12-21 and 2026-12-24"}}
```

**reattempt: malformed JSON** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> "not json"
< 400  (32 ms)  content-type=application/json
{"error": {"code": "BAD_JSON", "message": "Body is not JSON"}}
```


### Re-attempt happy path + second reschedule

**reattempt valid without note (2026-12-24)** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-24", "slot": "evening"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVS2022811B", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "evening"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**second reattempt, different date (2026-12-21), no idem key** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-21", "slot": "morning", "note": "customer asked"}
< 200  (15 ms)  content-type=application/json
{"awb": "DLVS2022811B", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-21", "slot": "morning"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**third reattempt, identical body, no idem key (does TMS dedupe?)** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
> {"date": "2026-12-21", "slot": "morning", "note": "customer asked"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVS2022811B", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-21", "slot": "morning"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**shipment after reattempts** — `GET /v1/shipments/DLVS2022811B`

```
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS2022811B", "brand": "Wakefit", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": {"date": "2026-12-21", "slot": "morning"}, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:25.057Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}, {"at": "2026-12-21T15:18:47.661Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-24 evening"}, {"at": "2026-12-21T15:18:50.090Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-21 morning: customer asked"}, {"at": "2026-12-21T15:18:52.519Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-21 morning: customer asked"}]}
```

**NDR after reattempt (status?)** — `GET /v1/ndr` params=`{"awb": "DLVS2022811B"}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDRS896AF755", "awb": "DLVS2022811B", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:25.057Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "en"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}], "status": "closed"}], "page": 1, "per_page": 1, "total": 1, "next_page": null}
```

**closed list after writes** — `GET /v1/ndr` params=`{"status": "closed"}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDRS896AF755", "awb": "DLVS2022811B", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-21T15:17:25.057Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Asha Probe", "phone": "9167021521", "preferred_language": "en"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 50, "total": 1, "next_page": null}
```


### Idempotency replay

**idem: first call** — `POST /v1/shipments/DLVSFD8E5EF5/reattempt`

```
Idempotency-Key: probe-419eed2d-f1f7-450a-847f-3dfd651c3d49
> {"date": "2026-12-24", "slot": "afternoon", "note": "idem test"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**idem: replay same key + same body** — `POST /v1/shipments/DLVSFD8E5EF5/reattempt`

```
Idempotency-Key: probe-419eed2d-f1f7-450a-847f-3dfd651c3d49
> {"date": "2026-12-24", "slot": "afternoon", "note": "idem test"}
< 200  (32 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**idem: same key + DIFFERENT body** — `POST /v1/shipments/DLVSFD8E5EF5/reattempt`

```
Idempotency-Key: probe-419eed2d-f1f7-450a-847f-3dfd651c3d49
> {"date": "2026-12-24", "slot": "morning", "note": "idem test"}
< 200  (32 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**idem: same key, different AWB** — `POST /v1/shipments/DLVS2022811B/reattempt`

```
Idempotency-Key: probe-419eed2d-f1f7-450a-847f-3dfd651c3d49
> {"date": "2026-12-24", "slot": "afternoon", "note": "idem test"}
< 200  (15 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**idem: timeline after replays** — `GET /v1/shipments/DLVSFD8E5EF5`

```
< 200  (15 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "brand": "Wakefit", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:42.072Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_NOT_REACHABLE"}, {"at": "2026-12-21T15:19:02.266Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-24 afternoon: idem test"}]}
```

**idem: payment-mode first** — `POST /v1/shipments/DLVSFD8E5EF5/payment-mode`

```
Idempotency-Key: probe-584e300b-731b-42e9-a47d-6980dc7dde5f
> {"mode": "prepaid"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "PREPAID_PENDING", "payment_link": "https://pay.dellivery.example/DLVSFD8E5EF5", "opted_out": false}
```

**idem: payment-mode replay** — `POST /v1/shipments/DLVSFD8E5EF5/payment-mode`

```
Idempotency-Key: probe-584e300b-731b-42e9-a47d-6980dc7dde5f
> {"mode": "prepaid"}
< 200  (47 ms)  content-type=application/json
{"awb": "DLVSFD8E5EF5", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "afternoon"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "PREPAID_PENDING", "payment_link": "https://pay.dellivery.example/DLVSFD8E5EF5", "opted_out": false}
```


### Address update

**address: missing pincode** — `POST /v1/shipments/DLVS41AE3055/address`

```
> {"line1": "12, MG Road", "landmark": "Near Metro", "city": "Bengaluru"}
< 422  (15 ms)  content-type=application/json
{"error": {"code": "BAD_PINCODE", "message": "pincode must be 6 digits"}}
```

**address: bad pincode format** — `POST /v1/shipments/DLVS41AE3055/address`

```
> {"line1": "12, MG Road", "landmark": "Near Metro", "city": "Bengaluru", "pincode": "12345"}
< 422  (47 ms)  content-type=application/json
{"error": {"code": "BAD_PINCODE", "message": "pincode must be 6 digits"}}
```

**address: unknown pincode** — `POST /v1/shipments/DLVS41AE3055/address`

```
> {"line1": "12, MG Road", "landmark": "Near Metro", "city": "Nowhere", "pincode": "999999"}
< 422  (31 ms)  content-type=application/json
{"error": {"code": "NOT_SERVICEABLE", "message": "We do not deliver to this pincode"}}
```

**address: valid** — `POST /v1/shipments/DLVS41AE3055/address`

```
> {"line1": "12, MG Road", "landmark": "Near Metro", "city": "Bengaluru", "pincode": "560001"}
< 422  (31 ms)  content-type=application/json
{"error": {"code": "NOT_SERVICEABLE", "message": "We do not deliver to this pincode"}}
```

**shipment after address (needs reattempt?)** — `GET /v1/shipments/DLVS41AE3055`

```
< 200  (16 ms)  content-type=application/json
{"awb": "DLVS41AE3055", "brand": "Wakefit", "status": "NDR", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": null, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:27.488Z", "event": "DELIVERY_FAILED", "detail": "COD_NOT_READY"}]}
```

**reattempt after address update** — `POST /v1/shipments/DLVS41AE3055/reattempt`

```
> {"date": "2026-12-24", "slot": "morning", "note": "after address fix"}
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS41AE3055", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "morning"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**shipment after address + reattempt** — `GET /v1/shipments/DLVS41AE3055`

```
< 500  (31 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**shipment after address + reattempt** — `GET /v1/shipments/DLVS41AE3055` (attempt 2)

```
< 200  (16 ms)  content-type=application/json
{"awb": "DLVS41AE3055", "brand": "Wakefit", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": {"date": "2026-12-24", "slot": "morning"}, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:27.488Z", "event": "DELIVERY_FAILED", "detail": "COD_NOT_READY"}, {"at": "2026-12-21T15:19:31.422Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-24 morning: after address fix"}]}
```


### Payment mode

**payment-mode cod (invalid?)** — `POST /v1/shipments/DLVS934C662F/payment-mode`

```
> {"mode": "cod"}
< 422  (31 ms)  content-type=application/json
{"error": {"code": "BAD_MODE", "message": "Only prepaid is supported"}}
```

**payment-mode prepaid** — `POST /v1/shipments/DLVS934C662F/payment-mode`

```
> {"mode": "prepaid"}
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS934C662F", "status": "NDR", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "PREPAID_PENDING", "payment_link": "https://pay.dellivery.example/DLVS934C662F", "opted_out": false}
```

**payment-mode prepaid again (no idem key)** — `POST /v1/shipments/DLVS934C662F/payment-mode`

```
> {"mode": "prepaid"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVS934C662F", "status": "NDR", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "PREPAID_PENDING", "payment_link": "https://pay.dellivery.example/DLVS934C662F", "opted_out": false}
```

**shipment after payment-mode** — `GET /v1/shipments/DLVS934C662F`

```
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS934C662F", "brand": "Wakefit", "status": "NDR", "payment_mode": "PREPAID_PENDING", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": null, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:29.916Z", "event": "DELIVERY_FAILED", "detail": "CUSTOMER_REFUSED"}, {"at": "2026-12-21T15:19:41.152Z", "event": "PAYMENT_LINK_SENT", "detail": "https://pay.dellivery.example/DLVS934C662F"}, {"at": "2026-12-21T15:19:43.579Z", "event": "PAYMENT_LINK_SENT", "detail": "https://pay.dellivery.example/DLVS934C662F"}], "payment_link": "https://pay.dellivery.example/DLVS934C662F"}
```


### RTO

**rto without reason** — `POST /v1/shipments/DLVS3C43215C/rto`

```
> {}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVS3C43215C", "status": "RTO_CONFIRMED", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**rto with reason** — `POST /v1/shipments/DLVS3C43215C/rto`

```
> {"reason": "customer denied ordering"}
< 200  (15 ms)  content-type=application/json
{"awb": "DLVS3C43215C", "status": "RTO_CONFIRMED", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**rto again** — `POST /v1/shipments/DLVS3C43215C/rto`

```
> {"reason": "customer denied ordering"}
< 200  (32 ms)  content-type=application/json
{"awb": "DLVS3C43215C", "status": "RTO_CONFIRMED", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**reattempt after RTO** — `POST /v1/shipments/DLVS3C43215C/reattempt`

```
> {"date": "2026-12-24", "slot": "morning"}
< 200  (31 ms)  content-type=application/json
{"awb": "DLVS3C43215C", "status": "REATTEMPT_SCHEDULED", "next_attempt": {"date": "2026-12-24", "slot": "morning"}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": false}
```

**address after RTO** — `POST /v1/shipments/DLVS3C43215C/address`

```
> {"line1": "1 A St", "landmark": "x", "city": "Delhi", "pincode": "110001"}
< 422  (32 ms)  content-type=application/json
{"error": {"code": "NOT_SERVICEABLE", "message": "We do not deliver to this pincode"}}
```

**shipment after RTO** — `GET /v1/shipments/DLVS3C43215C`

```
< 200  (47 ms)  content-type=application/json
{"awb": "DLVS3C43215C", "brand": "Wakefit", "status": "REATTEMPT_SCHEDULED", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": {"date": "2026-12-24", "slot": "morning"}, "opted_out": false, "timeline": [{"at": "2026-12-21T15:17:32.346Z", "event": "DELIVERY_FAILED", "detail": "FUTURE_DELIVERY_REQUESTED"}, {"at": "2026-12-21T15:19:48.459Z", "event": "RTO_CONFIRMED", "detail": ""}, {"at": "2026-12-21T15:19:50.888Z", "event": "RTO_CONFIRMED", "detail": "customer denied ordering"}, {"at": "2026-12-21T15:19:53.316Z", "event": "RTO_CONFIRMED", "detail": "customer denied ordering"}, {"at": "2026-12-21T15:19:55.761Z", "event": "REATTEMPT_SCHEDULED", "detail": "2026-12-24 morning"}]}
```


### Opt-out

**opt-out** — `POST /v1/shipments/DLVSC2C366A9/opt-out`

```
> {}
< 200  (16 ms)  content-type=application/json
{"awb": "DLVSC2C366A9", "status": "NDR", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": true}
```

**opt-out again** — `POST /v1/shipments/DLVSC2C366A9/opt-out`

```
> {}
< 200  (32 ms)  content-type=application/json
{"awb": "DLVSC2C366A9", "status": "NDR", "next_attempt": null, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "payment_mode": "COD", "payment_link": null, "opted_out": true}
```

**reattempt after opt-out** — `POST /v1/shipments/DLVSC2C366A9/reattempt`

```
> {"date": "2026-12-24", "slot": "morning"}
< 409  (31 ms)  content-type=application/json
{"error": {"code": "OPTED_OUT", "message": "Customer opted out of messages"}}
```

**shipment after opt-out** — `GET /v1/shipments/DLVSC2C366A9`

```
< 200  (16 ms)  content-type=application/json
{"awb": "DLVSC2C366A9", "brand": "Wakefit", "status": "NDR", "payment_mode": "COD", "cod_amount": 399, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "next_attempt": null, "opted_out": true, "timeline": [{"at": "2026-12-21T15:17:34.774Z", "event": "DELIVERY_FAILED", "detail": "ADDRESS_ISSUE"}, {"at": "2026-12-21T15:20:03.062Z", "event": "CUSTOMER_OPTED_OUT", "detail": ""}, {"at": "2026-12-21T15:20:05.491Z", "event": "CUSTOMER_OPTED_OUT", "detail": ""}]}
```


### Writes on unknown AWB

**reattempt unknown awb** — `POST /v1/shipments/DLVNOPE000/reattempt`

```
> {"date": "2026-12-24", "slot": "morning"}
< 404  (31 ms)  content-type=application/json
{"error": {"code": "NOT_FOUND", "message": "No such shipment"}}
```


### Webhooks

**register webhook** — `POST /v1/webhooks`

```
> {"url": "https://example.invalid/tms-webhook"}
< 200  (47 ms)  content-type=application/json
{"url": "https://example.invalid/tms-webhook"}
```

**register invalid webhook** — `POST /v1/webhooks`

```
> {"url": "not-a-url"}
< 200  (31 ms)  content-type=application/json
{"url": "not-a-url"}
```

**register webhook without url** — `POST /v1/webhooks`

```
> {}
< 200  (31 ms)  content-type=application/json
{}
```

**list webhooks (undocumented)** — `GET /v1/webhooks`

```
< 404  (31 ms)  content-type=application/json
{"error": {"code": "NOT_FOUND", "message": "No such route"}}
```


### Rate limit burst (deliberate)

**burst 1** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 500  (31 ms)  content-type=application/json
{"error": {"code": "INTERNAL", "message": "Upstream timeout"}}
```

**burst 2** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 3** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 4** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 5** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (32 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 6** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 7** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (15 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 8** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 9** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (32 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 10** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 11** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 12** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (16 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 13** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (47 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 14** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (15 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 15** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (32 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 16** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (46 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 17** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (16 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 18** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 19** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (16 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 20** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 200  (31 ms)  content-type=application/json
{"data": [{"ndr_id": "NDR95B800001", "awb": "DLV95B8100000", "brand": "Wakefit", "reason_code": "CUSTOMER_NOT_REACHABLE", "courier_remark": "Phone switched off, no answer at door", "attempt_no": 2, "attempted_at": "2026-12-18T07:41:26.579Z", "payment_mode": "COD", "cod_amount": 399, "customer": {"name": "Kavya Sharma", "phone": "9167021521", "preferred_language": null}, "address": {"line1": "108, Civil Lines", "city": "Mumbai", "pincode": "400013"}, "items": [{"sku": "SKU8413", "name": "Kurta", "qty": 1}]}], "page": 1, "per_page": 1, "total": 2004, "next_page": 2}
```

**burst 21** — `GET /v1/ndr` params=`{"per_page": 1}`

```
< 429  (31 ms)  content-type=application/json retry-after=37
{"error": {"code": "RATE_LIMITED", "message": "Too many requests"}}
```
