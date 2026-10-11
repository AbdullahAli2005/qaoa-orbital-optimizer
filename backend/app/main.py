"""FastAPI entrypoint.

Phase 0 skeleton: only a liveness probe so the dev stack (docker-compose) has something to
serve. Routers, error handlers and the full ``/health`` payload arrive in B-01 / B-04.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import get_settings
from core.utils import configure_logging, library_versions


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)

    app = FastAPI(title="QAOA Orbital Optimizer", version="0.1.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get(f"{settings.api_prefix}/health", tags=["meta"])
    def health() -> dict[str, object]:
        return {"status": "ok", "versions": library_versions()}

    return app


app = create_app()
