"""Schemas for /instances."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import Field

from app.schemas.common import ApiModel


class SyntheticSource(ApiModel):
    source: Literal["synthetic"]
    kind: Literal["vertex_cover", "max_independent_set"] = "vertex_cover"
    family: Literal["erdos_renyi", "regular", "barabasi_albert"] = "erdos_renyi"
    n: int = Field(default=10, ge=2, le=200)
    seed: int = 0
    weights: Literal["uniform_int", "uniform", "unit"] = "uniform_int"
    params: dict[str, int | float] = Field(default_factory=dict)


class P1Source(ApiModel):
    """Collision-avoidance vertex cover from a snapshot's screened conjunctions."""

    source: Literal["real"]
    kind: Literal["vertex_cover"] = "vertex_cover"
    snapshot_id: str
    window_hours: float = Field(default=72.0, gt=0, le=24 * 14)
    screening_km: float = Field(default=10.0, gt=0, le=200)
    step_s: float = Field(default=30.0, gt=0, le=600)
    target_qubits: int | None = Field(default=None, ge=1, le=200)
    extraction: Literal["bfs", "dense", "component"] = "bfs"
    seed: int | None = Field(default=None, description="extraction seed (bfs)")
    fuel_jitter: float = Field(default=0.2, ge=0, lt=1)
    cost_seed: int = 0


class P2Source(ApiModel):
    """Docking-schedule independent set (synthetic vehicles; optional real lighting)."""

    source: Literal["docking"]
    kind: Literal["max_independent_set"] = "max_independent_set"
    vehicles: int = Field(default=3, ge=1, le=12)
    seed: int = 0
    snapshot_id: str | None = Field(default=None, description="station element set for lighting")
    target_qubits: int | None = Field(default=None, ge=1, le=200)
    require_ground_contact: bool = False


class UploadSource(ApiModel):
    source: Literal["upload"]
    instance: dict[str, Any] = Field(description="a GraphProblem.to_dict() document")


InstanceSource = Annotated[
    SyntheticSource | P1Source | P2Source | UploadSource, Field(discriminator="source")
]


class CreateInstanceRequest(ApiModel):
    spec: InstanceSource
    penalty_multiplier: float | None = Field(
        default=None, gt=0, description="penalty = multiplier * max weight (default 2)"
    )
    compute_optimum: bool = Field(default=True, description="solve exactly right away (n <= 60)")


class OptimumOut(ApiModel):
    solver: str
    objective: float
    bitstring: str | None
    proven_optimal: bool
    n_optimal: int | None
    ground_energy: float | None
    mean_energy: float | None
    penalty_valid: bool | None
    computed_at: datetime


class InstanceOut(ApiModel):
    id: str
    kind: str
    name: str
    source: str
    snapshot_id: str | None
    n_qubits: int
    n_edges: int
    penalty: float
    seed: int | None
    created_at: datetime


class InstanceDetail(InstanceOut):
    params: dict[str, Any]
    summary: dict[str, Any]
    graph: dict[str, Any]
    metadata: dict[str, Any]
    optimum: OptimumOut | None


class QuboOut(ApiModel):
    instance_id: str
    n_qubits: int
    labels: list[str]
    offset: float
    linear: list[float]
    quadratic: list[tuple[int, int, float]]
    ising_offset: float
    ising_terms: list[tuple[list[int], float]]
    penalty: float
