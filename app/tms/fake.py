"""In-process fake of the Dellivery TMS, faithful to docs/tms_observed.md.

Used by the unit/chaos tests, the integration tests and the offline eval harness. Plug it
into a TmsClient with `httpx.MockTransport(fake.handler)`.

Fault injection (all seeded, all optional):
- `p_500`: return 500 INTERNAL *without* applying the request;
- `p_429`: return 429 + Retry-After;
- `p_lost`: APPLY a write, then lose the response (500 or a read timeout), the case the
  graders' TMS produces;
- `honour_idempotency`: replay the stored response for a reused Idempotency-Key (the real
  TMS does; switch it off to prove the client is safe even without it).
"""

from __future__ import annotations

import datetime as dt
import json
import random
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

import httpx

from app import clock

SLOTS = ("morning", "afternoon", "evening")
NOT_SERVICEABLE = {"110001", "560001", "600001", "744101", "194101", "799001", "000000", "999999"}


@dataclass
class FakeShipment:
    awb: str
    ndr_id: str
    brand: str
    reason_code: str
    courier_remark: str
    cod_amount: int
    customer: dict[str, Any]
    address: dict[str, Any]
    items: list[dict[str, Any]]
    attempt_no: int = 1
    attempted_at: str = ""
    status: str = "NDR"
    payment_mode: str = "COD"
    payment_link: str | None = None
    next_attempt: dict[str, str] | None = None
    opted_out: bool = False
    closed: bool = False
    timeline: list[dict[str, str]] = field(default_factory=list)

    def ndr(self) -> dict[str, Any]:
        return {
            "ndr_id": self.ndr_id,
            "awb": self.awb,
            "brand": self.brand,
            "reason_code": self.reason_code,
            "courier_remark": self.courier_remark,
            "attempt_no": self.attempt_no,
            "attempted_at": self.attempted_at,
            "payment_mode": "COD",
            "cod_amount": self.cod_amount,
            "customer": dict(self.customer),
            "address": {k: v for k, v in self.address.items() if k != "landmark"},
            "items": list(self.items),
        }

    def summary(self) -> dict[str, Any]:
        return {
            "awb": self.awb,
            "status": self.status,
            "next_attempt": self.next_attempt,
            "address": dict(self.address),
            "payment_mode": self.payment_mode,
            "payment_link": self.payment_link,
            "opted_out": self.opted_out,
        }

    def full(self) -> dict[str, Any]:
        body = {
            "awb": self.awb,
            "brand": self.brand,
            "status": self.status,
            "payment_mode": self.payment_mode,
            "cod_amount": self.cod_amount,
            "address": dict(self.address),
            "next_attempt": self.next_attempt,
            "opted_out": self.opted_out,
            "timeline": [dict(t) for t in self.timeline],
        }
        if self.payment_link:
            body["payment_link"] = self.payment_link
        return body


class FakeTMS:
    def __init__(
        self,
        *,
        seed: int = 0,
        p_500: float = 0.0,
        p_429: float = 0.0,
        p_lost: float = 0.0,
        lost_as_timeout: float = 0.5,
        honour_idempotency: bool = True,
        faults_on_reads: bool = True,
        retry_after_s: int = 3,
        api_keys: set[str] | None = None,
    ) -> None:
        self.rng = random.Random(seed)
        self.p_500, self.p_429, self.p_lost = p_500, p_429, p_lost
        self.lost_as_timeout = lost_as_timeout
        self.honour_idempotency = honour_idempotency
        self.faults_on_reads = faults_on_reads
        self.retry_after_s = retry_after_s
        self.api_keys: set[str] = set(api_keys or {"test-key"})
        self.shipments: dict[str, FakeShipment] = {}
        self.order: list[str] = []
        self.idem: dict[str, tuple[int, dict[str, Any]]] = {}
        self.webhooks: list[str] = []
        self.applied: Counter[tuple[str, str]] = Counter()  # (awb, action) -> times applied
        self.requests: list[tuple[str, str]] = []
        self.faults: Counter[str] = Counter()

    # ------------------------------------------------------------------ seeding

    def add_shipment(
        self,
        *,
        awb: str | None = None,
        reason_code: str = "CUSTOMER_NOT_REACHABLE",
        courier_remark: str = "Phone switched off, no answer at door",
        brand: str = "Wakefit",
        cod_amount: int = 399,
        customer_name: str = "Kavya Sharma",
        phone: str = "9167021521",
        preferred_language: str | None = None,
        line1: str = "108, Civil Lines",
        city: str = "Mumbai",
        pincode: str = "400013",
        item: str = "Kurta",
    ) -> FakeShipment:
        awb = awb or f"DLVF{uuid.uuid4().hex[:8].upper()}"
        shp = FakeShipment(
            awb=awb,
            ndr_id=f"NDRF{uuid.uuid4().hex[:8].upper()}",
            brand=brand,
            reason_code=reason_code,
            courier_remark=courier_remark,
            cod_amount=cod_amount,
            customer={"name": customer_name, "phone": phone, "preferred_language": preferred_language},
            address={"line1": line1, "city": city, "pincode": pincode},
            items=[{"sku": "SKU0001", "name": item, "qty": 1}],
            attempt_no=1,
            attempted_at=clock.now().isoformat().replace("+00:00", "Z"),
            timeline=[{"at": _ts(), "event": "DELIVERY_FAILED", "detail": reason_code}],
        )
        self.shipments[awb] = shp
        self.order.append(awb)
        return shp

    def seed_from_events(self, events: list[dict[str, Any]]) -> None:
        for e in events:
            c, a = e["customer"], e["address"]
            shp = self.add_shipment(
                awb=e["awb"],
                reason_code=e["reason_code"],
                courier_remark=e["courier_remark"],
                brand=e["brand"],
                cod_amount=e["cod_amount"],
                customer_name=c["name"],
                phone=c["phone"],
                preferred_language=c.get("preferred_language"),
                line1=a["line1"],
                city=a["city"],
                pincode=a["pincode"],
                item=(e.get("items") or [{"name": "item"}])[0]["name"],
            )
            shp.ndr_id = e["ndr_id"]
            shp.attempt_no = e.get("attempt_no", 1)

    def count(self, awb: str, event: str) -> int:
        return sum(1 for t in self.shipments[awb].timeline if t["event"] == event)

    # ------------------------------------------------------------------ transport

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handler)

    async def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        method = request.method
        self.requests.append((method, path))
        if path == "/v1/sandbox/tenants" and method == "POST":
            key = f"tms_{uuid.uuid4().hex}"
            self.api_keys.add(key)
            return _json(
                201,
                {"tenant_id": f"t{uuid.uuid4().hex[:8]}", "api_key": key, "ndr_events": len(self.shipments)},
            )
        auth = request.headers.get("Authorization", "")
        if not auth.startswith("Bearer ") or auth[7:] not in self.api_keys:
            return _err(401, "UNAUTHORIZED", "Missing or invalid API key")

        is_write = method == "POST"
        if is_write or self.faults_on_reads:
            roll = self.rng.random()
            if roll < self.p_429:
                self.faults["429"] += 1
                return httpx.Response(
                    429,
                    json={"error": {"code": "RATE_LIMITED", "message": "Too many requests"}},
                    headers={"Retry-After": str(self.retry_after_s)},
                )
            if roll < self.p_429 + self.p_500:
                self.faults["500"] += 1
                return _err(500, "INTERNAL", "Upstream timeout")

        key = request.headers.get("Idempotency-Key")
        if is_write and key and self.honour_idempotency and key in self.idem:
            status, body = self.idem[key]
            return _json(status, body)

        resp = self._route(method, path, request)

        if is_write and key and self.honour_idempotency and 200 <= resp.status_code < 300:
            self.idem[key] = (resp.status_code, json.loads(resp.content))
        if is_write and 200 <= resp.status_code < 300 and self.p_lost and self.rng.random() < self.p_lost:
            self.faults["lost"] += 1
            if self.rng.random() < self.lost_as_timeout:
                raise httpx.ReadTimeout("response lost after the write was applied", request=request)
            return _err(500, "INTERNAL", "Upstream timeout")
        return resp

    # ------------------------------------------------------------------ routes

    def _route(self, method: str, path: str, request: httpx.Request) -> httpx.Response:
        if method == "GET" and path == "/v1/ndr":
            return self._list(request)
        if method == "POST" and path == "/v1/webhooks":
            body = _body(request)
            if isinstance(body, dict) and "url" in body:
                self.webhooks.append(str(body["url"]))
            return _json(200, body if isinstance(body, dict) else {})
        if method == "POST" and path == "/v1/sandbox/ndr":
            body = _body(request) or {}
            shp = self.add_shipment(
                reason_code=body.get("reason_code", "CUSTOMER_NOT_REACHABLE"),
                preferred_language=body.get("language"),
                customer_name=body.get("customer_name", "Kavya Sharma"),
            )
            return _json(201, shp.ndr())
        m = re.fullmatch(r"/v1/pincodes/([^/]+)", path)
        if m and method == "GET":
            pin = m.group(1)
            if not pin.isdigit():
                return _err(404, "NOT_FOUND", "No such route")
            valid = len(pin) == 6
            return _json(
                200, {"pincode": pin, "valid": valid, "serviceable": valid and pin not in NOT_SERVICEABLE}
            )
        m = re.fullmatch(r"/v1/shipments/([^/]+)(?:/([a-z-]+))?", path)
        if not m:
            return _err(404, "NOT_FOUND", "No such route")
        awb, action = m.group(1), m.group(2)
        found = self.shipments.get(awb)
        if found is None:
            return _err(404, "NOT_FOUND", "No such shipment")
        shp = found
        if method == "GET" and action is None:
            return _json(200, shp.full())
        if method != "POST" or action is None:
            return _err(404, "NOT_FOUND", "No such route")
        try:
            body = json.loads(request.content or b"{}")
        except ValueError:
            return _err(400, "BAD_JSON", "Body is not JSON")
        handler = {
            "reattempt": self._reattempt,
            "address": self._address,
            "payment-mode": self._payment,
            "rto": self._rto,
            "opt-out": self._optout,
        }.get(action)
        if handler is None:
            return _err(404, "NOT_FOUND", "No such route")
        return handler(shp, body if isinstance(body, dict) else {})

    def _list(self, request: httpx.Request) -> httpx.Response:
        q = request.url.params
        status = q.get("status", "open")
        try:
            per_page = max(1, min(50, int(q.get("per_page", "50"))))
            page = max(1, int(q.get("page", "1")))
        except ValueError:
            per_page, page = 50, 1
        items = [self.shipments[a] for a in self.order]
        if status in ("open", "closed"):
            items = [s for s in items if s.closed == (status == "closed")]
        else:
            items = []
        awb = q.get("awb")
        if awb is not None:
            items = [s for s in items if s.awb == awb]
            per_page = 1 if items else per_page
        total = len(items)
        chunk = items[(page - 1) * per_page : page * per_page]
        nxt = page + 1 if page * per_page < total else None
        return _json(
            200,
            {
                "data": [s.ndr() for s in chunk],
                "page": page,
                "per_page": per_page,
                "total": total,
                "next_page": nxt,
            },
        )

    def _reattempt(self, shp: FakeShipment, body: dict[str, Any]) -> httpx.Response:
        if shp.opted_out:
            return _err(409, "OPTED_OUT", "Customer opted out of messages")
        today = clock.today_ist()
        last = today + dt.timedelta(days=3)
        window_msg = f"date must be between {today.isoformat()} and {last.isoformat()}"
        try:
            date = dt.date.fromisoformat(str(body.get("date", "")))
        except ValueError:
            return _err(422, "BAD_DATE", window_msg)
        if not (today <= date <= last) or date.weekday() == 6:
            return _err(422, "BAD_DATE", window_msg)
        if body.get("slot") not in SLOTS:
            return _err(422, "BAD_SLOT", "slot must be morning, afternoon or evening")
        shp.status = "REATTEMPT_SCHEDULED"
        shp.next_attempt = {"date": date.isoformat(), "slot": str(body["slot"])}
        shp.closed = True
        note = body.get("note")
        detail = f"{date.isoformat()} {body['slot']}" + (f": {note}" if note else "")
        return self._apply(shp, "reattempt", "REATTEMPT_SCHEDULED", detail)

    def _address(self, shp: FakeShipment, body: dict[str, Any]) -> httpx.Response:
        pin = str(body.get("pincode", ""))
        if not re.fullmatch(r"\d{6}", pin):
            return _err(422, "BAD_PINCODE", "pincode must be 6 digits")
        if pin in NOT_SERVICEABLE:
            return _err(422, "NOT_SERVICEABLE", "We do not deliver to this pincode")
        shp.address = {
            "line1": body.get("line1"),
            "landmark": body.get("landmark"),
            "city": body.get("city"),
            "pincode": pin,
        }
        return self._apply(shp, "address", "ADDRESS_UPDATED", f"{body.get('line1')}, {pin}")

    def _payment(self, shp: FakeShipment, body: dict[str, Any]) -> httpx.Response:
        if body.get("mode") != "prepaid":
            return _err(422, "BAD_MODE", "Only prepaid is supported")
        shp.payment_mode = "PREPAID_PENDING"
        shp.payment_link = f"https://pay.dellivery.example/{shp.awb}"
        return self._apply(shp, "payment_mode", "PAYMENT_LINK_SENT", shp.payment_link)

    def _rto(self, shp: FakeShipment, body: dict[str, Any]) -> httpx.Response:
        shp.status = "RTO_CONFIRMED"
        shp.next_attempt = None
        shp.closed = True
        return self._apply(shp, "rto", "RTO_CONFIRMED", str(body.get("reason", "")))

    def _optout(self, shp: FakeShipment, body: dict[str, Any]) -> httpx.Response:
        shp.opted_out = True
        return self._apply(shp, "opt_out", "CUSTOMER_OPTED_OUT", "")

    def _apply(self, shp: FakeShipment, action: str, event: str, detail: str) -> httpx.Response:
        shp.timeline.append({"at": _ts(), "event": event, "detail": detail})
        self.applied[(shp.awb, action)] += 1
        return _json(200, shp.summary())


def _ts() -> str:
    return clock.now().isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _json(status: int, body: Any) -> httpx.Response:
    return httpx.Response(status, json=body)


def _err(status: int, code: str, message: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": code, "message": message}})


def _body(request: httpx.Request) -> Any:
    try:
        return json.loads(request.content or b"{}")
    except ValueError:
        return None
