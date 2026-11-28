"""Property tests: exact solvers agree with enumeration on random weighted graphs."""

import networkx as nx
from hypothesis import given, settings
from hypothesis import strategies as st

from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem
from core.solvers import get_solver


@st.composite
def problems(draw):  # type: ignore[no-untyped-def]
    n = draw(st.integers(2, 11))
    pairs = [(i, j) for i in range(n) for j in range(i + 1, n)]
    edges = draw(st.lists(st.sampled_from(pairs), min_size=1, max_size=len(pairs), unique=True))
    weights = draw(st.lists(st.floats(0.1, 50.0, allow_nan=False), min_size=n, max_size=n))
    g = nx.Graph()
    g.add_nodes_from(range(n))
    g.add_edges_from(edges)
    cls = draw(st.sampled_from([VertexCoverProblem, MaxIndependentSetProblem]))
    return cls(g, weights)


@settings(max_examples=60, deadline=None)
@given(problems())
def test_cpsat_matches_enumeration(problem) -> None:  # type: ignore[no-untyped-def]
    truth = get_solver("brute_force").solve(problem)
    r = get_solver("cpsat").solve(problem)
    assert r.proven_optimal
    # CP-SAT optimizes integer-scaled weights; the true optimum can differ by rounding only.
    assert abs(r.objective - truth.objective) <= r.extras["max_rounding_error"] * 2 + 1e-9


@settings(max_examples=20, deadline=None)
@given(problems())
def test_cbc_matches_enumeration(problem) -> None:  # type: ignore[no-untyped-def]
    truth = get_solver("brute_force").solve(problem)
    r = get_solver("pulp_cbc").solve(problem)
    assert r.proven_optimal and abs(r.objective - truth.objective) < 1e-6


@settings(max_examples=40, deadline=None)
@given(problems(), st.integers(0, 1000))
def test_heuristics_always_feasible(problem, seed: int) -> None:  # type: ignore[no-untyped-def]
    for name, cfg in (
        ("greedy", {"randomized_ties": True}),
        ("simulated_annealing", {"num_reads": 10, "num_sweeps": 50}),
    ):
        assert get_solver(name, cfg).solve(problem, seed=seed).feasible
