"""Expand instance specs into concrete problems (deduplicated by content id)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.benchmark.config import (
    ExperimentConfig,
    FileSpec,
    InstanceSpec,
    LibrarySpec,
    P1Spec,
    P2Spec,
    SyntheticSpec,
    resolve,
)
from core.problems.base import GraphProblem, ProblemBuildError
from core.problems.penalty import with_penalty


@dataclass
class BenchInstance:
    problem: GraphProblem
    source: str  # "p1", "p2", "synthetic:<family>", "file"
    params: dict[str, Any] = field(default_factory=dict)

    @property
    def id(self) -> str:
        return self.problem.id

    def describe(self) -> dict[str, Any]:
        return {
            "instance_id": self.id,
            "source": self.source,
            "kind": self.problem.kind,
            "n_qubits": self.problem.n_qubits,
            "n_edges": self.problem.n_edges,
            "penalty": self.problem.penalty,
            "penalty_multiplier": round(
                self.problem.penalty / self.problem.penalty_lower_bound(), 6
            ),
            **{f"inst.{k}": v for k, v in self.params.items()},
        }


def _penalized(problem: GraphProblem, multiplier: float) -> GraphProblem:
    target = multiplier * problem.penalty_lower_bound()
    return problem if abs(target - problem.penalty) < 1e-12 else with_penalty(problem, target)


def _p1(
    spec: P1Spec, base_dir: Path, default_snapshots: Path, warnings: list[str]
) -> list[BenchInstance]:
    from core.ingestion import Catalog, SnapshotStore  # noqa: PLC0415 - heavy imports
    from core.orbital import ScreeningConfig, screen  # noqa: PLC0415
    from core.problems.collision_avoidance import (  # noqa: PLC0415
        P1Config,
        build_collision_avoidance,
    )
    from core.problems.cost_model import CostModel  # noqa: PLC0415

    store = SnapshotStore(resolve(spec.snapshots_dir, base_dir) or default_snapshots)
    catalog = Catalog.from_snapshot(store, spec.snapshot)
    ref = catalog.reference_epoch
    assert ref is not None
    screening = screen(
        catalog,
        ScreeningConfig(
            start=ref.replace(microsecond=0),
            duration_hours=spec.screening.hours,
            threshold_km=spec.screening.threshold_km,
            step_s=spec.screening.step_s,
        ),
    )
    out = []
    for size in spec.sizes:
        for strategy in spec.extraction:
            seeds = spec.extraction_seeds if strategy == "bfs" else spec.extraction_seeds[:1]
            for seed in seeds:
                cfg = P1Config(
                    cost_model=CostModel(fuel_jitter=spec.fuel_jitter, seed=spec.cost_seed),
                    target_qubits=size,
                    extraction=strategy,
                    extraction_seed=seed if strategy == "bfs" else None,
                )
                try:
                    base = build_collision_avoidance(
                        screening, catalog, cfg, snapshot_id=spec.snapshot
                    )
                except ProblemBuildError as exc:
                    warnings.append(f"p1 size={size} {strategy}/{seed}: {exc}")
                    continue
                for mult in spec.penalty_multipliers:
                    out.append(
                        BenchInstance(
                            _penalized(base, mult),
                            "p1",
                            {
                                "snapshot": spec.snapshot,
                                "target_qubits": size,
                                "extraction": strategy,
                                "extraction_seed": seed,
                            },
                        )
                    )
    return out


def _p2(
    spec: P2Spec, base_dir: Path, default_snapshots: Path, warnings: list[str]
) -> list[BenchInstance]:
    from core.ingestion import Catalog, SnapshotStore  # noqa: PLC0415
    from core.orbital import load_ground_stations  # noqa: PLC0415
    from core.problems.docking import (  # noqa: PLC0415
        P2Config,
        SlotAvailability,
        build_docking_schedule,
    )
    from core.problems.scenarios import generate_vehicles, load_docking_config  # noqa: PLC0415

    ports_path = resolve(spec.ports_file, base_dir)
    assert ports_path is not None
    config = load_docking_config(ports_path)
    if spec.snapshot:
        store = SnapshotStore(resolve(spec.snapshots_dir, base_dir) or default_snapshots)
        station = Catalog.from_snapshot(store, spec.snapshot).get(config.station.norad_id)
        if station is None:
            raise ValueError(f"station {config.station.norad_id} not in {spec.snapshot}")
        stations_path = resolve(spec.stations_file, base_dir)
        stations = load_ground_stations(stations_path) if stations_path else []
        availability = SlotAvailability.from_orbit(
            config, station.tle, station.tle.epoch.replace(second=0, microsecond=0), stations
        )
    else:
        from datetime import UTC, datetime  # noqa: PLC0415

        availability = SlotAvailability.unconstrained(config, datetime(2026, 1, 1, tzinfo=UTC))
    out = []
    for n_vehicles in spec.vehicles:
        for seed in spec.scenario_seeds:
            vehicles = generate_vehicles(config, n_vehicles, seed)
            for target in spec.target_qubits:
                try:
                    base = build_docking_schedule(
                        config,
                        vehicles,
                        availability,
                        P2Config(target_qubits=target, extraction=spec.extraction),
                    )
                except ProblemBuildError as exc:
                    warnings.append(f"p2 vehicles={n_vehicles} seed={seed}: {exc}")
                    continue
                for mult in spec.penalty_multipliers:
                    out.append(
                        BenchInstance(
                            _penalized(base, mult),
                            "p2",
                            {
                                "vehicles": n_vehicles,
                                "scenario_seed": seed,
                                "target_qubits": target,
                                "lighting": availability.source,
                            },
                        )
                    )
    return out


def _synthetic(spec: SyntheticSpec) -> list[BenchInstance]:
    from core.problems.synthetic import synthetic_problem  # noqa: PLC0415

    out = []
    for n in spec.sizes:
        for seed in spec.seeds:
            base = synthetic_problem(
                spec.problem, spec.family, n, seed=seed, weights=spec.weights, **spec.params
            )
            for mult in spec.penalty_multipliers:
                out.append(
                    BenchInstance(
                        _penalized(base, mult),
                        f"synthetic:{spec.family}",
                        {
                            "family": spec.family,
                            "graph_seed": seed,
                            **{f"graph_{k}": v for k, v in spec.params.items()},
                        },
                    )
                )
    return out


def _files(spec: FileSpec, base_dir: Path) -> list[BenchInstance]:
    from core.problems.io import load_instance  # noqa: PLC0415

    out = []
    for raw in spec.paths:
        path = resolve(raw, base_dir)
        assert path is not None
        problem = load_instance(path)
        out.append(BenchInstance(problem, "file", {"path": str(raw)}))
    return out


def _library(spec: LibrarySpec, base_dir: Path) -> list[BenchInstance]:
    from core.benchmark.library import load_index, select  # noqa: PLC0415
    from core.problems.io import load_instance  # noqa: PLC0415

    library_dir = resolve(spec.path, base_dir)
    assert library_dir is not None
    rows = select(
        load_index(library_dir),
        sources=spec.sources,
        problems=list(spec.problems) if spec.problems else None,
        sizes=spec.sizes,
        max_per_group=spec.max_per_group,
    )
    out = []
    for row in rows:
        base = load_instance(library_dir / "instances" / f"{row['instance_id']}.json")
        params = {k[5:]: v for k, v in row.items() if k.startswith("inst.")}
        params["library"] = spec.path
        for mult in spec.penalty_multipliers:
            out.append(BenchInstance(_penalized(base, mult), str(row["source"]), params))
    return out


def _cap_per_group(instances: list[BenchInstance], cap: int | None) -> list[BenchInstance]:
    """Keep the first ``cap`` instances per (source, problem, size, penalty multiplier)."""
    if cap is None:
        return instances
    taken: dict[tuple[str, str, int, float], int] = {}
    out = []
    for inst in instances:
        d = inst.describe()
        key = (inst.source, inst.problem.kind, inst.problem.n_qubits, d["penalty_multiplier"])
        if taken.get(key, 0) < cap:
            taken[key] = taken.get(key, 0) + 1
            out.append(inst)
    return out


def build_instances(
    config: ExperimentConfig, *, base_dir: Path, default_snapshots: Path
) -> tuple[list[BenchInstance], list[str]]:
    """All instances of an experiment (first occurrence wins on duplicate ids) + warnings."""
    warnings: list[str] = []
    seen: dict[str, BenchInstance] = {}
    for spec in config.instances:
        built = _build(spec, base_dir, default_snapshots, warnings)
        for inst in built:
            if inst.id in seen:
                continue
            seen[inst.id] = inst
    return _cap_per_group(list(seen.values()), config.options.max_instances_per_group), warnings


def _build(
    spec: InstanceSpec, base_dir: Path, default_snapshots: Path, warnings: list[str]
) -> list[BenchInstance]:
    if isinstance(spec, P1Spec):
        return _p1(spec, base_dir, default_snapshots, warnings)
    if isinstance(spec, P2Spec):
        return _p2(spec, base_dir, default_snapshots, warnings)
    if isinstance(spec, SyntheticSpec):
        return _synthetic(spec)
    if isinstance(spec, LibrarySpec):
        return _library(spec, base_dir)
    return _files(spec, base_dir)
