"""Penalty selection and validation (P-08).

**Bound.** For both problem types, ``P > max_i w_i`` guarantees that every QUBO minimizer is
feasible:

- *Vertex cover:* if edge ``(i, j)`` is uncovered, setting ``x_i = 1`` adds ``c_i`` to the
  cost but removes at least ``P`` of penalty (no other edge can become uncovered), so the
  energy strictly drops when ``P > c_i``.
- *Independent set:* if ``x_a = x_b = 1`` on an edge, clearing ``x_a`` loses ``w_a`` of
  objective but removes at least ``P`` of penalty, so the energy strictly drops when
  ``P > w_a``.

Hence a minimizer has no violations, and its energy equals the constrained objective (VC) or
its negation (MIS), so the QUBO optimum *is* the constrained optimum.

**Choice.** Larger penalties keep feasibility but flatten the objective landscape relative
to the constraint terms, which tends to hurt QAOA. The default is ``2 × max weight``;
experiment E8 sweeps the multiplier. :func:`validate_penalty` checks the guarantee
exhaustively for small instances.
"""

from __future__ import annotations

import numpy as np
from pydantic import BaseModel, ConfigDict

from core.problems.base import GraphProblem
from core.problems.qubo import array_to_bits, basis_states, index_to_bits

BRUTE_FORCE_MAX_QUBITS = 22


def select_penalty(problem: GraphProblem, multiplier: float = 2.0) -> float:
    """``multiplier × max weight``; ``multiplier`` must exceed 1 to keep the guarantee."""
    if multiplier <= 1.0:
        raise ValueError("multiplier must be > 1 for the feasibility guarantee")
    return multiplier * problem.penalty_lower_bound()


def with_penalty(problem: GraphProblem, penalty: float) -> GraphProblem:
    """Same instance, different penalty (e.g. for the E8 sweep)."""
    return type(problem)(
        problem.graph,
        penalty=penalty,
        penalty_multiplier=penalty / problem.penalty_lower_bound(),
        name=problem.name,
        metadata=problem.metadata,
        constant=problem.constant,
    )


class PenaltyReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    penalty: float
    lower_bound: float
    satisfies_bound: bool
    checked_exhaustively: bool
    constrained_optimum: float | None = None
    qubo_optimum_objective: float | None = None
    n_qubo_minimizers: int | None = None
    all_minimizers_feasible: bool | None = None
    optimal_bitstrings: list[str] | None = None
    min_feasibility_gap: float | None = None  # lowest infeasible energy − QUBO minimum

    @property
    def valid(self) -> bool:
        if self.checked_exhaustively:
            return bool(self.all_minimizers_feasible) and (
                self.constrained_optimum == self.qubo_optimum_objective
            )
        return self.satisfies_bound


def validate_penalty(
    problem: GraphProblem, *, exhaustive: bool | None = None, atol: float = 1e-9
) -> PenaltyReport:
    """Check the penalty: the bound always, plus exhaustive enumeration for small ``n``."""
    bound = problem.penalty_lower_bound()
    base = {
        "penalty": problem.penalty,
        "lower_bound": bound,
        "satisfies_bound": problem.penalty > bound,
    }
    if exhaustive is None:
        exhaustive = problem.n_qubits <= BRUTE_FORCE_MAX_QUBITS
    if not exhaustive:
        return PenaltyReport(**base, checked_exhaustively=False)

    n = problem.n_qubits
    pick_best = np.min if problem.sense == "minimize" else np.max
    best_feasible: float | None = None
    e_min = np.inf
    minimizers: list[int] = []
    feasible_at_min: list[bool] = []
    min_infeasible = np.inf
    for start, energies in problem.qubo.iter_energies():
        states = basis_states(n, start, start + energies.size)
        feasible = np.asarray(problem.is_feasible(states))
        if feasible.any():
            chunk_best = float(pick_best(np.asarray(problem.objective(states))[feasible]))
            if best_feasible is None or problem.better(chunk_best, best_feasible):
                best_feasible = chunk_best
        if (~feasible).any():
            min_infeasible = min(min_infeasible, float(np.min(energies[~feasible])))
        chunk_min = float(np.min(energies))
        if chunk_min < e_min - atol:  # new minimum: forget earlier ties
            e_min, minimizers, feasible_at_min = chunk_min, [], []
        if chunk_min <= e_min + atol:
            hits = np.flatnonzero(energies <= e_min + atol)
            minimizers += (start + hits).tolist()
            feasible_at_min += feasible[hits].tolist()

    best_states = np.array([index_to_bits(k, n) for k in minimizers[:16]])
    return PenaltyReport(
        **base,
        checked_exhaustively=True,
        constrained_optimum=best_feasible,
        qubo_optimum_objective=float(np.asarray(problem.objective(best_states[:1]))[0]),
        n_qubo_minimizers=len(minimizers),
        all_minimizers_feasible=all(feasible_at_min),
        optimal_bitstrings=[array_to_bits(x) for x in best_states],
        min_feasibility_gap=(min_infeasible - e_min) if np.isfinite(min_infeasible) else None,
    )
