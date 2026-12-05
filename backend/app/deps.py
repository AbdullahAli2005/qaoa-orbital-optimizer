"""FastAPI dependencies."""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request

from app.services.context import AppContext


def get_ctx(request: Request) -> AppContext:
    ctx: AppContext = request.app.state.ctx
    return ctx


Ctx = Annotated[AppContext, Depends(get_ctx)]


def require_api_key(
    ctx: Ctx,
    x_api_key: Annotated[
        str | None, Header(description="required when API_KEY is configured")
    ] = None,
) -> None:
    """Write endpoints: refuse in read-only demo mode; enforce ``X-API-Key`` when ``API_KEY``
    is set (constant-time compare)."""
    if ctx.settings.read_only:
        raise HTTPException(status_code=403, detail="this is a read-only demo deployment")
    expected = ctx.settings.api_key
    if expected is None:
        return
    if x_api_key is None or not secrets.compare_digest(x_api_key, expected.get_secret_value()):
        raise HTTPException(status_code=401, detail="missing or invalid X-API-Key")


WriteAccess = Depends(require_api_key)
