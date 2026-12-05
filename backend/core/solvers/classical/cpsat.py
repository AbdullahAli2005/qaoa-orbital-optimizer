"""Google OR-Tools CP-SAT — the primary exact baseline (C-03).

CP-SAT needs integer objective coefficients, so weights are scaled by ``scale`` and
rounded. With the default ``scale = 1e6`` the rounding error of any solution's objective is
at most ``n · 0.5e-6``; the returned objective is always re-evaluated exactly on the
original float weights. ``num_workers = 1`` (default) makes runs deterministic for a seed.

``linearization_level = 2`` (default) adds the full LP relaxation to the single worker. For
these covering/packing models it is decisive: on a 150-node vertex cover the default level
did not even find the optimum in 20 s, while level 2 proves it in ~0.5 s (the multi-worker
portfolio is similarly fast but not deterministic).
"""

from __future__ import annotations

import time
from typing import Any

import numpy as np
from pydantic import Field

from core.problems.base import GraphProblem
from core.solvers.base import (
    RawSolution,
    Solver,
    SolverConfig,
    SolverError,
    SolveStatus,
    TracePoint,
    register,
)


class CpSatConfig(SolverConfig):
    time_limit_s: float = Field(default=60.0, gt=0)
    num_workers: int = Field(
        default=1, ge=1, le=64, description="1 = deterministic; more workers are faster but not"
    )
    linearization_level: int = Field(
        default=2, ge=0, le=2, description="0-2; 2 adds the full LP relaxation"
    )
    scale: float = Field(default=1e6, ge=1, description="weight → integer scaling factor")
    log_search: bool = False


@register
class CpSatSolver(Solver[CpSatConfig]):
    name = "cpsat"
    family = "exact"
    description = "OR-Tools CP-SAT (exact; primary baseline at all sizes)."
    Config = CpSatConfig

    def _warmup(self) -> None:
        from ortools.sat.python import cp_model  # noqa: F401, PLC0415

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        from ortools.sat.python import cp_model  # noqa: PLC0415 - heavy import

        cfg: CpSatConfig = self.config  # type: ignore[assignment]
        model = cp_model.CpModel()
        x = [model.new_bool_var(f"x{i}") for i in range(problem.n_qubits)]
        for a, b in problem.edges.tolist():
            if problem.kind == "vertex_cover":
                model.add_bool_or([x[a], x[b]])
            else:
                model.add_at_most_one([x[a], x[b]])
        coeffs = [round(w * cfg.scale) for w in problem.weights]
        objective = sum(c * v for c, v in zip(coeffs, x, strict=True))
        if problem.sense == "minimize":
            model.minimize(objective)
        else:
            model.maximize(objective)

        trace: list[TracePoint] = []
        start = time.perf_counter()
        emit = self._emit

        class Recorder(cp_model.CpSolverSolutionCallback):
            def on_solution_callback(self) -> None:
                point = TracePoint(
                    iteration=len(trace),
                    value=self.objective_value / cfg.scale,
                    elapsed_s=time.perf_counter() - start,
                )
                trace.append(point)
                emit(point)

        solver = cp_model.CpSolver()
        solver.parameters.max_time_in_seconds = cfg.time_limit_s
        solver.parameters.num_workers = cfg.num_workers
        solver.parameters.random_seed = seed
        solver.parameters.linearization_level = cfg.linearization_level
        solver.parameters.log_search_progress = cfg.log_search
        code = solver.solve(model, Recorder())

        if code not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            raise SolverError(f"CP-SAT returned {solver.status_name(code)}")
        status: SolveStatus = "optimal" if code == cp_model.OPTIMAL else "timeout"
        values = np.array([solver.value(v) for v in x], dtype=np.int8)
        extras: dict[str, Any] = {
            "status_name": solver.status_name(code),
            "scaled_objective": solver.objective_value,
            "max_rounding_error": problem.n_qubits * 0.5 / cfg.scale,
            "num_branches": solver.num_branches,
            "num_conflicts": solver.num_conflicts,
            "solver_wall_time_s": solver.wall_time,
        }
        return RawSolution(
            x=values,
            status=status,
            proven_optimal=code == cp_model.OPTIMAL,
            bound=solver.best_objective_bound / cfg.scale,
            trace=trace,
            extras=extras,
        )
