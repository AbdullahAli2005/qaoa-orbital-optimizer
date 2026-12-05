"""RFC 7807-style error responses (B-01).

Every error is ``application/problem+json``::

    {"type": "https://qaoa-orbital/errors/not-found", "title": "Not Found",
     "status": 404, "detail": "instance inst_123 not found"}

Domain exceptions from ``core`` are mapped to sensible HTTP statuses here, so routers just
raise and never build error responses by hand.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from core.ingestion.errors import (
    FetchError,
    IngestionError,
    NotConfiguredError,
    RateLimitedError,
    SnapshotError,
    SnapshotNotFoundError,
    TLEParseError,
)
from core.problems.base import ProblemBuildError
from core.solvers.base import SolverError, SolverUnavailableError

logger = logging.getLogger(__name__)
TYPE_BASE = "https://qaoa-orbital/errors/"


class ProblemDetail(BaseModel):
    type: str
    title: str
    status: int
    detail: str | None = None
    errors: list[dict[str, Any]] | None = None


class ApiError(Exception):
    status = 400
    title = "Bad Request"
    slug = "bad-request"

    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class NotFoundError(ApiError):
    status, title, slug = 404, "Not Found", "not-found"


class ConflictError(ApiError):
    status, title, slug = 409, "Conflict", "conflict"


class UnprocessableError(ApiError):
    status, title, slug = 422, "Unprocessable Entity", "unprocessable"


class UnavailableError(ApiError):
    status, title, slug = 503, "Service Unavailable", "unavailable"


def problem(
    status: int,
    title: str,
    slug: str,
    detail: str | None = None,
    errors: list[dict[str, Any]] | None = None,
) -> JSONResponse:
    body = ProblemDetail(
        type=TYPE_BASE + slug, title=title, status=status, detail=detail, errors=errors
    )
    return JSONResponse(
        body.model_dump(exclude_none=True),
        status_code=status,
        media_type="application/problem+json",
    )


# (exception class, status, title, slug) — first match wins, so subclasses come first.
DOMAIN_ERRORS: list[tuple[type[Exception], int, str, str]] = [
    (SnapshotNotFoundError, 404, "Not Found", "snapshot-not-found"),
    (RateLimitedError, 429, "Too Many Requests", "rate-limited"),
    (NotConfiguredError, 503, "Service Unavailable", "not-configured"),
    (FetchError, 502, "Bad Gateway", "upstream-error"),
    (TLEParseError, 422, "Unprocessable Entity", "invalid-elements"),
    (SnapshotError, 422, "Unprocessable Entity", "snapshot-error"),
    (IngestionError, 502, "Bad Gateway", "ingestion-error"),
    (ProblemBuildError, 422, "Unprocessable Entity", "problem-build-error"),
    (SolverUnavailableError, 503, "Service Unavailable", "solver-unavailable"),
    (SolverError, 422, "Unprocessable Entity", "solver-error"),
]


def install(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api_error(_: Request, exc: ApiError) -> JSONResponse:
        return problem(exc.status, exc.title, exc.slug, exc.detail)

    @app.exception_handler(RequestValidationError)
    async def _request_validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return problem(
            422, "Unprocessable Entity", "validation-error", "request validation failed", errors
        )

    @app.exception_handler(ValidationError)
    async def _model_validation(_: Request, exc: ValidationError) -> JSONResponse:
        # e.g. an invalid solver or experiment config supplied in the request body
        errors = [
            {"loc": list(e.get("loc", ())), "msg": e.get("msg"), "type": e.get("type")}
            for e in exc.errors()
        ]
        return problem(422, "Unprocessable Entity", "invalid-config", str(exc.title), errors)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        slug = {
            404: "not-found",
            405: "method-not-allowed",
            413: "payload-too-large",
            401: "unauthorized",
        }.get(exc.status_code, "http-error")
        return problem(
            exc.status_code,
            str(exc.detail) if exc.status_code != 404 else "Not Found",
            slug,
            str(exc.detail),
        )

    for exc_type, status, title, slug in DOMAIN_ERRORS:
        app.add_exception_handler(exc_type, _domain_handler(status, title, slug))

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception) -> JSONResponse:
        logger.exception("unhandled error")
        return problem(
            500, "Internal Server Error", "internal", f"{type(exc).__name__}: {exc}"[:500]
        )


def _domain_handler(status: int, title: str, slug: str) -> Any:
    async def handler(_: Request, exc: Exception) -> JSONResponse:
        return problem(status, title, slug, str(exc))

    return handler
