"""/orbits: propagation for the 3D view, conjunction screening, windows (B-06).

These are compute endpoints (no persistence); they run in FastAPI's thread pool.
"""

from __future__ import annotations

from fastapi import APIRouter

from app.deps import Ctx
from app.schemas.orbits import (
    ConjunctionRequest,
    ConjunctionResponse,
    PropagateRequest,
    PropagateResponse,
    WindowsRequest,
    WindowsResponse,
)

router = APIRouter(prefix="/orbits", tags=["orbits"])


@router.post(
    "/propagate",
    response_model=PropagateResponse,
    summary="Sampled positions of selected objects (plus TLE lines for client-side SGP4)",
)
def propagate(ctx: Ctx, req: PropagateRequest) -> PropagateResponse:
    return PropagateResponse.model_validate(ctx.orbits.propagate(req))


@router.post(
    "/conjunctions",
    response_model=ConjunctionResponse,
    summary="Screen a snapshot (or subset) for close approaches",
)
def conjunctions(ctx: Ctx, req: ConjunctionRequest) -> ConjunctionResponse:
    return ConjunctionResponse.model_validate(ctx.orbits.conjunctions(req))


@router.post(
    "/windows",
    response_model=WindowsResponse,
    summary="Sunlight/eclipse timeline and ground-station passes for one object",
)
def windows(ctx: Ctx, req: WindowsRequest) -> WindowsResponse:
    return WindowsResponse.model_validate(ctx.orbits.windows(req))
