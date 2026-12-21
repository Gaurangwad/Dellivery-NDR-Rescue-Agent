from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import get_settings


def test_app_boots_and_health_is_ok(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", f"sqlite+aiosqlite:///{tmp_path / 'app.db'}")
    get_settings.cache_clear()
    from app.main import create_app

    with TestClient(create_app()) as client:
        r = client.get("/healthz")
        assert r.status_code == 200 and r.json()["ok"] is True
    get_settings.cache_clear()
