"""Schemas for /benchmarks."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas.common import ApiModel

BenchmarkStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class CreateBenchmarkRequest(ApiModel):
    """An experiment config (ARCHITECTURE §8 / docs/benchmarking.md) as YAML text or JSON."""

    config_yaml: str | None = Field(default=None, max_length=200_000)
    config: dict[str, Any] | None = None
    workers: int | None = Field(default=None, ge=0, le=64, description="override options.workers")

    @model_validator(mode="after")
    def _one(self) -> CreateBenchmarkRequest:
        if (self.config_yaml is None) == (self.config is None):
            raise ValueError("provide exactly one of 'config_yaml' or 'config'")
        return self


class BenchmarkOut(ApiModel):
    id: str
    name: str
    config_hash: str
    status: BenchmarkStatus
    n_tasks: int | None
    n_completed: int
    n_failed: int
    progress: float | None
    error: str | None
    results_dir: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class BenchmarkDetail(BenchmarkOut):
    config_yaml: str
    manifest: dict[str, Any] | None


class BenchmarkResults(ApiModel):
    benchmark_id: str
    group_by: list[str]
    n_runs: int
    groups: list[dict[str, Any]]
