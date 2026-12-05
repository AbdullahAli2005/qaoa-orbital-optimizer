"""/instances (B-07)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Query, Response, status

from app.db.models import Instance
from app.deps import Ctx, WriteAccess
from app.schemas.common import Page
from app.schemas.instances import (
    CreateInstanceRequest,
    InstanceDetail,
    InstanceOut,
    OptimumOut,
    QuboOut,
)

router = APIRouter(prefix="/instances", tags=["instances"])


def detail(row: Instance) -> InstanceDetail:
    from core.problems.base import problem_from_dict  # noqa: PLC0415

    problem = problem_from_dict(row.problem)
    return InstanceDetail.model_validate(
        {
            **InstanceOut.model_validate(row).model_dump(),
            "params": row.params or {},
            "summary": problem.summary(),
            "graph": row.problem["graph"],
            "metadata": problem.metadata,
            "optimum": OptimumOut.model_validate(row.optimum) if row.optimum else None,
        }
    )


@router.post(
    "",
    response_model=InstanceDetail,
    status_code=status.HTTP_201_CREATED,
    dependencies=[WriteAccess],
    summary="Generate (real P1/P2, synthetic) or upload an instance; 200 if it exists",
)
def create_instance(ctx: Ctx, req: CreateInstanceRequest, response: Response) -> InstanceDetail:
    row, created = ctx.instances.create(req)
    if not created:
        response.status_code = status.HTTP_200_OK
    return detail(row)


@router.get("", response_model=Page[InstanceOut])
def list_instances(
    ctx: Ctx,
    kind: Literal["vertex_cover", "max_independent_set"] | None = None,
    source: str | None = None,
    min_qubits: Annotated[int | None, Query(ge=1)] = None,
    max_qubits: Annotated[int | None, Query(ge=1)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=500)] = 50,
) -> Page[InstanceOut]:
    rows, total = ctx.instances.list(
        kind=kind,
        source=source,
        min_qubits=min_qubits,
        max_qubits=max_qubits,
        offset=offset,
        limit=limit,
    )
    return Page[InstanceOut](
        items=[InstanceOut.model_validate(r) for r in rows], total=total, offset=offset, limit=limit
    )


@router.get("/{instance_id}", response_model=InstanceDetail)
def get_instance(ctx: Ctx, instance_id: str) -> InstanceDetail:
    return detail(ctx.instances.get(instance_id))


@router.get(
    "/{instance_id}/qubo",
    response_model=QuboOut,
    summary="QUBO matrix terms and Ising Hamiltonian terms",
)
def get_qubo(ctx: Ctx, instance_id: str) -> QuboOut:
    return QuboOut.model_validate(ctx.instances.qubo(instance_id))


@router.post(
    "/{instance_id}/optimum",
    response_model=OptimumOut,
    dependencies=[WriteAccess],
    summary="Compute (or recompute) the exact optimum",
)
def compute_optimum(ctx: Ctx, instance_id: str, force: bool = False) -> OptimumOut:
    ctx.instances.get(instance_id)
    return OptimumOut.model_validate(ctx.instances.ensure_optimum(instance_id, force=force))


@router.delete(
    "/{instance_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[WriteAccess],
    summary="Delete an instance and its runs",
)
def delete_instance(ctx: Ctx, instance_id: str) -> Response:
    ctx.instances.delete(instance_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
