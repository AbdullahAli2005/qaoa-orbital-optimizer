"""P-10: for random small graphs, the penalty QUBO optimum equals the constrained optimum."""

import networkx as nx
import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem
from core.problems.penalty import validate_penalty
from core.problems.qubo import basis_states


@st.composite
def instances(draw):  # type: ignore[no-untyped-def]
    n = draw(st.integers(2, 12))
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    edges = draw(st.lists(st.sampled_from(pairs), min_size=1, max_size=len(pairs), unique=True))
    weights = draw(st.lists(st.floats(0.1, 10.0, allow_nan=False), min_size=n, max_size=n))
    multiplier = draw(st.floats(1.01, 5.0))
    cls = draw(st.sampled_from([VertexCoverProblem, MaxIndependentSetProblem]))
    g = nx.Graph()
    g.add_nodes_from(range(n))
    g.add_edges_from(edges)
    return cls(g, weights, penalty_multiplier=multiplier)


def brute_constrained_optimum(problem) -> float:  # type: ignore[no-untyped-def]
    xs = basis_states(problem.n_qubits)
    obj = np.asarray(problem.objective(xs))[np.asarray(problem.is_feasible(xs))]
    return float(obj.min() if problem.sense == "minimize" else obj.max())


@settings(max_examples=150, deadline=None)
@given(instances())
def test_qubo_optimum_equals_constrained_optimum(problem) -> None:  # type: ignore[no-untyped-def]
    report = validate_penalty(problem)
    assert report.checked_exhaustively
    assert report.all_minimizers_feasible
    expected = brute_constrained_optimum(problem)
    assert report.constrained_optimum is not None
    assert abs(report.constrained_optimum - expected) < 1e-9
    assert abs(report.qubo_optimum_objective - expected) < 1e-9  # type: ignore[operator]
    # The QUBO minimum energy is the objective itself (VC) or its negation (MIS).
    e_min = float(problem.qubo.all_energies().min())
    sign = 1.0 if problem.sense == "minimize" else -1.0
    assert abs(e_min - sign * expected) < 1e-9


@settings(max_examples=100, deadline=None)
@given(instances())
def test_ising_and_qubo_agree(problem) -> None:  # type: ignore[no-untyped-def]
    np.testing.assert_allclose(problem.ising.diagonal(), problem.qubo.all_energies(), atol=1e-8)


@settings(max_examples=100, deadline=None)
@given(instances(), st.integers(0, 2**12 - 1))
def test_repair_is_feasible(problem, index: int) -> None:  # type: ignore[no-untyped-def]
    x = np.array([(index >> i) & 1 for i in range(problem.n_qubits)], dtype=np.int8)
    assert problem.is_feasible(problem.repair(x))
