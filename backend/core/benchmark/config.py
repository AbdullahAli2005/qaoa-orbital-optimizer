"""Experiment configuration schema (K-01).

An experiment is ``instances × solver variants × seeds``, declared in YAML::

    name: p1_depth_sweep
    seeds: [0, 1, 2, 3, 4]
    instances:
      - kind: p1                      # real conjunction graphs from a snapshot
        snapshot: snap_2026-10-18_celestrak_starlink-shell-sample
        sizes: [8, 10, 12]            # target qubit counts
        extraction_seeds: [0, 1, 2]   # different subgraphs per size
      - kind: synthetic               # random-graph controls
        problem: vertex_cover
        family: erdos_renyi
        sizes: [8, 10, 12]
        seeds: [0, 1, 2]
        params: {p: 0.3}
    solvers:
      - name: qaoa
        label: "qaoa-p{p}"
        config: {optimizer: COBYLA, maxiter: 300}
        grid: {p: [1, 2, 3, 4, 5]}    # cartesian product → one variant per value
      - name: cpsat
        seeds: [0]                    # deterministic: one seed is enough
    options: {workers: 4, timeout_s: 900}

Relative paths (snapshot dirs, instance files, port configs) resolve against the repository
root. :meth:`ExperimentConfig.config_hash` covers everything that changes results — not the
description, report layout or worker count — so editing those keeps resuming the same run.
"""

from __future__ import annotations

import itertools
import re
from pathlib import Path
from typing import Annotated, Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from core.problems.base import ProblemKind
from core.problems.subgraph import Strategy
from core.problems.synthetic import GraphFamily, WeightScheme
from core.utils.hashing import config_hash

_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]*$")


class _Model(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --------------------------------------------------------------------------- instances


class ScreeningSpec(_Model):
    hours: float = Field(default=72.0, gt=0)
    threshold_km: float = Field(default=10.0, gt=0)
    step_s: float = Field(default=30.0, gt=0)


class P1Spec(_Model):
    """P1 vertex-cover instances extracted from one snapshot's conjunction graph."""

    kind: Literal["p1"]
    snapshot: str
    snapshots_dir: str | None = None
    screening: ScreeningSpec = Field(default_factory=ScreeningSpec)
    sizes: list[int] = Field(min_length=1)
    extraction: list[Strategy] = Field(default_factory=lambda: list[Strategy](["bfs"]))
    extraction_seeds: list[int] = Field(default_factory=lambda: [0])
    fuel_jitter: float = Field(default=0.2, ge=0, lt=1)
    cost_seed: int = 0
    penalty_multipliers: list[float] = Field(default_factory=lambda: [2.0])


class P2Spec(_Model):
    """P2 docking-schedule instances from seeded synthetic vehicle scenarios."""

    kind: Literal["p2"]
    ports_file: str = "configs/docking_ports.yaml"
    vehicles: list[int] = Field(default_factory=lambda: [3])
    scenario_seeds: list[int] = Field(default_factory=lambda: [0])
    snapshot: str | None = Field(default=None, description="station element set for lighting")
    snapshots_dir: str | None = None
    stations_file: str | None = "configs/ground_stations.yaml"
    target_qubits: list[int | None] = Field(default_factory=lambda: list[int | None]([None]))
    extraction: Strategy = "bfs"
    penalty_multipliers: list[float] = Field(default_factory=lambda: [2.0])


class SyntheticSpec(_Model):
    kind: Literal["synthetic"]
    problem: ProblemKind
    family: GraphFamily
    sizes: list[int] = Field(min_length=1)
    seeds: list[int] = Field(default_factory=lambda: [0])
    weights: WeightScheme = "uniform_int"
    params: dict[str, int | float] = Field(default_factory=dict)  # ints stay ints (d, m)
    penalty_multipliers: list[float] = Field(default_factory=lambda: [2.0])


class FileSpec(_Model):
    kind: Literal["file"]
    paths: list[str] = Field(min_length=1)


class LibrarySpec(_Model):
    """Instances from a built instance library (``bench library build``), filtered.

    Selection is deterministic (library build order), so every experiment that asks for the
    same slice gets exactly the same instances.
    """

    kind: Literal["library"]
    path: str = Field(description="library directory, e.g. data/library/v1")
    sources: list[str] | None = Field(
        default=None, description="e.g. p1, p2, synthetic:erdos_renyi (None = all)"
    )
    problems: list[ProblemKind] | None = None
    sizes: list[int] | None = None
    max_per_group: int | None = Field(
        default=None, ge=1, description="at most this many per (source, problem, size)"
    )
    penalty_multipliers: list[float] = Field(default_factory=lambda: [2.0])


InstanceSpec = Annotated[
    P1Spec | P2Spec | SyntheticSpec | FileSpec | LibrarySpec, Field(discriminator="kind")
]


# --------------------------------------------------------------------------- solvers


class SolverVariant(_Model):
    solver: str
    label: str
    config: dict[str, Any]
    params: dict[str, Any]  # the grid values that produced this variant
    seeds: list[int] | None


def _short(value: Any) -> str:
    if isinstance(value, dict):
        return "-".join(f"{k}{_short(v)}" for k, v in sorted(value.items()))
    return str(value)


def _deep_merge(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    out = dict(base)
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def _nest(params: dict[str, Any]) -> dict[str, Any]:
    """``{"noise.p2": 0.01}`` → ``{"noise": {"p2": 0.01}}`` (dotted grid keys)."""
    out: dict[str, Any] = {}
    for key, value in params.items():
        node = out
        *parents, leaf = key.split(".")
        for part in parents:
            node = node.setdefault(part, {})
        node[leaf] = value
    return out


class SolverSpec(_Model):
    name: str
    label: str | None = Field(
        default=None,
        description="format string over grid keys; dotted keys use '_' (noise.p2 → {noise_p2})",
    )
    config: dict[str, Any] = Field(default_factory=dict)
    grid: dict[str, list[Any]] = Field(default_factory=dict)
    seeds: list[int] | None = Field(default=None, description="override the experiment seeds")

    @field_validator("grid")
    @classmethod
    def _non_empty(cls, grid: dict[str, list[Any]]) -> dict[str, list[Any]]:
        for key, values in grid.items():
            if not values:
                raise ValueError(f"grid key {key!r} has no values")
        return grid

    def variants(self) -> list[SolverVariant]:
        keys = sorted(self.grid)
        out = []
        for combo in itertools.product(*(self.grid[k] for k in keys)) if keys else [()]:
            params = dict(zip(keys, combo, strict=True))
            config = _deep_merge(self.config, _nest(params))
            if self.label:
                label = self.label.format(
                    **{k.replace(".", "_"): _short(v) for k, v in params.items()}
                )
            else:
                label = "-".join([self.name, *(f"{k}{_short(v)}" for k, v in params.items())])
            out.append(
                SolverVariant(
                    solver=self.name, label=label, config=config, params=params, seeds=self.seeds
                )
            )
        return out


# --------------------------------------------------------------------------- options/report


class Options(_Model):
    workers: int = Field(
        default=1, ge=0, le=256, description="0 = run in-process (no hard timeouts)"
    )
    timeout_s: float = Field(default=900.0, gt=0, description="hard wall-clock limit per run")
    optimum_solver: str = "cpsat"
    optimum_time_limit_s: float = Field(default=300.0, gt=0)
    cross_check_max_qubits: int = Field(default=16, ge=0, le=26)
    store_traces: bool = True
    distribution_top_k: int = Field(default=32, ge=0, le=4096)
    track_optimal_bitstrings: bool = True
    max_instances_per_group: int | None = Field(
        default=None,
        ge=1,
        description="keep at most this many instances per (source, problem, size), in order",
    )


class FigureSpec(_Model):
    name: str
    kind: Literal["line", "box", "bar"] = "line"
    x: str = "n_qubits"
    y: str = "approx_ratio"
    hue: str = "solver_label"
    logy: bool = False
    where: dict[str, Any] = Field(default_factory=dict, description="column == value filters")
    title: str | None = None


class ReportSpec(_Model):
    group_by: list[str] = Field(default_factory=lambda: ["solver_label", "source", "n_qubits"])
    metrics: list[str] | None = None
    figures: list[FigureSpec] | None = None
    bootstrap_samples: int = Field(default=2000, ge=100, le=100_000)


class ExperimentConfig(_Model):
    name: str
    description: str = ""
    seeds: list[int] = Field(default_factory=lambda: [0], min_length=1)
    instances: list[InstanceSpec] = Field(min_length=1)
    solvers: list[SolverSpec] = Field(min_length=1)
    options: Options = Field(default_factory=Options)
    report: ReportSpec = Field(default_factory=ReportSpec)

    @field_validator("name")
    @classmethod
    def _slug(cls, name: str) -> str:
        if not _NAME_RE.match(name):
            raise ValueError("name must be a lowercase slug (a-z, 0-9, '-', '_')")
        return name

    @model_validator(mode="after")
    def _unique_labels(self) -> ExperimentConfig:
        labels = [v.label for v in self.variants()]
        dupes = sorted({x for x in labels if labels.count(x) > 1})
        if dupes:
            raise ValueError(f"duplicate solver labels {dupes}; set distinct 'label's")
        return self

    def variants(self) -> list[SolverVariant]:
        return [v for spec in self.solvers for v in spec.variants()]

    def config_hash(self) -> str:
        """Hash of everything that affects results (not description/report/workers)."""
        data = self.model_dump(mode="json", exclude={"description", "report"})
        data["options"].pop("workers", None)
        return config_hash(data, length=16)


def load_config(path: str | Path) -> tuple[ExperimentConfig, str]:
    """Parse and validate a YAML experiment; returns the model and the raw text."""
    text = Path(path).read_text(encoding="utf-8")
    data = yaml.safe_load(text)
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return ExperimentConfig.model_validate(data), text


def resolve(path: str | None, base_dir: Path) -> Path | None:
    if path is None:
        return None
    p = Path(path)
    return p if p.is_absolute() else base_dir / p
