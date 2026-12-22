"""FastAPI entry point: APIs, background jobs, and the built web UI (web/dist)."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import db, scheduler
from app.agent.llm import llm_problem
from app.agent.service import ConversationService
from app.config import get_settings
from app.security import SecurityHeaders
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
    if settings.tms_fake:  # demo mode: every key goes to one in-memory TMS
        from app.tms.fake import FakeTMS

        fake = FakeTMS(seed=1, api_keys={settings.tms_api_key})
        tms_client.set_transport_factory(lambda _key: fake.transport())
        log.warning("TMS_FAKE is on: writes go to an in-memory fake, not the TMS sandbox")
    tms_client.set_default_observer(db_observer(sm))
    if getattr(app.state, "service", None) is None:  # tests may install their own
        app.state.service = ConversationService.from_settings(sm, settings)
    tasks = [
        asyncio.create_task(
            run_forever(
                sm,
                conversation_key_resolver(sm, settings.tms_api_key),
                on_settled=app.state.service.resume,
            ),
            name="outbox-drainer",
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
    settings = get_settings()
    app = FastAPI(title="Dellivery NDR Rescue Agent", version="0.1.0", lifespan=lifespan)
    app.add_middleware(SecurityHeaders, hsts=settings.app_env == "prod")
    app.state.service = None
    if settings.eval_hooks_enabled:
        from app.api.eval import router as eval_router

        app.include_router(eval_router)
    from app.api.chat import router as chat_router
    from app.api.console import router as console_router
    from app.api.tms_webhook import router as webhook_router

    app.include_router(chat_router)
    app.include_router(console_router)
    app.include_router(webhook_router)

    @app.get("/healthz")
    async def healthz(response: Response) -> dict[str, Any]:
        s = get_settings()
        db_ok = await db.ping()
        if not db_ok:
            response.status_code = 503
        return {
            "ok": db_ok,
            "db": db_ok,
            "env": s.app_env,
            "eval_hooks": s.eval_hooks_enabled,
            "tms": "fake" if s.tms_fake else ("configured" if s.tms_api_key else "per-request key only"),
            "llm": s.llm_provider if llm_problem(s) is None else False,
        }

    _mount_ui(app)
    return app


WEB_DIST = Path(__file__).resolve().parents[1] / "web" / "dist"


def _mount_ui(app: FastAPI) -> None:
    """Serve the single-page app: /chat/<id> for customers, /console for the desk.

    A 404 fallback rather than a catch-all route, so unknown /api paths keep their 404/405.
    """
    if not (WEB_DIST / "index.html").exists():
        return  # API-only (tests, or the UI not built yet)
    app.mount("/assets", StaticFiles(directory=WEB_DIST / "assets"), name="assets")

    @app.exception_handler(StarletteHTTPException)
    async def spa_fallback(request: Request, exc: StarletteHTTPException) -> Response:
        path = request.url.path
        if exc.status_code == 404 and request.method == "GET" and not path.startswith(("/api/", "/healthz")):
            f = (WEB_DIST / path.lstrip("/")).resolve()
            if f.is_file() and WEB_DIST in f.parents:
                return FileResponse(f)
            return FileResponse(WEB_DIST / "index.html")
        return await http_exception_handler(request, exc)


app = create_app()
