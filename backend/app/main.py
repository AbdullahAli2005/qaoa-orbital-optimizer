"""FastAPI application factory (B-01).

``create_app(settings)`` builds the app; the module-level ``app`` (for ``uvicorn
app.main:app``) uses environment settings. Startup (lifespan): migrate the database, build
services, recover orphaned jobs, bind the progress hub to the event loop. Shutdown: stop
the job runner and dispose the engine.

Cross-cutting concerns: CORS restricted to configured origins, request-size limit, request
ids + structured access logs, RFC 7807 errors (``app.errors``), optional API key on write
endpoints (``app.deps``).
"""

from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app import __version__, errors
from app.api import ws
from app.api.v1 import benchmarks, data, health, instances, orbits, runs
from app.config import Settings, get_settings
from app.services.context import build_context
from core.utils import configure_logging, log_context

logger = logging.getLogger("app.access")

TAGS = [
    {"name": "meta", "description": "Liveness, versions and solver catalog"},
    {"name": "data", "description": "Dated data snapshots and catalog objects"},
    {"name": "orbits", "description": "Propagation, conjunction screening, windows"},
    {"name": "instances", "description": "P1/P2/synthetic problem instances, QUBO export"},
    {"name": "runs", "description": "Asynchronous solver runs, traces, distributions"},
    {"name": "benchmarks", "description": "Experiments, aggregated results, exports"},
]


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        ctx = await asyncio.to_thread(build_context, settings)
        ctx.hub.bind_loop(asyncio.get_running_loop())
        app.state.ctx = ctx
        try:
            yield
        finally:
            ctx.close()

    app = FastAPI(
        title="QAOA Orbital Optimizer API",
        version=__version__,
        description="Real orbital data → scheduling problems → QAOA and classical solvers → "
        "benchmarks. Errors use RFC 7807 problem+json.",
        openapi_tags=TAGS,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
        expose_headers=["X-Request-ID"],
    )

    @app.middleware("http")
    async def request_context(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        length = request.headers.get("content-length")
        if length is not None and length.isdigit() and int(length) > settings.max_request_bytes:
            return errors.problem(
                413,
                "Payload Too Large",
                "payload-too-large",
                f"request body exceeds {settings.max_request_bytes} bytes",
            )
        request_id = request.headers.get("x-request-id") or uuid.uuid4().hex[:16]
        start = time.perf_counter()
        with log_context(request_id=request_id):
            response = await call_next(request)
            logger.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 1),
                },
            )
        response.headers["X-Request-ID"] = request_id
        return response

    errors.install(app)
    for module in (health, data, orbits, instances, runs, benchmarks):
        app.include_router(module.router, prefix=settings.api_prefix)
    app.include_router(ws.router)
    if settings.static_dir is not None:
        mount_spa(app, settings.static_dir, settings.api_prefix)
    return app


def mount_spa(app: FastAPI, directory: Path, api_prefix: str) -> None:
    """Serve a built single-page app; unknown non-API paths fall back to index.html."""
    from fastapi.staticfiles import StaticFiles  # noqa: PLC0415
    from starlette.exceptions import HTTPException as StarletteHTTPException  # noqa: PLC0415
    from starlette.types import Scope  # noqa: PLC0415

    if not (directory / "index.html").is_file():
        raise RuntimeError(f"STATIC_DIR {directory} has no index.html (run `pnpm build`)")
    reserved = (api_prefix.strip("/") + "/", "ws/", "docs", "redoc", "openapi.json")

    class SPAStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope: Scope) -> Response:
            try:
                return await super().get_response(path, scope)
            except StarletteHTTPException as exc:
                if exc.status_code != 404 or path.replace("\\", "/").startswith(reserved):
                    raise
                return await super().get_response("index.html", scope)

    app.mount("/", SPAStaticFiles(directory=directory, html=True), name="spa")


app = create_app()
