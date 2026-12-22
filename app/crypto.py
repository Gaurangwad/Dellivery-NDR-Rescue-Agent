"""PII-at-rest encryption and secret fingerprints.

Raw PII (customer name, phone, address, raw message text, per-conversation TMS keys) is
stored only in encrypted columns. Logs, events and LLM prompts use masked values or
fingerprints, never these columns.
"""

from __future__ import annotations

import base64
import hashlib
from functools import lru_cache
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import Text
from sqlalchemy.engine import Dialect
from sqlalchemy.types import TypeDecorator

from app.config import get_settings

_DEV_SECRET = b"ndr-rescue-dev-only-not-a-secret"


def fingerprint(secret: str, length: int = 12) -> str:
    """Stable, non-reversible short id for a secret (API keys in logs)."""
    return hashlib.sha256(secret.encode()).hexdigest()[:length]


def fernet_key(secret: str) -> bytes:
    """Use a Fernet key as is; derive one from any other secret (e.g. one a host generated)."""
    try:
        Fernet(secret.encode())
        return secret.encode()
    except ValueError:
        return base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest())


@lru_cache
def _fernet() -> Fernet:
    key = get_settings().pii_encryption_key
    if key:
        return Fernet(fernet_key(key))
    if get_settings().app_env == "prod":
        raise RuntimeError("PII_ENCRYPTION_KEY must be set in prod")
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(_DEV_SECRET).digest()))


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as exc:  # wrong key or tampered row
        raise ValueError("cannot decrypt PII column (wrong PII_ENCRYPTION_KEY?)") from exc


class EncryptedString(TypeDecorator[str]):
    """Text column that is Fernet-encrypted at rest and plain in Python."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return encrypt(str(value))

    def process_result_value(self, value: Any, dialect: Dialect) -> str | None:
        if value is None:
            return None
        return decrypt(str(value))
