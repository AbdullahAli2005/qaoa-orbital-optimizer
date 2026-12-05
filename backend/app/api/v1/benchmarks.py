"""/benchmarks (B-10)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.db.models import Benchmark
from app.deps import Ctx, WriteAccess
from app.schemas.benchmarks import (
    BenchmarkDetail,
    BenchmarkOut,
    BenchmarkResults,
    BenchmarkStatus,
    CreateBenchmarkRequest,
)
from app.schemas.common import Page

router = APIRouter(prefix="/benchmarks", tags=["benchmarks"])


def bench_out(row: Benchmark) -> BenchmarkOut:
    progress = (row.n_completed / row.n_tasks) if row.n_tasks else None
    return BenchmarkOut.model_validate(
        {
            "id": row.id,
            "name": row.name,
            "config_hash": row.config_hash,
            "status": row.status,
            "n_tasks": row.n_tasks,
            "n_completed": row.n_completed,
            "n_failed": row.n_failed,
            "progress": progress,
            "error": row.error,
            "results_dir": row.results_dir,
            "created_at": row.created_at,
            "started_at": row.started_at,
            "finished_at": row.finished_at,
        }
    )


@router.post(
    "",
    response_model=BenchmarkDetail,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[WriteAccess],
    summary="Start an experiment (YAML or JSON config)",
)
def create_benchmark(ctx: Ctx, req: CreateBenchmarkRequest) -> BenchmarkDetail:
    row = ctx.benchmarks.create(req)
    return BenchmarkDetail.model_validate(
        {**bench_out(row).model_dump(), "config_yaml": row.config_yaml, "manifest": None}
    )


@router.get("", response_model=Page[BenchmarkOut])
def list_benchmarks(
    ctx: Ctx,
    status_: Annotated[BenchmarkStatus | None, Query(alias="status")] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> Page[BenchmarkOut]:
    rows, total = ctx.benchmarks.list(status=status_, offset=offset, limit=limit)
    return Page[BenchmarkOut](
        items=[bench_out(r) for r in rows], total=total, offset=offset, limit=limit
    )


@router.get(
    "/{benchmark_id}",
    response_model=BenchmarkDetail,
    summary="Status, progress and provenance manifest",
)
def get_benchmark(ctx: Ctx, benchmark_id: str) -> BenchmarkDetail:
    row = ctx.benchmarks.get(benchmark_id)
    return BenchmarkDetail.model_validate(
        {
            **bench_out(row).model_dump(),
            "config_yaml": row.config_yaml,
            "manifest": ctx.benchmarks.manifest(benchmark_id),
        }
    )


@router.get(
    "/{benchmark_id}/results",
    response_model=BenchmarkResults,
    summary="Aggregated metrics with 95% cluster-bootstrap CIs",
)
def get_results(
    ctx: Ctx, benchmark_id: str, group_by: Annotated[list[str] | None, Query()] = None
) -> BenchmarkResults:
    return BenchmarkResults.model_validate(ctx.benchmarks.results(benchmark_id, group_by))


@router.get(
    "/{benchmark_id}/export",
    summary="Raw per-run results as CSV or JSON",
    responses={200: {"content": {"text/csv": {}, "application/json": {}}}},
)
def export(ctx: Ctx, benchmark_id: str, format: Literal["csv", "json"] = "csv") -> Response:
    body = ctx.benchmarks.export(benchmark_id, format)
    media = "text/csv" if format == "csv" else "application/json"
    return Response(
        body,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{benchmark_id}.{format}"'},
    )


@router.post(
    "/{benchmark_id}/cancel",
    response_model=BenchmarkOut,
    dependencies=[WriteAccess],
    summary="Cancel a running experiment (finished runs are kept)",
)
def cancel_benchmark(ctx: Ctx, benchmark_id: str) -> BenchmarkOut:
    return bench_out(ctx.benchmarks.cancel(benchmark_id))
