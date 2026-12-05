"""E7 hardware sanity check: ideal vs noisy simulation vs device for one instance (Q-12, X-08).

QAOA angles are optimized on the exact simulator once; the *same* circuit is then sampled
(1) exactly, (2) on an Aer model of the device (calibrated noise + coupling map) and (3) on
the device through Qiskit Runtime — or, in a dry run, on its local fake twin through the
identical code path. Only step 3 uses IBM Quantum time.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from core.problems.base import GraphProblem
from core.solvers import Solver, SolveResult, get_solver

SolverFactory = Callable[[str, dict[str, Any]], Solver[Any]]


def tv_distance(a: dict[str, float], b: dict[str, float]) -> float:
    keys = set(a) | set(b)
    return 0.5 * sum(abs(a.get(k, 0.0) - b.get(k, 0.0)) for k in keys)


def summarize(r: SolveResult, optimum: float) -> dict[str, Any]:
    e = r.extras
    return {
        "backend": e["backend"],
        "solution": r.bitstring,
        "objective": r.objective,
        "approximation_ratio": r.approximation_ratio(optimum),
        "success_probability": e["success_probability"],
        "feasible_probability": e["feasible_probability"],
        "expected_energy": e["expected_energy"],
        "most_probable": e["most_probable"],
        "circuit": e.get("circuit"),
        "wall_time_s": r.wall_time_s,
    }


def fake_twin(device: str) -> str:
    return device if device.lower().startswith("fake") else f"fake_{device.removeprefix('ibm_')}"


def hardware_check(
    problem: GraphProblem,
    *,
    device: str = "fake_brisbane",
    real: bool = False,
    p: int = 2,
    shots: int = 4000,
    seed: int = 7,
    device_solver: SolverFactory | None = None,
) -> dict[str, Any]:
    """Run the three-way comparison; ``device_solver`` attaches IBM credentials for real runs."""
    if real and device.lower().startswith("fake"):
        raise ValueError("a real run needs a real device name, e.g. ibm_brisbane")
    if not real and not device.lower().startswith("fake"):
        raise ValueError("dry runs use a fake_* device; pass real=True for hardware")
    make: SolverFactory = device_solver or get_solver
    optimum = get_solver("brute_force").solve(problem).objective
    common = {"p": p, "final_shots": shots, "optimize_on": "statevector"}
    runs = {
        "ideal": get_solver(
            "qaoa", {**common, "backend": "statevector", "optimize_on": None}
        ).solve(problem, seed=seed),
        "noisy_sim": get_solver(
            "qaoa", {**common, "backend": "fake_backend", "fake_backend": fake_twin(device)}
        ).solve(problem, seed=seed),
        "device": make("qaoa", {**common, "backend": "ibm_runtime", "ibm_backend": device}).solve(
            problem, seed=seed
        ),
    }
    return {
        "instance": problem.summary(),
        "device": device,
        "p": p,
        "shots": shots,
        "seed": seed,
        "optimum": optimum,
        "mode": "hardware" if real else "dry run (local fake device)",
        "optimal_angles": {
            "gammas": runs["ideal"].extras["optimal_gammas"],
            "betas": runs["ideal"].extras["optimal_betas"],
        },
        "runs": {k: summarize(v, optimum) for k, v in runs.items()},
        "tv_distance_noisy_sim_vs_device": tv_distance(
            runs["noisy_sim"].distribution or {}, runs["device"].distribution or {}
        ),
        "tv_distance_ideal_vs_device": tv_distance(
            runs["ideal"].distribution or {}, runs["device"].distribution or {}
        ),
    }
