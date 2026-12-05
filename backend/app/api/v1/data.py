"""/data: snapshots and catalog objects (B-05)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.deps import Ctx, WriteAccess
from app.schemas.common import Page
from app.schemas.data import (
    CatalogObjectOut,
    FetchSnapshotRequest,
    FetchSnapshotResponse,
    SnapshotDetail,
    SnapshotOut,
)

router = APIRouter(prefix="/data", tags=["data"])


@router.get("/snapshots", response_model=list[SnapshotOut], summary="List snapshots (newest first)")
def list_snapshots(
    ctx: Ctx, source: str | None = None, group: str | None = None
) -> list[SnapshotOut]:
    return [SnapshotOut.model_validate(r) for r in ctx.data.list(source, group)]


@router.post(
    "/snapshots",
    response_model=FetchSnapshotResponse,
    dependencies=[WriteAccess],
    status_code=status.HTTP_201_CREATED,
    summary="Fetch from a provider into a dated snapshot (network; cached per day)",
)
def fetch_snapshot(
    ctx: Ctx, req: FetchSnapshotRequest, response: Response
) -> FetchSnapshotResponse:
    outcome, row = ctx.data.fetch(req)
    if outcome.status != "fetched":
        response.status_code = status.HTTP_200_OK
    return FetchSnapshotResponse(
        status=outcome.status, error=outcome.error, snapshot=SnapshotOut.model_validate(row)
    )


@router.get("/snapshots/{snapshot_id}", response_model=SnapshotDetail)
def get_snapshot(ctx: Ctx, snapshot_id: str) -> SnapshotDetail:
    row, types = ctx.data.get(snapshot_id)
    return SnapshotDetail.model_validate(
        {
            **SnapshotOut.model_validate(row).model_dump(),
            "manifest": row.manifest,
            "object_types": types,
        }
    )


@router.get(
    "/objects/{snapshot_id}",
    response_model=Page[CatalogObjectOut],
    summary="Paginated catalog objects of a TLE/OMM snapshot",
)
def list_objects(
    ctx: Ctx,
    snapshot_id: str,
    object_type: Literal["payload", "rocket_body", "debris", "unknown"] | None = None,
    regime: Literal["leo", "meo", "geo", "heo"] | None = None,
    name: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 100,
) -> Page[CatalogObjectOut]:
    rows, total = ctx.data.objects(
        snapshot_id, object_type=object_type, regime=regime, name=name, offset=offset, limit=limit
    )
    return Page[CatalogObjectOut](
        items=[CatalogObjectOut.model_validate(r) for r in rows],
        total=total,
        offset=offset,
        limit=limit,
    )
