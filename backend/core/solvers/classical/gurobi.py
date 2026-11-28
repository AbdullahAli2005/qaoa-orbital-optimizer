"""Gurobi — optional exact baseline behind a feature flag (C-05).

Available when ``gurobipy`` is installed (``uv sync --extra gurobi``) *and* a license works
(the pip wheel includes a size-limited license, enough for this project's instance sizes).
The app additionally hides it unless ``GUROBI_ENABLED=true`` (see ``solver_catalog``).
"""

from __future__ import annotations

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


class GurobiConfig(SolverConfig):
    time_limit_s: float = Field(default=60.0, gt=0)
    threads: int = Field(default=1, ge=1, le=64)
    mip_gap: float = Field(default=0.0, ge=0, le=1)


@register
class GurobiSolver(Solver[GurobiConfig]):
    name = "gurobi"
    family = "exact"
    description = "Gurobi MIP (optional; needs gurobipy + license, GUROBI_ENABLED=true)."
    Config = GurobiConfig

    @classmethod
    def availability(cls) -> tuple[bool, str | None]:
        try:
            import gurobipy as gp  # noqa: PLC0415
        except ImportError:
            return False, "gurobipy is not installed (uv sync --extra gurobi)"
        try:
            env = gp.Env(params={"OutputFlag": 0})
            env.dispose()
        except gp.GurobiError as exc:  # pragma: no cover - license-specific
            return False, f"no usable Gurobi license: {exc}"
        return True, None

    def _warmup(self) -> None:
        import gurobipy  # noqa: F401, PLC0415

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        import gurobipy as gp  # noqa: PLC0415
        from gurobipy import GRB  # noqa: PLC0415

        cfg: GurobiConfig = self.config  # type: ignore[assignment]
        trace: list[TracePoint] = []
        with gp.Env(params={"OutputFlag": 0}) as env, gp.Model(env=env) as model:
            x = model.addVars(problem.n_qubits, vtype=GRB.BINARY, name="x")
            for a, b in problem.edges.tolist():
                if problem.kind == "vertex_cover":
                    model.addConstr(x[a] + x[b] >= 1)
                else:
                    model.addConstr(x[a] + x[b] <= 1)
            model.setObjective(
                gp.quicksum(float(w) * x[i] for i, w in enumerate(problem.weights)),
                GRB.MINIMIZE if problem.sense == "minimize" else GRB.MAXIMIZE,
            )
            model.Params.TimeLimit = cfg.time_limit_s
            model.Params.Threads = cfg.threads
            model.Params.MIPGap = cfg.mip_gap
            model.Params.Seed = seed

            def callback(m: Any, where: int) -> None:
                if where == GRB.Callback.MIPSOL:
                    trace.append(
                        TracePoint(
                            iteration=len(trace),
                            value=m.cbGet(GRB.Callback.MIPSOL_OBJ),
                            elapsed_s=m.cbGet(GRB.Callback.RUNTIME),
                        )
                    )

            model.optimize(callback)
            if model.SolCount == 0:
                raise SolverError(f"Gurobi found no solution (status {model.Status})")
            status: SolveStatus = "optimal" if model.Status == GRB.OPTIMAL else "timeout"
            values = np.array([round(x[i].X) for i in range(problem.n_qubits)], dtype=np.int8)
            return RawSolution(
                x=values,
                status=status,
                proven_optimal=model.Status == GRB.OPTIMAL and cfg.mip_gap == 0,
                bound=float(model.ObjBound),
                trace=trace,
                extras={
                    "gurobi_status": int(model.Status),
                    "node_count": float(model.NodeCount),
                    "runtime_s": float(model.Runtime),
                },
            )
