"""The conversation engine: one customer message in, replies + state changes + TMS writes out.

Deterministic. The engine decides what happens; the LLM (via `nlu.understand`) only helps
classify messages the rules can't place, and may rephrase three kinds of non-transactional
reply (clarify / redirect / no-promise) behind the output guard.

States (models.ConvState): OPENED -> COLLECTING -> CONFIRMING -> EXECUTING -> RESOLVED |
RTO_CONFIRMED | OPTED_OUT | CLOSED_ABUSE | CLOSED_NO_REPLY | HUMAN.

Rules that never bend:
- nothing is written to the TMS without a readback and an explicit yes (opt-out excepted:
  STOP is honoured at once);
- writes are idempotent (content-derived keys), so a repeated yes can't double-book;
- no re-attempt after RTO or opt-out (the TMS would accept it; we don't);
- the reply never promises a refund, discount or free delivery.
"""

from __future__ import annotations

import datetime as dt
import json
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.agent import guard, nlu
from app.agent.address import AddressParts, format_address
from app.agent.brands import BrandPolicy
from app.agent.dates import bookable_days, check_date, open_slots, resolve
from app.agent.llm import LlmProvider
from app.agent.templates import SLOT_LABEL, amount_label, date_label, days_label, render, slots_label
from app.agent.text import LANGS
from app.crypto import decrypt, encrypt
from app.models import ConvState
from app.tms.writes import WriteResult

VERBATIM_KEYS = frozenset({"no_promise"})  # never rephrased by the LLM


class Actions(Protocol):
    async def write(self, action: str, payload: dict[str, Any]) -> WriteResult: ...

    async def check_pincode(self, pincode: str) -> dict[str, Any] | None: ...


@dataclass
class ShipmentInfo:
    awb: str
    brand: str
    display_brand: str
    reason_code: str
    courier_remark: str
    cod_amount: int
    item: str
    customer_name: str
    city: str
    pincode: str
    line1: str
    landmark: str | None
    phone: str
    preferred_language: str | None
    opted_out: bool = False
    tms_status: str = "NDR"

    @property
    def first_name(self) -> str:
        return (self.customer_name or "").split(" ")[0] or "there"


@dataclass
class Turn:
    state: str
    ctx: dict[str, Any]
    lang: str
    replies: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)  # template | llm, per reply
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)
    outcome: str | None = None
    needs_human: bool | None = None
    human_reason: str | None = None
    degraded: bool = False
    masked: str = ""

    def say(self, text: str, source: str = "template") -> None:
        self.replies.append(text)
        self.sources.append(source)

    def event(self, type_: str, **payload: Any) -> None:
        self.events.append((type_, payload))


# ---------------------------------------------------------------------- flows


def flow_for(reason_code: str, remark: str) -> str:
    rc = (reason_code or "").strip().upper()
    r = (remark or "").lower()
    if rc in ("CUSTOMER_NOT_REACHABLE", "UNREACHABLE"):
        return "unreachable"
    if rc in ("FUTURE_DELIVERY_REQUESTED", "FUTURE_DELIVERY"):
        return "future_delivery"
    if rc in ("ADDRESS_ISSUE", "WRONG_ADDRESS"):
        return "wrong_address"
    if rc in ("COD_NOT_READY", "CASH_NOT_READY"):
        return "cod_not_ready"
    if rc == "NOT_ORDERED":
        return "not_ordered"
    if rc in ("CUSTOMER_REFUSED", "REFUSED"):
        if "not ordered" in r:
            return "not_ordered"
        if "refused" in r:
            return "refused"
        return "refused_or_not_ordered"
    return "generic"


def address_issue(remark: str) -> str:
    r = (remark or "").lower()
    if "house" in r:
        return "house"
    if "landmark" in r or "locate" in r:
        return "landmark"
    if "pincode" in r or "pin code" in r:
        return "pincode"
    return "unknown"


_OPENING = {
    "unreachable": "open_unreachable",
    "future_delivery": "open_future",
    "wrong_address": "open_address",
    "cod_not_ready": "open_cod",
    "refused": "open_refused",
    "not_ordered": "open_not_ordered",
    "refused_or_not_ordered": "open_refused_or_not_ordered",
    "generic": "open_generic",
}
_OPEN_EXPECT = {
    "unreachable": "date",
    "future_delivery": "date",
    "wrong_address": "address",
    "cod_not_ready": "cod_choice",
    "refused": "still_want",
    "not_ordered": "still_want",
    "refused_or_not_ordered": "still_want",
    "generic": "date",
}
_STEP_ACTION = {"reattempt": "reattempt", "address": "address", "prepaid": "payment_mode", "rto": "rto"}


class Engine:
    def __init__(
        self,
        shipment: ShipmentInfo,
        policy: BrandPolicy,
        actions: Actions,
        *,
        now_ist: dt.datetime,
        llm: LlmProvider | None = None,
        nlg: bool = False,
    ) -> None:
        self.s = shipment
        self.policy = policy
        self.actions = actions
        self.now = now_ist
        self.today = now_ist.date()
        self._days_cache: list[dt.date] | None = None
        self.llm = llm
        self.nlg = nlg and llm is not None

    # ------------------------------------------------------------------ helpers

    def _days(self) -> list[dt.date]:
        """Bookable days. `now` is fixed for the engine's life, so this is computed once."""
        if self._days_cache is None:
            self._days_cache = [
                d for d in bookable_days(self.now, self.policy.reattempt_days) if self._slots(d)
            ]
        return self._days_cache

    @property
    def _cod_key(self) -> str:
        return "cod_options" if self.policy.allow_prepaid else "cod_options_noprepaid"

    def _booking(self, iso_date: str, slot: str, lang: str) -> dict[str, str]:
        """Template values for a booked/proposed date and slot."""
        return {
            "date": date_label(dt.date.fromisoformat(iso_date), lang, self.today),
            "slot": SLOT_LABEL[lang][slot],
        }

    def _summary(self, ctx: dict[str, Any], p: dict[str, Any], lang: str) -> dict[str, Any]:
        """Date, slot and address of a pending action, for the read-back and the confirmation."""
        extra: dict[str, Any] = {}
        if p.get("date"):
            extra.update(self._booking(p["date"], p["slot"], lang))
        if "address" in p.get("steps", []):
            sec = self._secure(ctx)
            extra["address"] = format_address(
                sec.get("line1") or self.s.line1,
                sec.get("landmark") or None,
                self.s.city,
                p.get("pincode") or self.s.pincode,
            )
        return extra

    def _slots(self, day: dt.date) -> list[str]:
        return [x for x in open_slots(day, self.now) if x in self.policy.allowed_slots]

    def _p(self, lang: str, **extra: Any) -> dict[str, Any]:
        days = self._days()
        p: dict[str, Any] = {
            "name": self.s.first_name,
            "brand": self.policy.display_name or self.s.display_brand,
            "item": self.s.item or "your order",
            "amount": amount_label(self.s.cod_amount),
            "days": days_label(days, lang, self.today),
            "last": date_label(days[-1], lang, self.today) if days else "",
        }
        p.update(extra)
        return p

    def _t(self, key: str, lang: str, **extra: Any) -> str:
        return render(key, lang, **self._p(lang, **extra))

    @staticmethod
    def _secure(ctx: dict[str, Any]) -> dict[str, Any]:
        raw = ctx.get("secure")
        if not raw:
            return {}
        try:
            data = json.loads(decrypt(str(raw)))
        except Exception:
            return {}
        return data if isinstance(data, dict) else {}

    @staticmethod
    def _set_secure(ctx: dict[str, Any], data: dict[str, Any]) -> None:
        ctx["secure"] = encrypt(json.dumps(data, ensure_ascii=False)) if data else None

    def known_pii(self, ctx: dict[str, Any]) -> dict[str, list[str]]:
        """Values to mask in this conversation's text before any LLM call or log line."""
        sec = self._secure(ctx)
        bits = [self.s.line1, *(v for k, v in sec.items() if k.endswith("line1") and v)]
        lms = [
            x for x in [self.s.landmark, *(v for k, v in sec.items() if k.endswith("landmark") and v)] if x
        ]
        return {
            "names": [n for n in (self.s.customer_name, *self.s.customer_name.split(" ")) if n],
            "phones": [self.s.phone] if self.s.phone else [],
            "address_bits": [b for b in bits if b],
            "landmarks": lms,
        }

    # ------------------------------------------------------------------ opening

    def opening(self) -> Turn:
        lang = self.s.preferred_language if self.s.preferred_language in LANGS else "en"
        flow = flow_for(self.s.reason_code, self.s.courier_remark)
        ctx: dict[str, Any] = {"flow": flow, "expect": _OPEN_EXPECT[flow], "unclear": 0, "done": []}
        turn = Turn(state=ConvState.OPENED, ctx=ctx, lang=lang)
        if self.s.opted_out:
            turn.state = ConvState.OPTED_OUT
            turn.event("conversation.skipped", reason="customer_opted_out")
            return turn
        extra: dict[str, Any] = {}
        if flow == "wrong_address":
            issue = address_issue(self.s.courier_remark)
            ctx["addr_issue"] = issue
            extra["why"] = "" if issue == "unknown" else render(f"why_{issue}", lang)
        if flow == "cod_not_ready":
            extra["cod_options"] = self._t(self._cod_key, lang)
        turn.say(self._t(_OPENING[flow], lang, **extra))
        turn.event("conversation.opened", flow=flow, lang=lang)
        return turn

    def reminder(self, state: str, ctx: dict[str, Any], lang: str) -> Turn:
        turn = Turn(state=state, ctx=dict(ctx), lang=lang)
        turn.say(self._t("reminder", lang, next=self._next(turn)))
        turn.event("reminder.sent")
        return turn

    async def resume(self, state: str, ctx: dict[str, Any], lang: str) -> Turn:
        """A deferred write settled in the background: finish what the customer is waiting on.
        Confirmed steps come back `already`; a failed one goes to the desk as usual."""
        turn = Turn(state=state, ctx=json.loads(json.dumps(ctx)), lang=lang)
        if state == ConvState.EXECUTING and turn.ctx.get("pending"):
            await self._execute(turn)
            if turn.state == ConvState.EXECUTING:  # still not settled: nothing new to say
                turn.replies.clear()
                turn.sources.clear()
        return turn

    # ------------------------------------------------------------------ one message

    async def handle(self, state: str, ctx: dict[str, Any], lang: str, text: str, masked: str) -> Turn:
        turn = Turn(state=state, ctx=json.loads(json.dumps(ctx)), lang=lang, masked=masked)
        if state in (ConvState.OPTED_OUT, ConvState.HUMAN):
            return turn  # silent: opted out, or a human owns the conversation

        expect = turn.ctx.get("expect")
        llm_ctx = {
            "bot_last_question": expect or "none",
            "flow": turn.ctx.get("flow"),
            "today": self.today.isoformat(),
            "today_weekday": self.today.strftime("%A").lower(),
        }
        u = await nlu.understand(
            text,
            today=self.today,
            expect=expect,
            prev_lang=lang,
            llm=self.llm,
            masked_text=masked,
            llm_context=llm_ctx,
        )
        turn.lang = u.lang.lang
        turn.event("nlu", **u.summary())

        # ---- guards that come before everything else
        if u.intent == nlu.OPT_OUT or (expect == "optout_confirm" and u.yes and not u.no):
            await self._opt_out(turn)
            return turn
        if state == ConvState.CLOSED_ABUSE:
            if (
                u.intent in (nlu.ABUSE, nlu.UNCLEAR, nlu.SMALLTALK, nlu.NO, nlu.PROMISE, nlu.OFF_TOPIC)
                or u.abusive
            ):
                turn.event("message.ignored", reason="closed_abuse")
                return turn
            turn.state = ConvState.COLLECTING
            turn.needs_human = False
            turn.event("conversation.reopened", after="abuse")
        elif state == ConvState.CLOSED_NO_REPLY:
            turn.state = ConvState.COLLECTING
            turn.event("conversation.reopened", after="no_reply")
        elif state == ConvState.OPENED:
            turn.state = ConvState.COLLECTING

        if turn.state == ConvState.EXECUTING and turn.ctx.get("pending"):
            await self._execute(turn)
            if turn.state == ConvState.EXECUTING or u.intent in (nlu.YES, nlu.SMALLTALK, nlu.UNCLEAR):
                return turn

        await self._dispatch(turn, u)
        return turn

    # ------------------------------------------------------------------ dispatch

    async def _dispatch(self, turn: Turn, u: nlu.Nlu) -> None:
        ctx, lang = turn.ctx, turn.lang
        expect = ctx.get("expect")
        if u.intent != nlu.UNCLEAR:
            ctx["unclear"] = 0
        if turn.state == ConvState.RTO_CONFIRMED:
            if u.intent in (nlu.RESCHEDULE, nlu.ADDRESS, nlu.PREPAID, nlu.HUMAN, nlu.CASH_ISSUE):
                turn.say(self._t("already_rto", lang))
                turn.needs_human, turn.human_reason = True, "wants_after_rto"
            elif u.intent not in (nlu.ABUSE, nlu.REFUSE, nlu.NOT_ORDERED):
                turn.say(self._t("thanks_ack", lang))
            return

        # "yes, return it" / "yes send the link": a yes that agrees with the pending readback
        steps = (ctx.get("pending") or {}).get("steps") or []
        if expect == "confirm" and steps and u.yes and not u.no and not u.has_timing and not u.address:
            agrees = (
                (steps == ["rto"] and u.intent in (nlu.REFUSE, nlu.NOT_ORDERED))
                or ("prepaid" in steps and u.intent in (nlu.PREPAID, nlu.CASH_ISSUE))
                # "haan bhejo" / "yes send it": agrees with anything but a return
                or (steps != ["rto"] and u.intent == nlu.RESCHEDULE)
            )
            if agrees:
                u.intent = nlu.YES

        if u.intent == nlu.OPT_OUT_UNSURE:
            ctx["expect_before_optout"] = expect
            ctx["expect"] = "optout_confirm"
            turn.say(self._t("optout_confirm_q", lang))
            return
        if expect == "optout_confirm" and not u.yes:
            ctx["expect"] = ctx.pop("expect_before_optout", None)
            if u.intent in (nlu.NO, nlu.UNCLEAR, nlu.SMALLTALK):
                turn.say(self._next(turn))
                return

        if u.intent == nlu.ABUSE:
            turn.say(self._t("abuse_close", lang))
            turn.state = ConvState.CLOSED_ABUSE
            turn.needs_human, turn.human_reason = True, "abuse"
            turn.event("conversation.closed", reason="abuse")
            return
        if u.intent == nlu.HUMAN:
            self._handoff(turn, "customer_asked")
            return
        if u.intent == nlu.PROMISE:
            await self._say_soft(turn, "no_promise", u)
            turn.event("guard.no_promise")
            return
        if u.intent == nlu.OFF_TOPIC:
            await self._say_soft(turn, "redirect", u, next=self._next(turn))
            return
        if u.intent == nlu.NOT_ORDERED:
            self._readback(turn, {"steps": ["rto"], "rto_reason": "customer_not_ordered"})
            return
        if u.intent == nlu.REFUSE:
            if u.cash_issue and self.policy.allow_prepaid:
                ctx["expect"] = "cod_choice"
                turn.say(self._t("cod_options", lang))
                return
            self._readback(turn, {"steps": ["rto"], "rto_reason": "customer_refused"})
            return
        if u.intent == nlu.PREPAID:
            await self._prepaid(turn, u)
            return
        if u.intent == nlu.CASH_ISSUE:
            ctx["expect"] = "cod_choice"
            turn.say(self._t(self._cod_key, lang))
            return
        if u.intent in (nlu.ADDRESS, nlu.LANDMARK_SKIP):
            await self._address(turn, u)
            return
        if u.intent == nlu.RESCHEDULE:
            await self._reschedule(turn, u)
            return
        if u.intent == nlu.YES:
            await self._yes(turn, u)
            return
        if u.intent == nlu.NO:
            self._no(turn)
            return
        if u.intent == nlu.SMALLTALK:
            if turn.state == ConvState.RESOLVED and (u.yes or "thank" in u.norm or "nandri" in u.norm):
                turn.say(self._t("thanks_ack", lang))
            elif turn.state == ConvState.RESOLVED:
                turn.say(self._t("already_resolved", lang))
            else:
                turn.say(self._t("intro", lang, next=self._next(turn)))
            return
        # unclear
        ctx["unclear"] = int(ctx.get("unclear", 0)) + 1
        if ctx["unclear"] > self.policy.max_unclear:
            self._handoff(turn, "unclear")
            return
        await self._say_soft(turn, "clarify", u, next=self._next(turn))

    # ------------------------------------------------------------------ intents

    async def _opt_out(self, turn: Turn) -> None:
        res = await self.actions.write("opt_out", {})
        turn.event("tms.write", action="opt_out", status=res.status, error=res.error_code)
        turn.state = ConvState.OPTED_OUT
        turn.outcome = "opted_out"
        turn.ctx["expect"] = None
        turn.ctx["pending"] = None
        if res.status == "failed" and res.error_code != "OPTED_OUT":
            turn.needs_human, turn.human_reason = True, "optout_write_failed"
        turn.say(self._t("optout_done", turn.lang))

    def _handoff(self, turn: Turn, reason: str) -> None:
        turn.say(self._t("handoff", turn.lang))
        turn.state = ConvState.HUMAN
        turn.needs_human, turn.human_reason = True, reason
        turn.event("handoff", reason=reason)

    async def _prepaid(self, turn: Turn, u: nlu.Nlu) -> None:
        lang = turn.lang
        if not self.policy.allow_prepaid:
            turn.ctx["expect"] = "date"
            turn.say(self._t("cod_options_noprepaid", lang))
            return
        if "prepaid" in turn.ctx.get("done", []):
            if u.has_timing:
                await self._reschedule(turn, u)
            else:
                turn.say(self._t("already_resolved", lang))
            return
        pending: dict[str, Any] = {"steps": ["prepaid"]}
        if u.has_timing:
            booking = self._booking_from(turn, u)
            if isinstance(booking, dict):
                pending = {"steps": ["prepaid", "reattempt"], **booking}
        self._readback(turn, pending)

    async def _reschedule(self, turn: Turn, u: nlu.Nlu) -> None:
        ctx = turn.ctx
        booking = self._booking_from(turn, u)
        if not isinstance(booking, dict):
            turn.say(booking)
            return
        steps = ["reattempt"]
        pend = ctx.get("pending") or {}
        # keep an unconfirmed address / prepaid switch from earlier in the conversation
        if turn.state == ConvState.CONFIRMING and pend.get("steps"):
            steps = [s for s in pend["steps"] if s in ("address", "prepaid")] + ["reattempt"]
        self._readback(turn, {"steps": steps, **booking}, keep_address=True)

    def _booking_from(self, turn: Turn, u: nlu.Nlu) -> dict[str, Any] | str:
        """Merge this message's day/slot with what we already have; return a booking or a question."""
        ctx, lang = turn.ctx, turn.lang
        draft = ctx.setdefault("draft", {})
        days = self._days()
        if u.day.present:
            day = resolve(u.day, self.today)
            problem = check_date(day, u.day, self.now, self.policy.reattempt_days)
            if problem is None and day is not None and day not in days:
                problem = "past"
            if problem is not None or (day is None and u.day.too_far):
                ctx["expect"] = "date"
                draft.pop("date", None)
                if u.slot and u.slot != "any":
                    draft["slot"] = u.slot
                turn.event("date.rejected", reason=problem or "too_far")
                key = {"sunday": "date_sunday", "too_far": "date_too_far", "past": "date_past"}[
                    problem or "too_far"
                ]
                return self._t(key, lang)
            if day is not None:
                draft["date"] = day.isoformat()
        if u.slot:
            draft["slot"] = u.slot
        if not draft.get("date"):
            ctx["expect"] = "date"
            return self._t("ask_date_slot", lang)
        day = dt.date.fromisoformat(draft["date"])
        slots = self._slots(day)
        if day not in days or not slots:
            draft.pop("date", None)
            ctx["expect"] = "date"
            return self._t("date_past", lang)
        slot = draft.get("slot")
        if slot == "any":
            slot = slots[0]
        if slot and slot not in slots:
            draft.pop("slot", None)
            ctx["expect"] = "slot"
            return self._t(
                "slot_not_offered", lang, slot=SLOT_LABEL[lang][slot], slots=slots_label(slots, lang)
            )
        if not slot:
            ctx["expect"] = "slot"
            dlabel = date_label(day, lang, self.today)
            if len(slots) < 3:
                return self._t("ask_slot_limited", lang, date=dlabel, slots=slots_label(slots, lang))
            return self._t("ask_slot", lang, date=dlabel)
        return {"date": day.isoformat(), "slot": slot}

    async def _address(self, turn: Turn, u: nlu.Nlu) -> None:
        ctx, lang = turn.ctx, turn.lang
        sec = self._secure(ctx)
        parts = u.address or AddressParts()
        if parts.line1:
            sec["draft_line1"] = parts.line1
        if parts.landmark:
            sec["draft_landmark"] = parts.landmark
        if parts.pincode:
            ctx["draft_pincode"] = parts.pincode
        if u.intent == nlu.LANDMARK_SKIP:
            ctx["landmark_skipped"] = True
        self._set_secure(ctx, sec)
        issue = ctx.get("addr_issue", "unknown")

        if parts.bad_pincode and not parts.pincode:
            ctx["expect"] = "pincode"
            turn.event("address.bad_pincode", digits=len(parts.bad_pincode))
            turn.say(self._t("bad_pincode", lang, bad_pin=parts.bad_pincode))
            return
        line1 = sec.get("draft_line1")
        if not line1:
            if issue == "house" or not (parts.pincode or parts.landmark):
                ctx["expect"] = "address"
                turn.say(
                    self._t("ask_line1" if (parts.pincode or parts.landmark) else "ask_address_full", lang)
                )
                return
            line1 = self.s.line1
        pincode = ctx.get("draft_pincode")
        if not pincode:
            if issue in ("pincode", "unknown") and not (
                issue == "unknown" and parts.landmark and not parts.line1
            ):
                ctx["expect"] = "pincode"
                turn.say(self._t("ask_pincode", lang))
                return
            pincode = self.s.pincode
        landmark = sec.get("draft_landmark")
        if (
            not landmark
            and issue == "landmark"
            and not ctx.get("landmark_skipped")
            and not ctx.get("landmark_asked")
        ):
            ctx["landmark_asked"] = True
            ctx["expect"] = "landmark"
            turn.say(self._t("ask_landmark", lang))
            return
        if pincode != self.s.pincode or issue == "pincode":
            info = await self.actions.check_pincode(pincode)
            if info is not None and (info.get("valid") is False or info.get("serviceable") is False):
                ctx.pop("draft_pincode", None)
                ctx["expect"] = "pincode"
                turn.event("address.not_serviceable", pincode=pincode)
                turn.say(self._t("not_serviceable", lang, pincode=pincode))
                return
        sec.update({"line1": line1, "landmark": landmark or ""})
        self._set_secure(ctx, sec)
        pending: dict[str, Any] = {"steps": ["address"], "pincode": pincode}
        if u.has_timing:
            booking = self._booking_from(turn, u)
            if isinstance(booking, dict):
                pending = {"steps": ["address", "reattempt"], "pincode": pincode, **booking}
        self._readback(turn, pending)

    async def _yes(self, turn: Turn, u: nlu.Nlu) -> None:
        ctx, lang = turn.ctx, turn.lang
        expect = ctx.get("expect")
        if expect == "confirm" and ctx.get("pending"):
            turn.state = ConvState.EXECUTING
            turn.event("readback.confirmed", steps=ctx["pending"]["steps"])
            await self._execute(turn)
            return
        if expect == "still_want":
            ctx["expect"] = "date"
            turn.say(self._t("ask_date_slot", lang))
            return
        if expect == "landmark":
            u.intent = nlu.LANDMARK_SKIP
            await self._address(turn, u)
            return
        if turn.state == ConvState.RESOLVED:
            booked = ctx.get("booked")
            if booked:
                turn.say(
                    self._t("already_booked", lang, **self._booking(booked["date"], booked["slot"], lang))
                )
            else:
                turn.say(self._t("thanks_ack", lang))
            return
        if expect == "cod_choice" and not self.policy.allow_prepaid:
            ctx["expect"] = "date"
        turn.say(self._next(turn))

    def _no(self, turn: Turn) -> None:
        ctx, lang = turn.ctx, turn.lang
        expect = ctx.get("expect")
        pending = ctx.get("pending") or {}
        if expect == "confirm" and pending.get("steps") == ["rto"]:
            ctx["pending"] = None
            ctx["expect"] = "date"
            turn.state = ConvState.COLLECTING
            turn.say(self._t("ask_date_slot", lang))
            return
        if expect == "confirm":
            ctx["pending"] = None
            ctx["expect"] = "change"
            turn.state = ConvState.COLLECTING
            turn.event("readback.rejected")
            turn.say(self._t("ask_change", lang))
            return
        if expect == "still_want":
            reason = "customer_not_ordered" if ctx.get("flow") == "not_ordered" else "customer_refused"
            self._readback(turn, {"steps": ["rto"], "rto_reason": reason})
            return
        if turn.state == ConvState.RESOLVED:
            turn.say(self._t("already_resolved", lang))
            return
        turn.say(self._next(turn))

    # ------------------------------------------------------------------ readback & execute

    def _readback(self, turn: Turn, pending: dict[str, Any], *, keep_address: bool = False) -> None:
        ctx, lang = turn.ctx, turn.lang
        steps = pending["steps"]
        if keep_address and "address" in steps and "pincode" not in pending:
            pending["pincode"] = (ctx.get("pending") or {}).get("pincode")
        ctx["pending"] = pending
        ctx["expect"] = "confirm"
        turn.state = ConvState.CONFIRMING
        turn.event(
            "readback",
            steps=steps,
            date=pending.get("date"),
            slot=pending.get("slot"),
            pincode=pending.get("pincode"),
            rto_reason=pending.get("rto_reason"),
        )
        turn.say(self._readback_text(ctx, lang))

    def _readback_text(self, ctx: dict[str, Any], lang: str) -> str:
        p = ctx.get("pending") or {}
        steps = p.get("steps", [])
        extra = self._summary(ctx, p, lang)
        if steps == ["rto"]:
            if p.get("rto_reason") == "customer_not_ordered":
                return self._t("readback_rto_not_ordered", lang)
            clause = render("prepaid_clause", lang) if self.policy.allow_prepaid else ""
            return self._t("readback_rto_refused", lang, prepaid_clause=clause)
        if steps == ["reattempt"]:
            return self._t("readback_reattempt", lang, **extra)
        if steps == ["address"]:
            return self._t("readback_address", lang, **extra)
        if steps == ["address", "reattempt"]:
            return self._t("readback_address_and_reattempt", lang, **extra)
        if steps == ["prepaid"]:
            return self._t("readback_prepaid", lang)
        if steps == ["prepaid", "reattempt"]:
            return self._t("readback_prepaid_and_reattempt", lang, **extra)
        raise ValueError(f"no readback for {steps}")

    def _payload(self, step: str, p: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
        if step == "reattempt":
            return {"date": p["date"], "slot": p["slot"]}
        if step == "address":
            sec = self._secure(ctx)
            body: dict[str, Any] = {
                "line1": sec.get("line1") or self.s.line1,
                "city": self.s.city,
                "pincode": p.get("pincode") or self.s.pincode,
            }
            if sec.get("landmark"):
                body["landmark"] = sec["landmark"]
            return body
        if step == "prepaid":
            return {"mode": "prepaid"}
        if step == "rto":
            return {"reason": p.get("rto_reason") or "customer_refused"}
        raise ValueError(step)

    async def _execute(self, turn: Turn) -> None:
        ctx, lang = turn.ctx, turn.lang
        p = ctx["pending"]
        done_now: list[str] = p.setdefault("done", [])
        link: str | None = p.get("link")
        for step in p["steps"]:
            if step in done_now:
                continue
            action = _STEP_ACTION[step]
            res = await self.actions.write(action, self._payload(step, p, ctx))
            turn.event(
                "tms.write",
                action=action,
                status=res.status,
                already=res.already,
                confirmed_by=res.confirmed_by,
                error=res.error_code,
                outbox_id=res.outbox_id,
            )
            if res.status == "deferred":
                turn.state = ConvState.EXECUTING
                turn.say(self._t("write_deferred", lang))
                return
            if res.status == "failed":
                self._write_failed(turn, step, res)
                return
            done_now.append(step)
            if step == "prepaid" and res.response:
                link = res.response.get("payment_link") or link
                p["link"] = link
        self._finish(turn, p, link)

    def _write_failed(self, turn: Turn, step: str, res: WriteResult) -> None:
        ctx, lang = turn.ctx, turn.lang
        code = res.error_code or ""
        p = ctx["pending"]
        if code == "OPTED_OUT":
            turn.state = ConvState.OPTED_OUT
            turn.outcome = "opted_out"
            ctx["pending"] = None
            return
        if step == "reattempt" and code in ("BAD_DATE", "BAD_SLOT"):
            done = ctx.setdefault("done", [])
            done.extend(s for s in p.get("done", []) if s not in done)
            if "address" in p.get("done", []):
                turn.outcome = "address_updated"
            elif "prepaid" in p.get("done", []):
                turn.outcome = "prepaid"
            ctx["pending"] = None
            ctx["draft"] = {}
            ctx["expect"] = "date"
            turn.state = ConvState.COLLECTING
            turn.say(self._t("date_past", lang))
            return
        if step == "address" and code in ("NOT_SERVICEABLE", "BAD_PINCODE"):
            ctx["pending"] = None
            ctx.pop("draft_pincode", None)
            ctx["expect"] = "pincode"
            turn.state = ConvState.COLLECTING
            turn.say(self._t("not_serviceable", lang, pincode=p.get("pincode") or self.s.pincode))
            return
        turn.say(self._t("write_failed", lang))
        turn.state = ConvState.HUMAN
        turn.needs_human, turn.human_reason = True, f"write_failed:{code or 'unknown'}"

    def _finish(self, turn: Turn, p: dict[str, Any], link: str | None) -> None:
        ctx, lang = turn.ctx, turn.lang
        steps = p["steps"]
        done = ctx.setdefault("done", [])
        for s in steps:
            if s not in done:
                done.append(s)
        extra = self._summary(ctx, p, lang)
        ctx["pending"] = None
        ctx["draft"] = {}
        if p.get("date"):
            ctx["booked"] = {"date": p["date"], "slot": p["slot"]}
        if steps == ["rto"]:
            turn.state = ConvState.RTO_CONFIRMED
            turn.outcome = "rto"
            ctx["expect"] = None
            turn.say(self._t("done_rto", lang))
            return
        turn.state = ConvState.RESOLVED
        prepaid = "prepaid" in done
        if "reattempt" in steps:
            turn.outcome = "reattempt" if not prepaid else "prepaid"
            ctx["expect"] = None
            if "prepaid" in steps:
                key = "done_prepaid_and_reattempt" if link else "done_reattempt_prepaid"
                turn.say(self._t(key, lang, link=link or "", **extra))
            else:
                if "address" in steps:
                    turn.outcome = "address_updated"
                turn.say(self._t("done_reattempt_prepaid" if prepaid else "done_reattempt", lang, **extra))
            return
        if steps == ["address"]:
            turn.outcome = "address_updated"
            ctx["expect"] = "date"
            turn.say(self._t("done_address", lang, **extra))
            return
        if steps == ["prepaid"]:
            turn.outcome = "prepaid"
            ctx["expect"] = "date"
            turn.say(self._t("done_prepaid" if link else "done_prepaid_nolink", lang, link=link or ""))
            return
        raise ValueError(f"unexpected steps {steps}")

    # ------------------------------------------------------------------ next question / soft replies

    def _next(self, turn: Turn) -> str:
        ctx, lang = turn.ctx, turn.lang
        expect = ctx.get("expect")
        if expect == "confirm" and ctx.get("pending"):
            return self._readback_text(ctx, lang)
        if expect == "address" or expect == "change":
            return self._t("ask_address_full" if expect == "address" else "ask_change", lang)
        if expect == "pincode":
            return self._t("ask_pincode", lang)
        if expect == "landmark":
            return self._t("ask_landmark", lang)
        if expect == "still_want":
            return self._t("ask_still_want", lang)
        if expect == "cod_choice":
            return self._t(self._cod_key, lang)
        if expect == "optout_confirm":
            return self._t("optout_confirm_q", lang)
        if expect == "slot" and (ctx.get("draft") or {}).get("date"):
            d = dt.date.fromisoformat(ctx["draft"]["date"])
            return self._t("ask_slot", lang, date=date_label(d, lang, self.today))
        if turn.state == ConvState.RESOLVED and ctx.get("booked"):
            b = ctx["booked"]
            return self._t("already_booked", lang, **self._booking(b["date"], b["slot"], lang))
        return self._t("ask_date_slot", lang)

    async def _say_soft(self, turn: Turn, key: str, u: nlu.Nlu, **extra: Any) -> None:
        """Template draft; optionally rephrased by the LLM, sent only if it passes the guard.

        The refusal of discounts / refunds / free delivery is never rephrased: brands review that
        wording, so it goes out exactly as written."""
        draft = self._t(key, turn.lang, **extra)
        if self.nlg and self.llm is not None and turn.masked and key not in VERBATIM_KEYS:
            out = await self.llm.rewrite(draft, turn.masked, turn.lang)
            if out:
                why = guard.check(out, draft, turn.lang)
                if why is None:
                    turn.say(out.strip(), "llm")
                    return
                turn.event("guard.rejected", reason=why, key=key)
        turn.say(draft)
