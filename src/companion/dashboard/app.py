"""FastAPI-Anwendung des Dashboards (M1.6, D10). Nur mit Extra ``dashboard``.

Nur lesend. Endpunkte (docs/API.md §4):

- ``GET /`` Seite, ``GET /static/…`` Skript und Stil
- ``GET /api/state`` aktueller Zustand als JSON
- ``GET /api/stream`` Zustand fortlaufend als Server-Sent Events
- ``GET /healthz`` Lebenszeichen (ohne Token)

Mit Token (``[dashboard] token``) braucht jede Anfrage außer ``/healthz``
``?token=…`` oder das Cookie, das beim ersten Aufruf mit Token gesetzt wird.
"""

from __future__ import annotations

import asyncio
import json
import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

from .state import DashboardState

STATIC_DIR = Path(__file__).with_name("static")
COOKIE = "companion_token"
OPEN_PATHS = {"/healthz"}
# Zustand höchstens so oft senden; ohne Änderung mindestens einmal je Sekunde
# (damit die Altersangaben weiterlaufen).
STREAM_INTERVAL_S = 0.2
STREAM_IDLE_S = 1.0


def create_app(state: DashboardState, token: str = "") -> FastAPI:
    app = FastAPI(
        title="Companion Dashboard",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def check_token(request: Request, call_next):
        if not token or request.url.path in OPEN_PATHS:
            return await call_next(request)
        given = request.query_params.get("token")
        from_query = given is not None
        if given is None:
            given = request.cookies.get(COOKIE, "")
        if not secrets.compare_digest(given.encode(), token.encode()):
            return JSONResponse({"detail": "Token fehlt oder ist falsch"}, 401)
        response = await call_next(request)
        if from_query:
            response.set_cookie(COOKIE, token, httponly=True, samesite="strict")
        return response

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "feed_connected": state.feed_connected}

    @app.get("/")
    async def index():
        return FileResponse(STATIC_DIR / "index.html")

    @app.get("/api/state")
    async def get_state():
        return state.to_dict()

    @app.get("/api/stream")
    async def stream(request: Request):
        return StreamingResponse(
            state_events(state, request.is_disconnected),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    return app


async def state_events(
    state: DashboardState,
    is_disconnected,
    interval: float = STREAM_INTERVAL_S,
    idle: float = STREAM_IDLE_S,
):
    """Erzeugt SSE-Blöcke ``data: {…}`` bei Änderung bzw. spätestens je ``idle``."""
    loop = asyncio.get_running_loop()
    sent_version = None
    sent_at = 0.0
    while not await is_disconnected():
        now = loop.time()
        if state.version != sent_version or now - sent_at >= idle:
            sent_version = state.version
            sent_at = now
            payload = json.dumps(state.to_dict(), ensure_ascii=False)
            yield f"data: {payload}\n\n"
        await asyncio.sleep(interval)
