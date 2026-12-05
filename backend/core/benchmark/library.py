"""Instance library (X-01): one fixed, versioned set of instances for all experiments.

A library is declared in YAML (``configs/library.yaml``) with the same instance specs as an
experiment (P1 from snapshots, P2 docking scenarios, synthetic controls) plus a target count
per (source, problem, size) group::

    name: v1
    per_group: 24
    instances:
      - kind: p1
        snapshot: snap_2026-10-18_celestrak_starlink-shell-sample
        snapshots_dir: backend/tests/fixtures/snapshots
        screening: {hours: 72, threshold_km: 25}
        sizes: [6, 8, 10]
        extraction_seeds: [0, 1, ..., 39]

``build_library`` writes ``<out>/instances/<id>.json``, ``index.json`` (one row per instance
with structural statistics) and ``manifest.json`` (config hash, snapshots with their sha256,
library versions, counts, groups short of the target). Experiments then select slices with
``kind: library`` specs; selection follows build order, so it is reproducible.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field

from core.benchmark.config import FileSpec, P1Spec, P2Spec, SyntheticSpec
from core.problems.base import GraphProblem
from core.utils.hashing import config_hash, library_versions

BuildSpec = P1Spec | P2Spec | SyntheticSpec | FileSpec
GroupKey = tuple[str, str, int]


class LibraryConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    description: str = ""
    per_group: int = Field(default=20, ge=1, description="target instances per group")
    instances: list[P1Spec | P2Spec | SyntheticSpec | FileSpec] = Field(min_length=1)

    def config_hash(self) -> str:
        return config_hash(self.model_dump(mode="json", exclude={"description"}), length=16)


def load_library_config(path: str | Path) -> LibraryConfig:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return LibraryConfig.model_validate(data)


def graph_stats(problem: GraphProblem) -> dict[str, Any]:
    """Structural statistics used to describe real vs random graphs (E5)."""
    g = problem.graph
    degrees = np.array([d for _, d in g.degree()], dtype=float)
    weights = np.asarray(problem.weights, dtype=float)
    return {
        "density": round(nx.density(g), 6),
        "mean_degree": round(float(degrees.mean()), 4) if degrees.size else 0.0,
        "degree_cv": round(float(degrees.std() / degrees.mean()), 4) if degrees.mean() else 0.0,
        "max_degree": int(degrees.max()) if degrees.size else 0,
        "clustering": round(float(nx.average_clustering(g)), 4),
        "components": nx.number_connected_components(g),
        "isolated": int(sum(1 for _, d in g.degree() if d == 0)),
        "weight_cv": round(float(weights.std() / weights.mean()), 4) if weights.mean() else 0.0,
    }


def _group(row: dict[str, Any]) -> GroupKey:
    return (str(row["source"]), str(row["kind"]), int(row["n_qubits"]))


def build_library(
    config: LibraryConfig,
    out_dir: Path,
    *,
    base_dir: Path,
    default_snapshots: Path,
) -> dict[str, Any]:
    """Generate every spec, keep the first ``per_group`` per group, write files; returns manifest."""
    from core.benchmark.config import ExperimentConfig, SolverSpec  # noqa: PLC0415
    from core.benchmark.instances import build_instances  # noqa: PLC0415
    from core.ingestion import SnapshotStore  # noqa: PLC0415
    from core.problems.io import save_instance  # noqa: PLC0415

    # Reuse the experiment instance builders (same specs, same dedupe by content id).
    shim = ExperimentConfig(
        name="library-build",
        instances=list(config.instances),
        solvers=[SolverSpec(name="greedy")],
    )
    instances, warnings = build_instances(
        shim, base_dir=base_dir, default_snapshots=default_snapshots
    )

    counts: Counter[GroupKey] = Counter()
    rows: list[dict[str, Any]] = []
    inst_dir = out_dir / "instances"
    for inst in instances:
        desc = inst.describe()
        key = (desc["source"], desc["kind"], desc["n_qubits"])
        if counts[key] >= config.per_group:
            continue
        counts[key] += 1
        save_instance(inst.problem, inst_dir)
        rows.append({**desc, "index_in_group": counts[key] - 1, **graph_stats(inst.problem)})

    snapshots: dict[str, Any] = {}
    for spec in config.instances:
        snap = getattr(spec, "snapshot", None)
        if not snap:
            continue
        snaps_dir = getattr(spec, "snapshots_dir", None)
        store = SnapshotStore((base_dir / snaps_dir) if snaps_dir else default_snapshots)
        manifest = store.get(snap)
        snapshots[snap] = {
            "source": manifest.source,
            "group": manifest.group,
            "date": str(manifest.date),
            "files": [f.model_dump() for f in manifest.files],
        }

    short = {f"{s}/{k}/n{n}": c for (s, k, n), c in sorted(counts.items()) if c < config.per_group}
    manifest_out = {
        "name": config.name,
        "description": config.description,
        "config_hash": config.config_hash(),
        "built_at": datetime.now(UTC).isoformat(),
        "per_group": config.per_group,
        "n_instances": len(rows),
        "groups": {f"{s}/{k}/n{n}": c for (s, k, n), c in sorted(counts.items())},
        "groups_short_of_target": short,
        "snapshots": snapshots,
        "library_versions": dict(library_versions()),
        "warnings": warnings[:200],
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "index.json").write_text(
        json.dumps(rows, indent=1, default=str) + "\n", encoding="utf-8"
    )
    (out_dir / "manifest.json").write_text(
        json.dumps(manifest_out, indent=2, default=str) + "\n", encoding="utf-8"
    )
    return manifest_out


def load_index(library_dir: Path) -> list[dict[str, Any]]:
    path = library_dir / "index.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"no instance library at {library_dir} — build it with "
            "`python -m cli bench library build configs/library.yaml`"
        )
    rows: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    return rows


def select(
    rows: Iterable[dict[str, Any]],
    *,
    sources: list[str] | None = None,
    problems: list[str] | None = None,
    sizes: list[int] | None = None,
    max_per_group: int | None = None,
) -> list[dict[str, Any]]:
    """Filter index rows; keep the first ``max_per_group`` per group in build order."""
    taken: defaultdict[GroupKey, int] = defaultdict(int)
    out = []
    for row in rows:
        if sources and row["source"] not in sources:
            continue
        if problems and row["kind"] not in problems:
            continue
        if sizes and int(row["n_qubits"]) not in sizes:
            continue
        key = _group(row)
        if max_per_group is not None and taken[key] >= max_per_group:
            continue
        taken[key] += 1
        out.append(row)
    return out
