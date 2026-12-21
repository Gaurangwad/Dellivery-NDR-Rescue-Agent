"""FastAPI entry point. Routers for chat, console and eval hooks are added in later phases."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI

from app import db
from app.config import get_settings
from app.tms import client as tms_client
from app.tms.drainer import conversation_key_resolver, run_forever
from app.tms.recorder import db_observer

log = logging.getLogger("ndr")


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    db.init_engine()
    if settings.database_url.startswith("sqlite"):
        await db.create_all()  # Postgres is migrated with `alembic upgrade head` before start
    sm = db.sessionmaker()
    tms_client.set_default_observer(db_observer(sm))
    tasks = [
        asyncio.create_task(
            run_forever(sm, conversation_key_resolver(sm, settings.tms_api_key)), name="outbox-drainer"
        )
    ]
    app.state.tasks = tasks
    try:
        yield
    finally:
        for t in tasks:
            t.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await t
        await tms_client.close_all()
        await db.dispose()


def create_app() -> FastAPI:
    app = FastAPI(title="Dellivery NDR Rescue Agent", version="0.1.0", lifespan=lifespan)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        s = get_settings()
        return {
            "ok": True,
            "env": s.app_env,
            "eval_hooks": s.eval_hooks_enabled,
            "llm": s.llm_enabled and bool(s.anthropic_api_key),
        }

    return app


app = create_app()
