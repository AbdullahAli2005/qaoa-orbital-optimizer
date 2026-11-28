"""``python -m cli solvers`` and ``python -m cli solve ...`` (classical and quantum solvers)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from app.config import Settings
from core.problems import GraphProblem, load_instance
from core.solvers import (
    Solver,
    SolverError,
    SolveResult,
    approximation_ratio,
    get_solver,
    solver_catalog,
)

DEFAULT_COMPARE = (
    "brute_force",
    "cpsat",
    "pulp_cbc",
    "gurobi",
    "greedy",
    "simulated_annealing",
    "qaoa",
    "cvar_qaoa",
    "warm_start_qaoa",
)


def _parse_settings(pairs: list[str] | None) -> dict[str, Any]:
    """``key=value`` pairs; values are parsed as JSON when possible (numbers, bools, lists)."""
    out: dict[str, Any] = {}
    for pair in pairs or []:
        key, sep, value = pair.partition("=")
        if not sep or not key:
            raise SystemExit(f"error: --set expects key=value, got {pair!r}")
        try:
            out[key] = json.loads(value)
        except json.JSONDecodeError:
            out[key] = value
    return out


def _resolve(ref: str, settings: Settings, instances_dir: Path | None) -> GraphProblem:
    path = Path(ref)
    if not path.is_file():
        path = (instances_dir or settings.instances_dir) / f"{ref}.json"
    if not path.is_file():
        raise SystemExit(f"error: no instance file or id {ref!r}")
    return load_instance(path)


def make_solver(name: str, config: dict[str, Any], settings: Settings) -> Solver[Any]:
    """Build a solver; real IBM hardware gets a Runtime service from ``IBM_QUANTUM_TOKEN``.

    Credentials are passed to the solver object, never stored in its (recorded) config.
    """
    solver = get_solver(name, config)
    cfg = solver.config.model_dump()
    target = str(cfg.get("ibm_backend") or "")
    if cfg.get("backend") == "ibm_runtime" and not target.lower().startswith("fake"):
        from core.solvers.quantum.backends import runtime_service  # noqa: PLC0415

        secret = settings.ibm_quantum_token
        solver.service = runtime_service(secret.get_secret_value() if secret else None)  # type: ignore[attr-defined]
    return solver


def _enabled(settings: Settings) -> dict[str, bool]:
    return {"gurobi": settings.gurobi_enabled}


def _dump(obj: Any, out: Path | None) -> None:
    text = json.dumps(obj, indent=2, default=str)
    if out:
        out.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)


def _solvers(args: argparse.Namespace, settings: Settings) -> int:
    catalog = solver_catalog(enabled_optional=_enabled(settings))
    if args.json:
        print(json.dumps([s.model_dump() for s in catalog], indent=2))
        return 0
    for s in catalog:
        state = "available" if s.available else f"unavailable: {s.reason}"
        limit = f", <= {s.max_qubits} qubits" if s.max_qubits else ""
        print(f"{s.name:20s} {s.family:9s} {state}{limit}")
        print(f"{'':20s} {s.description}")
    return 0


def _row(r: SolveResult, optimum: float | None) -> str:
    ratio = f"{r.approximation_ratio(optimum):.4f}" if optimum is not None else "   -  "
    star = "*" if r.proven_optimal else " "
    return (
        f"{r.solver:20s} {r.status:8s} {r.objective:12.4f}{star} ratio {ratio}  "
        f"feasible {r.feasible!s:5s}  {r.wall_time_s:8.3f}s"
    )


def _solve(args: argparse.Namespace, settings: Settings) -> int:
    problem = _resolve(args.instance, settings, args.instances_dir)
    config = _parse_settings(args.set)

    if not args.compare:
        if not args.solver:
            raise SystemExit("error: give --solver NAME or --compare")
        result = make_solver(args.solver, config, settings).solve(problem, seed=args.seed)
        if args.json or args.out:
            _dump(result.model_dump(mode="json"), args.out)
        else:
            print(repr(problem))
            print(_row(result, result.objective if result.proven_optimal else None))
            print(f"bitstring {result.bitstring}")
        return 0

    available = {s.name for s in solver_catalog(enabled_optional=_enabled(settings)) if s.available}
    names = [n for n in (args.solvers or DEFAULT_COMPARE) if n in available]
    results: list[SolveResult] = []
    skipped: dict[str, str] = {}
    for name in names:
        try:
            results.append(
                make_solver(name, config.get(name, {}), settings).solve(problem, seed=args.seed)
            )
        except SolverError as exc:
            skipped[name] = str(exc)
    proven = [r.objective for r in results if r.proven_optimal]
    optimum = proven[0] if proven else None
    if proven and max(proven) - min(proven) > 1e-6:
        print(f"WARNING: exact solvers disagree on the optimum: {sorted(set(proven))}")
    if args.json or args.out:
        _dump(
            {
                "problem": problem.summary(),
                "optimum": optimum,
                "results": [
                    r.model_dump(mode="json")
                    | {
                        "approximation_ratio": (
                            approximation_ratio(r.objective, optimum, r.sense, feasible=r.feasible)
                            if optimum is not None
                            else None
                        )
                    }
                    for r in results
                ],
                "skipped": skipped,
            },
            args.out,
        )
        return 0
    print(repr(problem))
    print(f"optimum: {optimum if optimum is not None else 'not proven by any solver'}")
    for r in results:
        print(_row(r, optimum))
    for name, reason in skipped.items():
        print(f"{name:20s} skipped: {reason}")
    return 0


def add_parsers(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    solvers = sub.add_parser("solvers", help="list solvers, availability and config")
    solvers.add_argument("--json", action="store_true", help="include config JSON schemas")

    solve = sub.add_parser("solve", help="solve a saved instance with one or all solvers")
    solve.add_argument("instance", help="instance file or id (in data/instances)")
    solve.add_argument("--solver", help="solver name (see `solvers`)")
    solve.add_argument("--compare", action="store_true", help="run every available solver")
    solve.add_argument("--solvers", nargs="+", help="subset for --compare")
    solve.add_argument(
        "--set",
        nargs="+",
        metavar="KEY=VALUE",
        help="solver config; with --compare use solver={...} JSON per solver",
    )
    solve.add_argument("--seed", type=int, default=0)
    solve.add_argument("--instances-dir", type=Path)
    solve.add_argument("--json", action="store_true")
    solve.add_argument("--out", type=Path)


def run(args: argparse.Namespace, settings: Settings) -> int:
    return _solvers(args, settings) if args.command == "solvers" else _solve(args, settings)
