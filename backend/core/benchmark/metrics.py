"""Per-run metrics (K-03), defined identically for every solver family.

=======================  ==================================================================
``approx_ratio``         ``C*/C`` (minimize) or ``C/C*`` (maximize); 0 if infeasible (§8.1).
                         For QAOA this scores the best feasible of ``final_shots`` samples,
                         which saturates at 1 on small instances — see ``expected_ratio``
``expected_ratio``       ratio of *one* sample, averaged over the output distribution
                         (QAOA: exact over the state; samplers: over reads; deterministic
                         solvers: = ``approx_ratio``). The quantum-state quality measure.
``most_probable_ratio``  ratio of the single most likely outcome (QAOA), else ``approx_ratio``
``is_optimal``           the reported solution attains ``C*``
``success_probability``  probability that one *sample* is a constrained-optimal solution:
                         QAOA — exact mass on the optimal bitstrings (tracked); samplers
                         with a full sample distribution (annealing) — fraction of reads;
                         deterministic solvers — 1 if optimal else 0
``feasibility_rate``     probability that one sample is feasible (same conventions)
``energy_gap``           ``(⟨E⟩ − E_ground) / (E_mean − E_ground)``: 0 = all mass on the
                         ground state, 1 = no better than uniform random guessing
``wall_time_s``          solver wall time (excludes imports; see Solver._warmup)
``n_evals``, ``total_shots``, ``two_qubit_gates``, ``depth``  resource counts (quantum)
=======================  ==================================================================

Success probability is measured against the *constrained* optimum, not the QUBO ground
state, so it stays meaningful when a penalty is too small (experiment E8).
"""

from __future__ import annotations

from typing import Any

from core.benchmark.optima import OptimumEntry
from core.problems.base import GraphProblem
from core.solvers.base import SolveResult, approximation_ratio


def _distribution_mass(
    problem: GraphProblem, dist: dict[str, float], optimum: OptimumEntry
) -> tuple[float, float]:
    """(optimal mass, feasible mass) of a bitstring → probability mapping."""
    optimal = feasible = 0.0
    known = set(optimum.optimal_bitstrings or [])
    for bits, prob in dist.items():
        ev = problem.evaluate(bits)
        if ev.feasible:
            feasible += prob
            if bits in known or optimum.is_optimal(ev.objective, True):
                optimal += prob
    return optimal, feasible


def _distribution_ratio(
    problem: GraphProblem, dist: dict[str, float], optimum: OptimumEntry
) -> float:
    total = mass = 0.0
    for bits, prob in dist.items():
        ev = problem.evaluate(bits)
        total += prob * approximation_ratio(
            ev.objective, optimum.objective, problem.sense, feasible=ev.feasible
        )
        mass += prob
    return total / mass if mass else 0.0


def run_metrics(
    result: SolveResult, problem: GraphProblem, optimum: OptimumEntry
) -> dict[str, Any]:
    e = result.extras
    ratio = approximation_ratio(
        result.objective, optimum.objective, result.sense, feasible=result.feasible
    )
    is_optimal = optimum.is_optimal(result.objective, result.feasible)

    expected_ratio: float | None = ratio
    most_probable_ratio: float | None = ratio
    if result.family == "quantum":
        tracked = e.get("tracked_probability")
        success = tracked if tracked is not None else e.get("success_probability")
        feasibility = e.get("feasible_probability")
        expected = e.get("expected_energy")
        expected_ratio = e.get("expected_ratio")
        mp = e.get("most_probable") or {}
        most_probable_ratio = (
            approximation_ratio(
                mp["objective"], optimum.objective, result.sense, feasible=bool(mp.get("feasible"))
            )
            if "objective" in mp
            else None
        )
    elif result.distribution:
        success, feasibility = _distribution_mass(problem, result.distribution, optimum)
        expected = e.get("mean_energy")
        expected_ratio = _distribution_ratio(problem, result.distribution, optimum)
    else:
        success = 1.0 if is_optimal else 0.0
        feasibility = 1.0 if result.feasible else 0.0
        expected = result.qubo_energy

    gap = None
    if (
        expected is not None
        and optimum.ground_energy is not None
        and optimum.mean_energy is not None
        and optimum.mean_energy > optimum.ground_energy
    ):
        gap = (expected - optimum.ground_energy) / (optimum.mean_energy - optimum.ground_energy)

    circuit = e.get("circuit") or {}
    resources = circuit.get("target") or circuit.get("logical") or {}
    return {
        "objective": result.objective,
        "optimum": optimum.objective,
        "feasible": result.feasible,
        "approx_ratio": ratio,
        "expected_ratio": expected_ratio,
        "most_probable_ratio": most_probable_ratio,
        "is_optimal": float(is_optimal),
        "success_probability": success,
        "feasibility_rate": feasibility,
        "energy_gap": gap,
        "expected_energy": expected,
        "wall_time_s": result.wall_time_s,
        "n_evals": e.get("n_evals"),
        "total_shots": e.get("total_shots"),
        "two_qubit_gates": resources.get("two_qubit_gates"),
        "depth": resources.get("depth"),
        "logical_two_qubit_gates": (circuit.get("logical") or {}).get("two_qubit_gates"),
        "status": result.status,
        "proven_optimal": result.proven_optimal,
    }
