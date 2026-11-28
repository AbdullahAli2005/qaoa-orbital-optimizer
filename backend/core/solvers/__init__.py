"""Solvers: one interface (``Solver.solve(problem, seed) -> SolveResult``) for every method."""

from core.solvers import (
    classical,  # noqa: F401 - registers the classical solvers
    quantum,  # noqa: F401 - registers the QAOA solvers
)
from core.solvers.base import (
    Solver,
    SolverConfig,
    SolverError,
    SolveResult,
    SolverInfo,
    SolverUnavailableError,
    TracePoint,
    approximation_ratio,
    get_solver,
    solver_catalog,
    solver_names,
)

__all__ = [
    "SolveResult",
    "Solver",
    "SolverConfig",
    "SolverError",
    "SolverInfo",
    "SolverUnavailableError",
    "TracePoint",
    "approximation_ratio",
    "get_solver",
    "solver_catalog",
    "solver_names",
]
