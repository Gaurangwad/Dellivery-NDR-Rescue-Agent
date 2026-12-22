"""HTTP hardening: headers, rate limits, production config checks, health check."""

from __future__ import annotations

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.agent.service import ConversationService
from app.config import Settings
from app.main import create_app
from app.security import RateLimiter
from app.tms.fake import FakeTMS
from tests.conftest import VirtualTime, make_client

PROD_OK = {
    "app_env": "prod",
    "pii_encryption_key": "x" * 44,
    "console_token": "c" * 24,
}


def test_rate_limiter_bucket_refills_and_forgets_old_keys() -> None:
    t = [0.0]
    rl = RateLimiter(rate_per_min=60, burst=2, max_keys=2, now=lambda: t[0])
    assert rl.allow("a") and rl.allow("a") and not rl.allow("a")
    t[0] += 1.0  # one token per second
    assert rl.allow("a") and not rl.allow("a")
    rl.allow("b"), rl.allow("c")
    assert "a" not in rl.buckets and len(rl.buckets) == 2


def test_prod_needs_secrets() -> None:
    Settings(_env_file=None, **PROD_OK)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="CONSOLE_TOKEN"):
        Settings(_env_file=None, **(PROD_OK | {"console_token": ""}))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="PII_ENCRYPTION_KEY"):
        Settings(_env_file=None, **(PROD_OK | {"pii_encryption_key": ""}))  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="TMS_WEBHOOK_TOKEN"):
        Settings(_env_file=None, **(PROD_OK | {"tms_webhook_token": "short"}))  # type: ignore[arg-type]


async def test_headers_health_and_chat_limit(
    sm: async_sessionmaker[AsyncSession], fake: FakeTMS, vt: VirtualTime
) -> None:
    from app import security

    app = create_app()
    app.state.service = ConversationService(sm, client_factory=lambda k: make_client(fake, vt, k))
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/healthz")
        assert r.status_code == 200 and r.json()["db"] is True
        assert r.headers["referrer-policy"] == "no-referrer"
        assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
        assert "strict-transport-security" not in r.headers  # dev: no HSTS
        security.chat_messages.buckets.clear()
        codes = [(await c.post("/api/chat/nope/messages", json={"text": "hi"})).status_code for _ in range(8)]
    assert codes[:6] == [404] * 6 and codes[-1] == 429  # burst of 6, then limited


def test_host_style_settings() -> None:
    s = Settings(_env_file=None, database_url="postgres://u:p@h:5432/db?sslmode=require")  # type: ignore[call-arg]
    assert s.database_url == "postgresql+asyncpg://u:p@h:5432/db?ssl=require"
    assert Settings(_env_file=None).database_url.startswith("sqlite+aiosqlite")


def test_any_long_secret_works_as_pii_key() -> None:
    from cryptography.fernet import Fernet

    from app.crypto import fernet_key

    real = Fernet.generate_key().decode()
    assert fernet_key(real) == real.encode()
    derived = fernet_key("a-random-secret-a-host-generated-for-us")
    Fernet(derived)  # valid
    assert derived == fernet_key("a-random-secret-a-host-generated-for-us")  # stable across restarts
