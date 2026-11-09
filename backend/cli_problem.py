"""``python -m cli problem ...`` commands (Phase 3: problem formulation & QUBO)."""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np

from app.config import REPO_ROOT, Settings
from core.ingestion import Catalog, SnapshotStore
from core.orbital import ScreeningConfig, load_ground_stations, screen
from core.problems import (
    CostModel,
    GraphProblem,
    P1Config,
    P2Config,
    SlotAvailability,
    build_collision_avoidance,
    build_docking_schedule,
    full_assignment,
    generate_vehicles,
    list_instances,
    load_docking_config,
    load_instance,
    save_instance,
    schedule,
    synthetic_problem,
    validate_penalty,
)
from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem

DEFAULT_PORTS = REPO_ROOT / "configs" / "docking_ports.yaml"
DEFAULT_STATIONS = REPO_ROOT / "configs" / "ground_stations.yaml"
NOMINAL_START = datetime(2026, 1, 1, tzinfo=UTC)


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _finish(problem: GraphProblem, args: argparse.Namespace, settings: Settings) -> int:
    summary = problem.summary()
    saved = None
    if args.save or args.instances_dir:
        saved = save_instance(problem, args.instances_dir or settings.instances_dir)
    if args.json:
        print(
            json.dumps(
                {
                    "summary": summary,
                    "saved": str(saved) if saved else None,
                    "instance": problem.to_dict(),
                },
                indent=2,
                default=str,
            )
        )
        return 0
    print(
        f"{problem.name}: {summary['n_qubits']} qubits, {summary['n_edges']} edges, "
        f"density {summary['density']:.3f}, {summary['components']} component(s)"
    )
    print(
        f"  weights {summary['weight_min']:.3f}..{summary['weight_max']:.3f}, "
        f"penalty {problem.penalty:.3f}, constant {problem.constant:.3f}, id {problem.id}"
    )
    meta = problem.metadata
    if isinstance(problem, VertexCoverProblem) and "forced_maneuvers" in meta:
        print(
            f"  forced maneuvers {len(meta['forced_maneuvers'])}, non-maneuverable "
            f"{len(meta['non_maneuverable'])}, unresolvable pairs {len(meta['unresolvable_pairs'])}"
        )
    if isinstance(problem, MaxIndependentSetProblem) and "n_candidates" in meta:
        print(
            f"  candidates {meta['n_candidates']}, rejected {meta['rejected_candidates']}, "
            f"conflicts {meta['conflicts_by_reason']}"
        )
    if meta.get("extraction"):
        ex = meta["extraction"]
        print(
            f"  extracted with '{ex['strategy']}' from {ex['nodes_before']} nodes "
            f"({ex['edges_dropped']} edges dropped)"
        )
    if saved:
        print(f"saved {saved}")
    return 0


# --------------------------------------------------------------------------- builders


def _p1(args: argparse.Namespace, store: SnapshotStore, settings: Settings) -> int:
    catalog = Catalog.from_snapshot(store, args.snapshot_id)
    ref = catalog.reference_epoch
    assert ref is not None
    result = screen(
        catalog,
        ScreeningConfig(
            start=_utc(args.start) if args.start else ref.replace(microsecond=0),
            duration_hours=args.hours,
            step_s=args.step,
            threshold_km=args.threshold_km,
            primaries=tuple(args.primary) if args.primary else None,
        ),
    )
    config = P1Config(
        cost_model=CostModel(fuel_jitter=args.fuel_jitter, seed=args.cost_seed),
        max_miss_km=args.max_miss_km,
        target_qubits=args.target_qubits,
        extraction=args.extract,
        extraction_seed=args.extract_seed,
        penalty_multiplier=args.penalty_multiplier,
    )
    problem = build_collision_avoidance(result, catalog, config, snapshot_id=args.snapshot_id)
    return _finish(problem, args, settings)


def _p2(args: argparse.Namespace, store: SnapshotStore, settings: Settings) -> int:
    config = load_docking_config(args.ports_file)
    if args.require_ground_contact:
        config = config.model_copy(
            update={
                "arrival_constraints": config.arrival_constraints.model_copy(
                    update={"require_ground_contact": True}
                )
            }
        )
    provenance: dict[str, Any] = {"ports_file": str(args.ports_file), "vehicle_seed": args.seed}
    if args.snapshot_id:
        catalog = Catalog.from_snapshot(store, args.snapshot_id)
        station = catalog.get(args.norad or config.station.norad_id)
        if station is None:
            raise SystemExit(f"error: station NORAD id not in snapshot {args.snapshot_id}")
        start = (
            _utc(args.start) if args.start else station.tle.epoch.replace(second=0, microsecond=0)
        )
        stations = [] if args.no_stations else load_ground_stations(args.stations_file)
        availability = SlotAvailability.from_orbit(config, station.tle, start, stations)
        provenance |= {"snapshot_id": args.snapshot_id, "station_norad": station.norad_id}
    else:
        availability = SlotAvailability.unconstrained(
            config, _utc(args.start) if args.start else NOMINAL_START
        )
    vehicles = generate_vehicles(config, args.vehicles, args.seed)
    problem = build_docking_schedule(
        config,
        vehicles,
        availability,
        P2Config(
            target_qubits=args.target_qubits,
            extraction=args.extract,
            extraction_seed=args.extract_seed,
            penalty_multiplier=args.penalty_multiplier,
        ),
        provenance=provenance,
    )
    return _finish(problem, args, settings)


def _synthetic(args: argparse.Namespace, settings: Settings) -> int:
    kwargs: dict[str, float] = {}
    if args.family == "erdos_renyi":
        kwargs["p"] = args.p
    elif args.family == "regular":
        kwargs["d"] = args.d
    else:
        kwargs["m"] = args.m
    problem = synthetic_problem(
        args.kind,
        args.family,
        args.n,
        seed=args.seed,
        weights=args.weights,
        penalty_multiplier=args.penalty_multiplier,
        **kwargs,
    )
    return _finish(problem, args, settings)


# --------------------------------------------------------------------------- inspection


def _resolve(ref: str, settings: Settings, instances_dir: Path | None) -> Path:
    path = Path(ref)
    if path.is_file():
        return path
    candidate = (instances_dir or settings.instances_dir) / f"{ref}.json"
    if candidate.is_file():
        return candidate
    raise SystemExit(f"error: no instance file or id {ref!r}")


def _show(args: argparse.Namespace, settings: Settings) -> int:
    problem = load_instance(_resolve(args.instance, settings, args.instances_dir))
    out: dict[str, Any] = {"summary": problem.summary(), "metadata": problem.metadata}
    if args.qubo:
        q = problem.qubo
        out["qubo"] = {
            "offset": q.offset,
            "linear": q.linear.tolist(),
            "quadratic": {
                f"{i},{j}": float(q.quadratic[i, j])
                for i, j in zip(*np.nonzero(q.quadratic), strict=True)
            },
        }
    if args.ising:
        ising = problem.ising
        out["ising"] = {
            "offset": ising.offset,
            "terms": [{"qubits": list(t), "coeff": c} for t, c in ising.terms()],
        }
    print(json.dumps(out, indent=2, default=str))
    return 0


def _check(args: argparse.Namespace, settings: Settings) -> int:
    problem = load_instance(_resolve(args.instance, settings, args.instances_dir))
    report = validate_penalty(problem)
    if args.json:
        print(json.dumps(report.model_dump(), indent=2))
        return 0 if report.valid else 1
    print(f"{problem!r}")
    print(
        f"penalty {report.penalty:.4f} vs bound {report.lower_bound:.4f}: "
        f"{'OK' if report.satisfies_bound else 'BELOW BOUND'}"
    )
    if not report.checked_exhaustively:
        print("too many qubits for exhaustive validation (bound check only)")
        return 0 if report.valid else 1
    print(
        f"exhaustive: constrained optimum {report.constrained_optimum:.4f}, QUBO optimum "
        f"objective {report.qubo_optimum_objective:.4f}, {report.n_qubo_minimizers} minimizer(s), "
        f"all feasible: {report.all_minimizers_feasible} -> {'VALID' if report.valid else 'INVALID'}"
    )
    best = report.optimal_bitstrings[0] if report.optimal_bitstrings else None
    if best and isinstance(problem, VertexCoverProblem) and "variables" in problem.metadata:
        plan = full_assignment(problem, best)
        movers = [n for n, m in plan.items() if m]
        print(f"optimal plan: {len(movers)} maneuvers, NORAD {sorted(movers)}")
    elif best and isinstance(problem, MaxIndependentSetProblem) and "vehicles" in problem.metadata:
        for row in schedule(problem, best):
            print(
                f"  {row['vehicle']:5s} {row['kind']:5s} -> {row['port']:7s} "
                f"slots {row['start_slot']:2d}-{row['end_slot']:2d}  w={row['weight']:.2f}"
            )
    elif best:
        print(f"optimal bitstring {best}")
    return 0 if report.valid else 1


def _list(args: argparse.Namespace, settings: Settings) -> int:
    paths = list_instances(args.instances_dir or settings.instances_dir)
    for path in paths:
        data = json.loads(path.read_text(encoding="utf-8"))
        print(
            f"{data['id']}  {data['kind']:19s} n={data['n_qubits']:3d} m={data['n_edges']:4d}  {data['name']}"
        )
    if not paths:
        print("no saved instances")
    return 0


# --------------------------------------------------------------------------- parser


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    prob = sub.add_parser("problem", help="build, inspect and validate problem instances")
    cmds = prob.add_subparsers(dest="problem_command", required=True)

    def output(p: argparse.ArgumentParser) -> None:
        p.add_argument("--penalty-multiplier", type=float, default=2.0)
        p.add_argument("--save", action="store_true", help="save to data/instances")
        p.add_argument("--instances-dir", type=Path)
        p.add_argument("--json", action="store_true")

    def extraction(p: argparse.ArgumentParser) -> None:
        p.add_argument("--target-qubits", type=int)
        p.add_argument("--extract", choices=["bfs", "dense", "component"], default="bfs")
        p.add_argument("--extract-seed", type=int)

    p1 = cmds.add_parser("p1", help="collision-avoidance vertex cover from a snapshot")
    p1.add_argument("snapshot_id")
    p1.add_argument("--start")
    p1.add_argument("--hours", type=float, default=72)
    p1.add_argument("--step", type=float, default=30)
    p1.add_argument("--threshold-km", type=float, default=10.0)
    p1.add_argument("--max-miss-km", type=float)
    p1.add_argument("--primary", type=int, nargs="+")
    p1.add_argument("--fuel-jitter", type=float, default=0.2)
    p1.add_argument("--cost-seed", type=int, default=0)
    extraction(p1)
    output(p1)

    p2 = cmds.add_parser("p2", help="docking schedule independent set (synthetic vehicles)")
    p2.add_argument("--ports-file", type=Path, default=DEFAULT_PORTS)
    p2.add_argument("--vehicles", type=int, default=3)
    p2.add_argument("--seed", type=int, default=0)
    p2.add_argument("--snapshot-id", help="snapshot with the station's element set")
    p2.add_argument("--norad", type=int, help="station NORAD id (default from ports file)")
    p2.add_argument("--start", help="UTC horizon start (default: station TLE epoch)")
    p2.add_argument("--stations-file", type=Path, default=DEFAULT_STATIONS)
    p2.add_argument("--no-stations", action="store_true")
    p2.add_argument("--require-ground-contact", action="store_true")
    extraction(p2)
    output(p2)

    syn = cmds.add_parser("synthetic", help="random-graph control instance")
    syn.add_argument(
        "--kind", choices=["vertex_cover", "max_independent_set"], default="vertex_cover"
    )
    syn.add_argument(
        "--family", choices=["erdos_renyi", "regular", "barabasi_albert"], default="erdos_renyi"
    )
    syn.add_argument("--n", type=int, default=12)
    syn.add_argument("--seed", type=int, default=0)
    syn.add_argument("--p", type=float, default=0.3)
    syn.add_argument("--d", type=int, default=3)
    syn.add_argument("--m", type=int, default=2)
    syn.add_argument("--weights", choices=["uniform_int", "uniform", "unit"], default="uniform_int")
    output(syn)

    show = cmds.add_parser("show", help="print an instance (summary, metadata, QUBO/Ising)")
    show.add_argument("instance", help="path or instance id")
    show.add_argument("--qubo", action="store_true")
    show.add_argument("--ising", action="store_true")
    show.add_argument("--instances-dir", type=Path)

    check = cmds.add_parser("check", help="validate the penalty (exhaustive for n <= 22)")
    check.add_argument("instance", help="path or instance id")
    check.add_argument("--instances-dir", type=Path)
    check.add_argument("--json", action="store_true")

    ls = cmds.add_parser("list", help="list saved instances")
    ls.add_argument("--instances-dir", type=Path)


def run(args: argparse.Namespace, store: SnapshotStore, settings: Settings) -> int:
    match args.problem_command:
        case "p1":
            return _p1(args, store, settings)
        case "p2":
            return _p2(args, store, settings)
        case "synthetic":
            return _synthetic(args, settings)
        case "show":
            return _show(args, settings)
        case "check":
            return _check(args, settings)
        case "list":
            return _list(args, settings)
    raise AssertionError(args.problem_command)
