"""Exhaustive enumeration — ground truth for small instances (C-02).

Enumerates all ``2**n`` assignments in vectorized chunks and keeps the best *feasible* one,
i.e. it solves the constrained problem directly (independent of the penalty). It also
records the optimum's degeneracy and the optimal bitstrings, which the benchmark metrics
need for QAOA success probabilities.
"""

from __future__ import annotations

import numpy as np
from pydantic import Field

from core.problems.base import GraphProblem
from core.problems.qubo import array_to_bits, basis_states, index_to_bits
from core.solvers.base import RawSolution, Solver, SolverConfig, TracePoint, register
from core.utils.timing import Timer

HARD_LIMIT = 26


class BruteForceConfig(SolverConfig):
    max_qubits: int = Field(default=22, ge=1, le=HARD_LIMIT)
    chunk_qubits: int = Field(default=18, ge=4, le=22)
    keep_optimal: int = Field(
        default=64, ge=1, le=4096, description="how many optimal bitstrings to keep"
    )
    tolerance: float = Field(default=1e-9, ge=0)


@register
class BruteForceSolver(Solver[BruteForceConfig]):
    name = "brute_force"
    family = "exact"
    description = "Exhaustive enumeration of all 2^n assignments (ground truth, n <= 22)."
    Config = BruteForceConfig
    max_qubits = HARD_LIMIT

    def _limit(self) -> int:
        return int(self.config.max_qubits)  # type: ignore[attr-defined]

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        cfg: BruteForceConfig = self.config  # type: ignore[assignment]
        n = problem.n_qubits
        minimize = problem.sense == "minimize"
        best = np.inf if minimize else -np.inf
        optimal: list[int] = []
        n_optimal = 0
        n_feasible = 0
        trace: list[TracePoint] = []
        size = 1 << min(cfg.chunk_qubits, n)
        with Timer() as timer:
            for k, start in enumerate(range(0, 1 << n, size)):
                states = basis_states(n, start, min(start + size, 1 << n))
                feasible = np.asarray(problem.is_feasible(states))
                n_feasible += int(feasible.sum())
                if not feasible.any():
                    continue
                obj = np.asarray(problem.objective(states), dtype=np.float64)
                obj = np.where(feasible, obj, np.inf if minimize else -np.inf)
                chunk_best = float(np.min(obj) if minimize else np.max(obj))
                improved = (
                    chunk_best < best - cfg.tolerance
                    if minimize
                    else chunk_best > best + cfg.tolerance
                )
                if improved:
                    best, optimal, n_optimal = chunk_best, [], 0
                if abs(chunk_best - best) <= cfg.tolerance:
                    hits = np.flatnonzero(np.abs(obj - best) <= cfg.tolerance)
                    n_optimal += int(hits.size)
                    room = cfg.keep_optimal - len(optimal)
                    optimal += (start + hits[:room]).tolist() if room > 0 else []
                    trace.append(TracePoint(iteration=k, value=best, elapsed_s=timer.elapsed_s))
        x = index_to_bits(optimal[0], n)
        return RawSolution(
            x=x,
            status="optimal",
            proven_optimal=True,
            bound=float(best),
            trace=trace,
            extras={
                "n_states": 1 << n,
                "n_feasible": n_feasible,
                "n_optimal": n_optimal,
                "optimal_bitstrings": [array_to_bits(index_to_bits(i, n)) for i in optimal],
            },
        )
