"""TMS error taxonomy, built from docs/tms_observed.md §2."""

from __future__ import annotations

from typing import Any


class TmsError(Exception):
    """Base class for every TMS failure."""


class TmsHttpError(TmsError):
    """A deterministic 4xx (except 429). Never retried: the same request fails the same way.

    Observed codes: BAD_JSON, UNAUTHORIZED, NOT_FOUND, OPTED_OUT (409), BAD_DATE, BAD_SLOT,
    BAD_PINCODE, NOT_SERVICEABLE, BAD_MODE (422).
    """

    def __init__(self, status: int, code: str, message: str, body: Any = None) -> None:
        super().__init__(f"{status} {code}: {message}")
        self.status = status
        self.code = code
        self.message = message
        self.body = body


class TmsAmbiguous(TmsError):
    """5xx, timeout or transport error on a single attempt.

    For a write this means *the write may or may not have been applied* (the TMS can lose
    the response to a write that succeeded). Callers must reconcile before resending.
    """

    def __init__(self, detail: str, status: int | None = None) -> None:
        super().__init__(detail)
        self.status = status


class TmsUnavailable(TmsError):
    """Retries or the time budget ran out. `ambiguous` = at least one attempt may have applied."""

    def __init__(self, detail: str, ambiguous: bool = False) -> None:
        super().__init__(detail)
        self.ambiguous = ambiguous


class BudgetExceeded(TmsUnavailable):
    """The overall time budget would be exceeded by waiting or retrying."""
