"""Schemas for /runs."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import ApiModel

RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "timeout"]


class CreateRunRequest(ApiModel):
    instance_id: str
    solver: str
    config: dict[str, Any] = Field(default_factory=dict)
    seed: int = Field(default=0, ge=0, lt=2**31)


class RunOut(ApiModel):
    id: str
    instance_id: str
    benchmark_id: str | None
    solver: str
    config: dict[str, Any]
    seed: int
    status: RunStatus
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    wall_time_s: float | None
    bitstring: str | None
    objective: float | None
    feasible: bool | None
    approx_ratio: float | None
    success_prob: float | None
    depth: int | None
    two_qubit_gates: int | None
    n_evals: int | None
    error: str | None


class RunDetail(RunOut):
    result_status: str | None
    metrics: dict[str, Any] | None
    extras: dict[str, Any] | None


class TracePointOut(ApiModel):
    iteration: int
    value: float
    elapsed_s: float


class RunTrace(ApiModel):
    run_id: str
    kind: Literal["objective", "energy"] | None
    points: list[TracePointOut]


class DistributionEntry(ApiModel):
    bitstring: str
    probability: float
    objective: float
    feasible: bool
    optimal: bool | None


class RunDistribution(ApiModel):
    run_id: str
    entries: list[DistributionEntry]
    total_probability: float
