import networkx as nx
import numpy as np
import pytest
from pydantic import ValidationError

from core.problems.base import GraphProblem, VertexCoverProblem
from core.solvers import (
    SolverError,
    SolveResult,
    SolverUnavailableError,
    approximation_ratio,
    get_solver,
    solver_catalog,
    solver_names,
)
from core.solvers.base import RawSolution, Solver, SolverConfig

TRIANGLE = VertexCoverProblem(nx.cycle_graph(3), [1.0, 2.0, 3.0])


def test_registry() -> None:
    assert solver_names() == [
        "brute_force",
        "cpsat",
        "cvar_qaoa",
        "greedy",
        "gurobi",
        "pulp_cbc",
        "qaoa",
        "simulated_annealing",
        "warm_start_qaoa",
    ]
    with pytest.raises(KeyError, match="unknown solver"):
        get_solver("nope")
    with pytest.raises(ValidationError):
        get_solver("cpsat", {"time_limit": 5})  # typo: unknown keys are rejected
    with pytest.raises(ValidationError):
        get_solver("cpsat", {"time_limit_s": -1})


def test_catalog_and_schemas() -> None:
    catalog = {s.name: s for s in solver_catalog()}
    assert catalog["cpsat"].available and catalog["brute_force"].max_qubits == 26
    assert "time_limit_s" in catalog["cpsat"].config_schema["properties"]
    assert catalog["simulated_annealing"].family == "heuristic"
    assert not catalog["gurobi"].available  # flag off (or not installed)
    assert catalog["gurobi"].reason
    enabled = {s.name: s for s in solver_catalog(enabled_optional={"gurobi": True})}
    installed, _ = get_solver("gurobi").availability()
    assert enabled["gurobi"].available == installed


@pytest.mark.parametrize(
    ("found", "optimum", "sense", "feasible", "expected"),
    [
        (10.0, 8.0, "minimize", True, 0.8),
        (8.0, 8.0, "minimize", True, 1.0),
        (6.0, 8.0, "maximize", True, 0.75),
        (8.0, 8.0, "maximize", True, 1.0),
        (8.0, 8.0, "minimize", False, 0.0),
        (0.0, 0.0, "minimize", True, 1.0),
    ],
)
def test_approximation_ratio(
    found: float, optimum: float, sense: str, feasible: bool, expected: float
) -> None:
    assert approximation_ratio(found, optimum, sense, feasible=feasible) == pytest.approx(expected)  # type: ignore[arg-type]


def test_result_is_scored_by_the_problem_and_serializable() -> None:
    r = get_solver("brute_force").solve(TRIANGLE, seed=3)
    assert r.objective == 3.0 and r.bitstring == "110" and r.feasible and r.proven_optimal
    assert r.qubo_energy == pytest.approx(TRIANGLE.qubo.energy("110"))
    assert r.problem_id == TRIANGLE.id and r.seed == 3 and r.n_qubits == 3
    assert r.config["max_qubits"] == 22
    back = SolveResult.model_validate_json(r.model_dump_json())
    assert back == r
    assert r.approximation_ratio(3.0) == 1.0


class _Bad(Solver[SolverConfig]):
    name = "bad"
    family = "heuristic"
    description = "returns an infeasible solution and claims optimality"
    Config = SolverConfig

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        return RawSolution(
            x=np.zeros(problem.n_qubits, dtype=np.int8), status="optimal", proven_optimal=True
        )


class _Missing(_Bad):
    name = "missing"

    @classmethod
    def availability(cls) -> tuple[bool, str | None]:
        return False, "not installed"


def test_infeasible_claims_are_downgraded() -> None:
    r = _Bad().solve(TRIANGLE)
    assert r.status == "infeasible" and not r.feasible and not r.proven_optimal
    assert r.n_violations == 3 and r.approximation_ratio(3.0) == 0.0


def test_guards() -> None:
    with pytest.raises(SolverUnavailableError, match="not installed"):
        _Missing().solve(TRIANGLE)
    with pytest.raises(ValueError):
        _Bad().solve(TRIANGLE, seed=-1)
    big = VertexCoverProblem(nx.path_graph(10), np.ones(10))
    with pytest.raises(SolverError, match="at most 8"):
        get_solver("brute_force", {"max_qubits": 8}).solve(big)
