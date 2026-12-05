"""Benchmark result storage (K-06).

One directory per (experiment name, config hash) — editing a config that changes results
starts a fresh directory automatically, while re-running the same config resumes::

    results/<name>-<hash8>/
        config.yaml        verbatim copy of the experiment file
        manifest.json      config hash, library versions, platform, git commit, progress
        instances/         every instance as JSON (content-addressed, reloadable)
        optima.json        optimum registry (K-04)
        runs.jsonl         append-only run records (one JSON object per line)
        summary.csv/.json  aggregated metrics (bench report)
        figures/           PNG + SVG figures (bench report)
        report.md          human-readable summary (bench report)

``runs.jsonl`` is append-only and flushed per record, so a crash or Ctrl-C loses at most
the runs in flight; a retried run appends a new line and the latest line per ``run_id``
wins.
"""

from __future__ import annotations

import json
import os
import platform
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from core.benchmark.config import ExperimentConfig
from core.utils.hashing import config_hash, library_versions

RunStatus = Literal["ok", "error", "timeout"]


class RunRecord(BaseModel):
    run_id: str
    instance_id: str
    solver: str
    solver_label: str
    seed: int
    params: dict[str, Any] = Field(default_factory=dict)
    config: dict[str, Any] = Field(default_factory=dict)
    instance: dict[str, Any] = Field(default_factory=dict)
    status: RunStatus
    error: str | None = None
    started_at: datetime
    finished_at: datetime
    elapsed_s: float
    metrics: dict[str, Any] = Field(default_factory=dict)
    result: dict[str, Any] | None = None


def run_id(instance_id: str, solver: str, config: dict[str, Any], seed: int) -> str:
    return "run_" + config_hash(
        {"instance": instance_id, "solver": solver, "config": config, "seed": seed}, length=16
    )


def _git_commit(cwd: Path) -> str | None:
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if out.returncode != 0:
        return None
    return out.stdout.strip() or None


class ConfigMismatchError(RuntimeError):
    pass


class BenchmarkStore:
    def __init__(self, directory: Path):
        self.dir = directory
        self.instances_dir = directory / "instances"
        self.figures_dir = directory / "figures"
        self.runs_path = directory / "runs.jsonl"
        self.manifest_path = directory / "manifest.json"
        self.optima_path = directory / "optima.json"

    @staticmethod
    def for_config(config: ExperimentConfig, root: Path) -> BenchmarkStore:
        return BenchmarkStore(root / f"{config.name}-{config.config_hash()[:8]}")

    # ------------------------------------------------------------------ lifecycle

    def initialize(self, config: ExperimentConfig, config_text: str, repo_dir: Path) -> None:
        """Create the directory, or check that an existing one belongs to this config."""
        manifest = self.manifest()
        if manifest and manifest["config_hash"] != config.config_hash():
            raise ConfigMismatchError(
                f"{self.dir} holds results for config hash {manifest['config_hash']}, "
                f"not {config.config_hash()}"
            )
        self.dir.mkdir(parents=True, exist_ok=True)
        self.instances_dir.mkdir(exist_ok=True)
        (self.dir / "config.yaml").write_text(config_text, encoding="utf-8")
        now = datetime.now(UTC).isoformat()
        base = manifest or {"created_at": now, "runs": {}}
        base.update(
            {
                "name": config.name,
                "description": config.description,
                "config_hash": config.config_hash(),
                "updated_at": now,
                "library_versions": dict(library_versions()),
                "platform": {
                    "python": platform.python_version(),
                    "system": platform.platform(),
                    "machine": platform.machine(),
                },
                "git_commit": _git_commit(repo_dir),
            }
        )
        self._write_manifest(base)

    def manifest(self) -> dict[str, Any] | None:
        if not self.manifest_path.is_file():
            return None
        data: dict[str, Any] = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        return data

    def _write_manifest(self, data: dict[str, Any]) -> None:
        # Atomic replace: the API reads the manifest while a benchmark is updating it.
        tmp = self.manifest_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str) + "\n", encoding="utf-8")
        for attempt in range(20):
            try:
                os.replace(tmp, self.manifest_path)
                return
            except PermissionError:  # Windows: a reader holds the file open
                if attempt == 19:
                    raise
                time.sleep(0.01)

    def update_manifest(self, **fields: Any) -> None:
        data = self.manifest() or {}
        data.update(fields, updated_at=datetime.now(UTC).isoformat())
        self._write_manifest(data)

    # ------------------------------------------------------------------ records

    def append(self, record: RunRecord) -> None:
        with self.runs_path.open("a", encoding="utf-8") as fh:
            fh.write(record.model_dump_json() + "\n")
            fh.flush()

    def records(self) -> list[RunRecord]:
        """Latest record per run id (retries supersede earlier attempts)."""
        if not self.runs_path.is_file():
            return []
        latest: dict[str, RunRecord] = {}
        with self.runs_path.open(encoding="utf-8") as fh:
            for raw in fh:
                line = raw.strip()
                if not line:
                    continue
                try:
                    rec = RunRecord.model_validate_json(line)
                except ValueError:
                    continue  # a line torn by a crash mid-write
                latest[rec.run_id] = rec
        return list(latest.values())

    def completed(self, *, include_failed: bool) -> set[str]:
        return {r.run_id for r in self.records() if r.status == "ok" or include_failed}
