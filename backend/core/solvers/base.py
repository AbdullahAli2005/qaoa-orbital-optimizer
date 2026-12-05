"""Solver interface, result model and registry (C-01).

Every solver — exact, heuristic or (Phase 5) quantum — implements the same contract::

    result = get_solver("cpsat", {"time_limit_s": 30}).solve(problem, seed=7)

and returns a :class:`SolveResult` scored by the problem itself (objective, feasibility, QUBO
energy), so results from different solvers are directly comparable. A run is deterministic
given ``(problem, solver config, seed)`` — all three are recorded in the result.

Objectives are those of the *reduced* problem (P1's forced-maneuver ``constant`` is excluded),
which is what every solver optimizes and what approximation ratios are computed on.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar, Generic, Literal, TypeVar

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.problems.base import GraphProblem, ProblemKind, Sense
from core.problems.qubo import BitArray
from core.utils.timing import Timer

SolverFamily = Literal["exact", "heuristic", "quantum"]
SolveStatus = Literal["optimal", "feasible", "infeasible", "timeout", "error"]


class SolverError(RuntimeError):
    """The solver failed to produce any solution."""


class SolverUnavailableError(SolverError):
    """The solver's backend is not installed, licensed or enabled."""


class SolverConfig(BaseModel):
    """Base for per-solver configuration (validated, immutable, JSON-schema exportable)."""

    model_config = ConfigDict(frozen=True, extra="forbid")


class TracePoint(BaseModel):
    """One step of a solver's progress (best value so far, in problem-objective units
    for exact/heuristic solvers or QUBO energy for samplers — see ``SolveResult.trace_kind``)."""

    model_config = ConfigDict(frozen=True)

    iteration: int
    value: float
    elapsed_s: float


class SolveResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    solver: str
    family: SolverFamily
    problem_id: str
    problem_kind: ProblemKind
    sense: Sense
    n_qubits: int
    status: SolveStatus
    bitstring: str
    objective: float
    feasible: bool
    qubo_energy: float
    n_violations: int
    proven_optimal: bool = False
    bound: float | None = None  # best proven bound on the objective (exact solvers)
    wall_time_s: float
    seed: int
    config: dict[str, Any]
    trace_kind: Literal["objective", "energy"] = "objective"
    trace: list[TracePoint] = Field(default_factory=list)
    distribution: dict[str, float] | None = None  # bitstring → probability (samplers)
    extras: dict[str, Any] = Field(default_factory=dict)

    def approximation_ratio(self, optimum: float) -> float:
        return approximation_ratio(self.objective, optimum, self.sense, feasible=self.feasible)


def approximation_ratio(
    found: float, optimum: float, sense: Sense, *, feasible: bool = True
) -> float:
    """ARCHITECTURE §8.1: ``C*/C`` (minimize) or ``C/C*`` (maximize); infeasible → 0.

    Always in ``[0, 1]`` for a correct optimum; 1 means optimal.
    """
    if not feasible:
        return 0.0
    if sense == "minimize":
        if found <= 0:
            return 1.0 if optimum <= 0 else 0.0
        return optimum / found
    if optimum <= 0:
        return 1.0
    return found / optimum


@dataclass
class RawSolution:
    """What a solver implementation hands back; :meth:`Solver.solve` scores it."""

    x: BitArray
    status: SolveStatus
    proven_optimal: bool = False
    bound: float | None = None
    trace: list[TracePoint] = field(default_factory=list)
    trace_kind: Literal["objective", "energy"] = "objective"
    distribution: dict[str, float] | None = None
    extras: dict[str, Any] = field(default_factory=dict)


C = TypeVar("C", bound=SolverConfig)


class Solver(ABC, Generic[C]):
    """Base class: config validation, availability, timing and result scoring."""

    name: ClassVar[str]
    family: ClassVar[SolverFamily]
    description: ClassVar[str]
    Config: ClassVar[type[SolverConfig]]
    max_qubits: ClassVar[int | None] = None

    progress_callback: Callable[[TracePoint], None] | None = None

    def __init__(self, config: C | Mapping[str, Any] | None = None):
        if isinstance(config, SolverConfig):
            self.config = self.Config.model_validate(config.model_dump())
        else:
            self.config = self.Config.model_validate(dict(config or {}))

    @classmethod
    def availability(cls) -> tuple[bool, str | None]:
        """``(available, reason if not)`` — overridden by solvers with optional backends."""
        return True, None

    @classmethod
    def config_schema(cls) -> dict[str, Any]:
        return cls.Config.model_json_schema()

    def _limit(self) -> int | None:
        return self.max_qubits

    def qubit_limit(self) -> int | None:
        """Largest instance this configured solver accepts (``None`` = unlimited)."""
        return self._limit()

    def solve(self, problem: GraphProblem, seed: int = 0) -> SolveResult:
        ok, reason = self.availability()
        if not ok:
            raise SolverUnavailableError(f"{self.name} is unavailable: {reason}")
        limit = self._limit()
        if limit is not None and problem.n_qubits > limit:
            raise SolverError(
                f"{self.name} supports at most {limit} qubits, got {problem.n_qubits}"
            )
        if not 0 <= seed < 2**31:
            raise ValueError("seed must be in [0, 2**31)")

        self._warmup()  # heavy imports etc. stay out of the measured wall time
        with Timer() as timer:
            raw = self._solve(problem, seed)
        ev = problem.evaluate(np.asarray(raw.x, dtype=np.int8))
        status = raw.status
        if not ev.feasible and status in ("optimal", "feasible"):
            status = "infeasible"
        return SolveResult(
            solver=self.name,
            family=self.family,
            problem_id=problem.id,
            problem_kind=problem.kind,
            sense=problem.sense,
            n_qubits=problem.n_qubits,
            status=status,
            bitstring=ev.bitstring,
            objective=ev.objective,
            feasible=ev.feasible,
            qubo_energy=ev.qubo_energy,
            n_violations=ev.n_violations,
            proven_optimal=raw.proven_optimal and ev.feasible,
            bound=raw.bound,
            wall_time_s=timer.elapsed_s,
            seed=seed,
            config=self.config.model_dump(mode="json"),
            trace_kind=raw.trace_kind,
            trace=raw.trace,
            distribution=raw.distribution,
            extras=raw.extras,
        )

    def _emit(self, point: TracePoint) -> None:
        """Report a trace point live (e.g. to a WebSocket); never breaks the solve."""
        if self.progress_callback is not None:
            try:
                self.progress_callback(point)
            except Exception:  # pragma: no cover - a broken listener must not kill a run
                self.progress_callback = None

    def _warmup(self) -> None:
        """Hook run before timing starts (e.g. importing a heavy backend)."""

    @abstractmethod
    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution: ...


# --------------------------------------------------------------------------- registry

_REGISTRY: dict[str, type[Solver[Any]]] = {}
OPTIONAL_FLAGS: dict[str, str] = {"gurobi": "GUROBI_ENABLED"}

S = TypeVar("S", bound="type[Solver[Any]]")


def register(cls: S) -> S:
    if cls.name in _REGISTRY:
        raise ValueError(f"solver {cls.name!r} registered twice")
    _REGISTRY[cls.name] = cls
    return cls


def solver_names() -> list[str]:
    return sorted(_REGISTRY)


def get_solver(name: str, config: Mapping[str, Any] | SolverConfig | None = None) -> Solver[Any]:
    try:
        cls = _REGISTRY[name]
    except KeyError:
        raise KeyError(f"unknown solver {name!r}; known: {solver_names()}") from None
    return cls(config)


class SolverInfo(BaseModel):
    name: str
    family: SolverFamily
    description: str
    available: bool
    reason: str | None
    max_qubits: int | None
    config_schema: dict[str, Any]


def solver_catalog(*, enabled_optional: Mapping[str, bool] | None = None) -> list[SolverInfo]:
    """Every registered solver with availability (for ``/meta/solvers`` and the CLI).

    Solvers behind a feature flag (``OPTIONAL_FLAGS``, e.g. Gurobi) are reported unavailable
    unless ``enabled_optional[name]`` is true; the app passes its settings here.
    """
    enabled = dict(enabled_optional or {})
    out = []
    for name in solver_names():
        cls = _REGISTRY[name]
        ok, reason = cls.availability()
        if ok and name in OPTIONAL_FLAGS and not enabled.get(name, False):
            ok, reason = False, f"disabled (set {OPTIONAL_FLAGS[name]}=true to enable)"
        out.append(
            SolverInfo(
                name=name,
                family=cls.family,
                description=cls.description,
                available=ok,
                reason=reason,
                max_qubits=cls.max_qubits,
                config_schema=cls.config_schema(),
            )
        )
    return out
