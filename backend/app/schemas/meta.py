"""Schemas for /health and /meta."""

from __future__ import annotations

from typing import Any, Literal

from app.schemas.common import ApiModel


class Health(ApiModel):
    status: Literal["ok", "degraded"]
    version: str
    database: Literal["ok", "error"]
    job_executor: str
    active_runs: int
    active_benchmarks: int
    read_only: bool = False
    versions: dict[str, str | None]


class SolverMeta(ApiModel):
    name: str
    family: Literal["exact", "heuristic", "quantum"]
    description: str
    available: bool
    reason: str | None
    max_qubits: int | None
    config_schema: dict[str, Any]
