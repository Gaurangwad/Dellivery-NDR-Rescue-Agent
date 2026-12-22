"""FastAPI entry point: APIs, background jobs, and the built web UI (web/dist)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app import db, scheduler
from app.agent.llm import llm_problem
from app.agent.service import ConversationService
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
    if getattr(app.state, "service", None) is None:  # tests may install their own
        app.state.service = ConversationService.from_settings(sm, settings)
    tasks = [
        asyncio.create_task(
            run_forever(sm, conversation_key_resolver(sm, settings.tms_api_key)), name="outbox-drainer"
        )
    ]
    if settings.scheduler_enabled:
        tasks.append(
            asyncio.create_task(scheduler.run_forever(app.state.service, settings), name="scheduler")
        )
    if settings.tms_register_webhook and settings.tms_api_key and settings.tms_webhook_token:
        url = f"{settings.public_base_url.rstrip('/')}/api/tms/webhook/{settings.tms_webhook_token}"
        try:
            await tms_client.get_client(settings.tms_api_key).register_webhook(url)
            log.info("registered TMS webhook")
        except Exception as exc:  # the poller still covers it
            log.warning("webhook registration failed: %s", type(exc).__name__)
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
    app.state.service = None
    if get_settings().eval_hooks_enabled:
        from app.api.eval import router as eval_router

        app.include_router(eval_router)
    from app.api.chat import router as chat_router
    from app.api.console import router as console_router
    from app.api.tms_webhook import router as webhook_router

    app.include_router(chat_router)
    app.include_router(console_router)
    app.include_router(webhook_router)

    @app.get("/healthz")
    async def healthz() -> dict[str, Any]:
        s = get_settings()
        return {
            "ok": True,
            "env": s.app_env,
            "eval_hooks": s.eval_hooks_enabled,
            "llm": s.llm_provider if llm_problem(s) is None else False,
        }

    _mount_ui(app)
    return app


WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


def _mount_ui(app: FastAPI) -> None:
    """Serve the single-page app: /chat/<id> for customers, /console for the desk."""
    if not (WEB_DIST / "index.html").exists():
        return  # API-only (tests, or the UI not built yet)
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.get("/", include_in_schema=False)
    async def root() -> FileResponse:
        return FileResponse(WEB_DIST / "index.html")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> FileResponse:
        if path.startswith(("api/", "healthz")):
            raise HTTPException(404)
        f = (WEB_DIST / path).resolve()
        if f.is_file() and WEB_DIST in f.parents:
            return FileResponse(f)
        return FileResponse(WEB_DIST / "index.html")


app = create_app()
