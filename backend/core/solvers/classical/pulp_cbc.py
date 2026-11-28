"""PuLP + COIN-OR CBC — secondary exact baseline (C-04).

Uses the stable CBC 2.10.3 binary bundled with PuLP 3.x, so no system install is needed.
PuLP 4 removed the bundled binary and rewrote its result API; its replacement
(``pulp[cbc]`` → ``cbcbox``) currently ships a CBC "Devel (unstable)" build, so this project
stays on PuLP 3.x for reproducible baselines (see the decision log). PuLP 3.3 emits
deprecation warnings about that future change; they are silenced here. CBC is a branch-and-cut MILP solver: a different algorithmic
family from CP-SAT, which makes agreement between the two a meaningful cross-check.

CBC is single-threaded by default, and ``threads`` is only passed when explicitly set
above 1: the bundled CBC 2.10.3 hangs or crashes when given ``-threads 1`` on some models
(observed on Windows with an 80-node independent set; the same model solves in ~1 s
without the flag).
"""

from __future__ import annotations

import warnings
from collections.abc import Iterator
from contextlib import contextmanager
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
    register,
)


@contextmanager
def _quiet() -> Iterator[None]:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        yield


class PulpCbcConfig(SolverConfig):
    time_limit_s: float = Field(default=60.0, gt=0)
    threads: int | None = Field(
        default=None,
        ge=2,
        le=64,
        description="parallel threads (unset = CBC's single-threaded default)",
    )
    gap_rel: float = Field(default=0.0, ge=0, le=1, description="relative MIP gap (0 = exact)")
    msg: bool = False


@register
class PulpCbcSolver(Solver[PulpCbcConfig]):
    name = "pulp_cbc"
    family = "exact"
    description = "PuLP with the bundled COIN-OR CBC branch-and-cut MILP solver (exact)."
    Config = PulpCbcConfig

    @classmethod
    def availability(cls) -> tuple[bool, str | None]:
        try:
            import pulp  # noqa: PLC0415
        except ImportError:
            return False, "pulp is not installed"
        cmd = getattr(pulp, "PULP_CBC_CMD", None)
        with _quiet():
            ok = cmd is not None and cmd(msg=False).available()
        if not ok:
            return False, "bundled CBC binary not found (PuLP >= 4 no longer ships it)"
        return True, None

    def _warmup(self) -> None:
        import pulp  # noqa: F401, PLC0415

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        import pulp  # noqa: PLC0415

        cfg: PulpCbcConfig = self.config  # type: ignore[assignment]
        with _quiet():
            return self._solve_cbc(pulp, problem, seed, cfg)

    def _solve_cbc(
        self, pulp: Any, problem: GraphProblem, seed: int, cfg: PulpCbcConfig
    ) -> RawSolution:
        sense = pulp.LpMinimize if problem.sense == "minimize" else pulp.LpMaximize
        model = pulp.LpProblem(f"p_{problem.id}", sense)
        x = [pulp.LpVariable(f"x{i}", cat="Binary") for i in range(problem.n_qubits)]
        model += pulp.lpSum(float(w) * v for w, v in zip(problem.weights, x, strict=True))
        for a, b in problem.edges.tolist():
            if problem.kind == "vertex_cover":
                model += x[a] + x[b] >= 1, f"e_{a}_{b}"
            else:
                model += x[a] + x[b] <= 1, f"e_{a}_{b}"

        cmd = pulp.PULP_CBC_CMD(
            msg=cfg.msg,
            timeLimit=cfg.time_limit_s,
            threads=cfg.threads,
            gapRel=cfg.gap_rel,
            options=[f"randomCbcSeed {seed % 2**31}"],
        )
        model.solve(cmd)
        sol_status = model.sol_status
        if sol_status not in (pulp.LpSolutionOptimal, pulp.LpSolutionIntegerFeasible):
            raise SolverError(
                f"CBC returned {pulp.LpStatus[model.status]} (sol_status {sol_status})"
            )
        status: SolveStatus = "optimal" if sol_status == pulp.LpSolutionOptimal else "timeout"
        values = np.array([round(v.value() or 0.0) for v in x], dtype=np.int8)
        extras: dict[str, Any] = {
            "lp_status": pulp.LpStatus[model.status],
            "solver_objective": pulp.value(model.objective),
            "solution_time_s": getattr(model, "solutionTime", None),
        }
        exact = status == "optimal" and cfg.gap_rel == 0
        return RawSolution(
            x=values,
            status=status,
            proven_optimal=exact,
            bound=float(pulp.value(model.objective)) if exact else None,
            extras=extras,
        )
