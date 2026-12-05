"""Optimum registry (K-04): the reference optimum ``C*`` of every benchmark instance.

``C*`` comes from the configured exact solver (CP-SAT by default). For instances up to
``cross_check_max_qubits`` it is cross-checked against brute-force enumeration, which also
supplies the full list of optimal bitstrings (needed for success probabilities). If the two
disagree, the brute-force value is used and the entry is flagged — a disagreement means a
solver bug, so it is surfaced rather than hidden.

For instances small enough to enumerate (n ≤ 24) the QUBO's ground, mean (uniform random
guess) and maximum energies are stored too, for normalized energy metrics, together with
whether the penalty is *valid* (the QUBO ground state is the constrained optimum).
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from pydantic import BaseModel

from core.problems.base import GraphProblem
from core.solvers import get_solver
from core.utils.timing import Timer

ENUMERATE_MAX = 24
OBJECTIVE_TOL = 1e-6


class OptimumEntry(BaseModel):
    instance_id: str
    sense: str
    n_qubits: int
    objective: float
    solver: str
    proven_optimal: bool
    bitstring: str | None = None  # one optimal solution
    cross_checked: bool = False
    cross_check_agrees: bool | None = None
    optimal_bitstrings: list[str] | None = None
    n_optimal: int | None = None
    ground_energy: float | None = None
    mean_energy: float | None = None
    max_energy: float | None = None
    penalty_valid: bool | None = None
    wall_time_s: float
    computed_at: datetime

    def is_optimal(self, objective: float, feasible: bool) -> bool:
        return feasible and abs(objective - self.objective) <= OBJECTIVE_TOL * max(
            1.0, abs(self.objective)
        )


class OptimumRegistry:
    """Persistent map ``instance_id → OptimumEntry`` stored as JSON."""

    def __init__(self, path: Path):
        self.path = path
        self._entries: dict[str, OptimumEntry] = {}
        if path.is_file():
            raw = json.loads(path.read_text(encoding="utf-8"))
            self._entries = {k: OptimumEntry.model_validate(v) for k, v in raw.items()}

    def __contains__(self, instance_id: object) -> bool:
        return instance_id in self._entries

    def __len__(self) -> int:
        return len(self._entries)

    def get(self, instance_id: str) -> OptimumEntry:
        return self._entries[instance_id]

    def save(self) -> None:
        self.path.write_text(
            json.dumps(
                {k: v.model_dump(mode="json") for k, v in sorted(self._entries.items())}, indent=1
            )
            + "\n",
            encoding="utf-8",
        )

    def ensure(
        self,
        problem: GraphProblem,
        *,
        solver: str = "cpsat",
        time_limit_s: float = 300.0,
        cross_check_max_qubits: int = 16,
    ) -> OptimumEntry:
        if problem.id in self._entries:
            return self._entries[problem.id]
        with Timer() as timer:
            entry = compute_optimum(
                problem,
                solver=solver,
                time_limit_s=time_limit_s,
                cross_check_max_qubits=cross_check_max_qubits,
            )
        entry = entry.model_copy(update={"wall_time_s": timer.elapsed_s})
        self._entries[problem.id] = entry
        self.save()
        return entry


def compute_optimum(
    problem: GraphProblem,
    *,
    solver: str = "cpsat",
    time_limit_s: float = 300.0,
    cross_check_max_qubits: int = 16,
) -> OptimumEntry:
    config: dict[str, Any] = {"time_limit_s": time_limit_s} if solver != "brute_force" else {}
    exact = get_solver(solver, config).solve(problem, seed=0)
    objective, proven = exact.objective, exact.proven_optimal
    fields: dict[str, Any] = {"bitstring": exact.bitstring}

    if problem.n_qubits <= cross_check_max_qubits:
        truth = get_solver("brute_force", {"max_qubits": 26, "keep_optimal": 4096}).solve(problem)
        agrees = abs(truth.objective - objective) <= max(
            OBJECTIVE_TOL, 2 * float(exact.extras.get("max_rounding_error", 0.0))
        )
        fields.update(
            cross_checked=True,
            cross_check_agrees=agrees,
            optimal_bitstrings=truth.extras["optimal_bitstrings"],
            n_optimal=truth.extras["n_optimal"],
        )
        objective, proven = truth.objective, True

    if problem.n_qubits <= ENUMERATE_MAX:
        energies = problem.qubo.all_energies()
        ground = float(np.min(energies))
        target = objective if problem.sense == "minimize" else -objective
        fields.update(
            ground_energy=ground,
            mean_energy=float(np.mean(energies)),
            max_energy=float(np.max(energies)),
            penalty_valid=bool(abs(ground - target) <= 1e-6 * max(1.0, abs(target))),
        )

    return OptimumEntry(
        instance_id=problem.id,
        sense=problem.sense,
        n_qubits=problem.n_qubits,
        objective=objective,
        solver=solver,
        proven_optimal=proven,
        wall_time_s=0.0,
        computed_at=datetime.now(UTC),
        **fields,
    )
