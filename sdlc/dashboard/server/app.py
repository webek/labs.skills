"""Application factories: the panel (API + built UI) and the isolated prototype server."""
from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request

from . import security
from .config import Settings
from .routes import ROUTERS
from .watch import Hub, watch

NOT_BUILT = ("<!doctype html><meta charset='utf-8'><title>Factory dashboard</title>"
             "<p>The UI is not built yet. Run <code>python sdlc/tools/dashboard.py up</code>.</p>")


def create_app(s: Settings, watch_files: bool = True) -> FastAPI:
    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        task = asyncio.create_task(watch(s.root, app.state.hub, stop)) if watch_files else None
        yield
        stop.set()
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app = FastAPI(title="Factory dashboard", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = s
    app.state.hub = Hub()
    security.install(app, s)
    for router in ROUTERS:
        app.include_router(router)
    if (s.web_dist / "index.html").exists():
        app.mount("/", StaticFiles(directory=s.web_dist, html=True), name="web")
    else:
        app.add_api_route("/", lambda: HTMLResponse(NOT_BUILT), include_in_schema=False)
    return app


def create_prototype_app(s: Settings) -> FastAPI:
    """Static prototype on its own origin, sandboxed: no cookies, no access to the panel API."""
    hosts = {f"127.0.0.1:{s.proto_port}", f"localhost:{s.proto_port}"}
    panel = " ".join(f"http://{h}" for h in sorted(s.hosts))
    csp = (f"sandbox allow-scripts allow-forms allow-modals; default-src 'self' 'unsafe-inline' data: blob:; "
           f"connect-src 'none'; frame-ancestors {panel}")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/", StaticFiles(directory=s.prototype_dir, html=True, check_dir=False), name="prototype")

    @app.middleware("http")
    async def guard(request: Request, call_next):  # noqa: ANN001, ANN202
        if request.headers.get("host", "") not in hosts:
            return Response("invalid Host header", status_code=400)
        if request.method not in ("GET", "HEAD"):
            return Response("read only", status_code=405)
        if not s.prototype_dir.is_dir():
            return HTMLResponse("<p>No prototype yet (docs/04-ux/prototype/).</p>", status_code=404)
        response = await call_next(request)
        response.headers["Content-Security-Policy"] = csp
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cache-Control"] = "no-store"
        return response

    return app
