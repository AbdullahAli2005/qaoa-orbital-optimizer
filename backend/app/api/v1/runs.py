"""/runs (B-09)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Query, status

from app.db.models import Run
from app.deps import Ctx, WriteAccess
from app.schemas.common import Page
from app.schemas.runs import (
    CreateRunRequest,
    DistributionEntry,
    RunDetail,
    RunDistribution,
    RunOut,
    RunStatus,
    RunTrace,
    TracePointOut,
)

router = APIRouter(prefix="/runs", tags=["runs"])


def run_out(run: Run) -> dict[str, object]:
    return {
        "id": run.id,
        "instance_id": run.instance_id,
        "benchmark_id": run.benchmark_id,
        "solver": run.solver_config.solver,
        "config": run.solver_config.config,
        "seed": run.seed,
        "status": run.status,
        "created_at": run.created_at,
        "started_at": run.started_at,
        "finished_at": run.finished_at,
        "wall_time_s": run.wall_time_s,
        "bitstring": run.bitstring,
        "objective": run.objective,
        "feasible": run.feasible,
        "approx_ratio": run.approx_ratio,
        "success_prob": run.success_prob,
        "depth": run.depth,
        "two_qubit_gates": run.two_qubit_gates,
        "n_evals": run.n_evals,
        "error": run.error,
    }


def run_detail(run: Run) -> RunDetail:
    return RunDetail.model_validate(
        {
            **run_out(run),
            "result_status": run.result_status,
            "metrics": run.metrics,
            "extras": run.extras,
        }
    )


@router.post(
    "",
    response_model=RunDetail,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[WriteAccess],
    summary="Start one solver run (asynchronous)",
)
def create_run(ctx: Ctx, req: CreateRunRequest) -> RunDetail:
    return run_detail(ctx.runs.create(req))


@router.get("", response_model=Page[RunOut])
def list_runs(
    ctx: Ctx,
    instance_id: str | None = None,
    solver: str | None = None,
    status_: Annotated[RunStatus | None, Query(alias="status")] = None,
    benchmark_id: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> Page[RunOut]:
    rows, total = ctx.runs.list(
        instance_id=instance_id,
        solver=solver,
        status=status_,
        benchmark_id=benchmark_id,
        offset=offset,
        limit=limit,
    )
    return Page[RunOut](
        items=[RunOut.model_validate(run_out(r)) for r in rows],
        total=total,
        offset=offset,
        limit=limit,
    )


@router.get("/{run_id}", response_model=RunDetail, summary="Status and result")
def get_run(ctx: Ctx, run_id: str) -> RunDetail:
    return run_detail(ctx.runs.get(run_id))


@router.get("/{run_id}/trace", response_model=RunTrace, summary="Optimizer trace")
def get_trace(ctx: Ctx, run_id: str) -> RunTrace:
    run, points = ctx.runs.trace(run_id)
    kind = (run.extras or {}).get("trace_kind")
    return RunTrace(
        run_id=run_id, kind=kind, points=[TracePointOut.model_validate(p) for p in points]
    )


@router.get(
    "/{run_id}/distribution",
    response_model=RunDistribution,
    summary="Top-k bitstring probabilities, each scored against the instance",
)
def get_distribution(
    ctx: Ctx, run_id: str, top_k: Annotated[int, Query(ge=1, le=4096)] = 64
) -> RunDistribution:
    entries = ctx.runs.distribution(run_id, top_k)
    return RunDistribution(
        run_id=run_id,
        entries=[DistributionEntry.model_validate(e) for e in entries],
        total_probability=sum(e["probability"] for e in entries),
    )


@router.post(
    "/{run_id}/cancel",
    response_model=RunOut,
    dependencies=[WriteAccess],
    summary="Cancel a queued or running run",
)
def cancel_run(ctx: Ctx, run_id: str) -> RunOut:
    return RunOut.model_validate(run_out(ctx.runs.cancel(run_id)))
