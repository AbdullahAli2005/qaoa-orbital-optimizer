import json

import networkx as nx
import numpy as np
import pytest

from core.problems import load_instance, save_instance, validate_penalty
from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem, problem_from_dict
from core.problems.penalty import select_penalty, with_penalty
from core.problems.qubo import basis_states
from core.problems.subgraph import induced_subgraph, select_nodes
from core.problems.synthetic import random_graph, synthetic_problem

PATH = nx.path_graph(4)  # 0-1-2-3


def test_validation_errors() -> None:
    with pytest.raises(ValueError, match=r"0\.\.n-1"):
        VertexCoverProblem(nx.relabel_nodes(PATH, {0: 9}), [1, 1, 1, 1])
    loop = nx.Graph(PATH)
    loop.add_edge(1, 1)
    with pytest.raises(ValueError, match="self-loops"):
        VertexCoverProblem(loop, [1, 1, 1, 1])
    for bad in ([1, 1, 1], [1, 0, 1, 1], [1, np.inf, 1, 1]):
        with pytest.raises(ValueError, match="weights"):
            VertexCoverProblem(PATH, bad)
    with pytest.raises(ValueError):
        VertexCoverProblem(nx.Graph(), [])


def test_vertex_cover_evaluation_and_qubo_value() -> None:
    p = VertexCoverProblem(PATH, [1, 2, 3, 4], penalty=10)
    ev = p.evaluate("0101")
    assert ev.feasible and ev.objective == 6 and ev.selected == [1, 3]
    assert ev.qubo_energy == pytest.approx(6.0)  # feasible: QUBO energy == objective
    bad = p.evaluate("1000")
    assert not bad.feasible and bad.n_violations == 2
    assert bad.qubo_energy == pytest.approx(1 + 2 * 10)
    xs = basis_states(4)
    assert np.asarray(p.objective(xs)).shape == (16,)
    assert np.asarray(p.is_feasible(xs)).sum() == 8  # covers of P4
    with pytest.raises(ValueError):
        p.evaluate("01")


def test_mis_evaluation_and_qubo_value() -> None:
    p = MaxIndependentSetProblem(PATH, [1, 2, 3, 4], penalty=10)
    ev = p.evaluate("1001")
    assert ev.feasible and ev.objective == 5 and ev.qubo_energy == pytest.approx(-5)
    bad = p.evaluate("1100")
    assert not bad.feasible and bad.qubo_energy == pytest.approx(-3 + 10)
    assert p.better(5, 4) and not VertexCoverProblem(PATH, [1, 1, 1, 1]).better(5, 4)


@pytest.mark.parametrize("cls", [VertexCoverProblem, MaxIndependentSetProblem])
def test_repair_produces_feasible_locally_optimal_solutions(cls: type) -> None:
    p = synthetic_problem(
        "vertex_cover" if cls is VertexCoverProblem else "max_independent_set",
        "erdos_renyi",
        10,
        seed=5,
        p=0.4,
    )
    for x in basis_states(10)[::37]:
        fixed = p.repair(x)
        assert p.is_feasible(fixed)
        sel = np.flatnonzero(fixed)
        if cls is VertexCoverProblem:  # minimal: no node can be dropped
            for i in sel:
                trial = fixed.copy()
                trial[i] = 0
                assert not p.is_feasible(trial)
        else:  # maximal: no node can be added
            for i in np.flatnonzero(fixed == 0):
                trial = fixed.copy()
                trial[i] = 1
                assert not p.is_feasible(trial)


def test_ids_and_serialization_round_trip(tmp_path) -> None:  # type: ignore[no-untyped-def]
    p = synthetic_problem("vertex_cover", "barabasi_albert", 9, seed=2)
    assert p.id == synthetic_problem("vertex_cover", "barabasi_albert", 9, seed=2).id
    assert p.id != with_penalty(p, p.penalty * 2).id
    path = save_instance(p, tmp_path)
    assert path.name == f"{p.id}.json"
    q = load_instance(path)
    assert type(q) is type(p) and q.id == p.id
    np.testing.assert_array_equal(q.edges, p.edges)
    np.testing.assert_allclose(q.qubo.all_energies(), p.qubo.all_energies())
    assert q.metadata == json.loads(json.dumps(p.metadata))
    data = json.loads(path.read_text())
    data["graph"]["nodes"][0]["weight"] = 999
    with pytest.raises(ValueError, match="id mismatch"):
        problem_from_dict(data)


# --------------------------------------------------------------------------- penalty


@pytest.mark.parametrize("cls", [VertexCoverProblem, MaxIndependentSetProblem])
def test_penalty_below_bound_can_break_feasibility(cls: type) -> None:
    g = nx.Graph([(0, 1)])
    ok = validate_penalty(cls(g, [10, 10], penalty=10.5))
    assert ok.valid and ok.satisfies_bound
    broken = validate_penalty(cls(g, [10, 10], penalty=1.0))
    assert not broken.satisfies_bound and not broken.valid
    assert broken.all_minimizers_feasible is False


def test_penalty_helpers() -> None:
    p = VertexCoverProblem(PATH, [1, 2, 3, 4])
    assert p.penalty == 8.0 and p.penalty_lower_bound() == 4.0  # default multiplier 2
    assert select_penalty(p, 1.5) == 6.0
    with pytest.raises(ValueError):
        select_penalty(p, 1.0)
    report = validate_penalty(p, exhaustive=False)
    assert report.valid and not report.checked_exhaustively
    full = validate_penalty(p)
    assert full.constrained_optimum == 4.0 and full.optimal_bitstrings == ["1010"]  # {0, 2}
    assert full.min_feasibility_gap is not None and full.min_feasibility_gap > 0


# --------------------------------------------------------------------------- subgraphs


def test_select_nodes_strategies() -> None:
    g = nx.complete_graph(5)
    nx.add_path(g, [4, 5, 6, 7, 8, 9])  # K5 with a tail
    assert select_nodes(g, 5, "dense") == [0, 1, 2, 3, 4]
    bfs = select_nodes(g, 6, "bfs")
    assert len(bfs) == 6 and nx.is_connected(g.subgraph(bfs))
    assert select_nodes(g, 6, "bfs", seed=3) == select_nodes(g, 6, "bfs", seed=3)
    assert select_nodes(g, 50, "bfs") == list(range(10))
    two = nx.disjoint_union(nx.path_graph(3), nx.cycle_graph(6))
    assert select_nodes(two, 4, "component") == [0, 1, 2]  # largest component that fits
    assert len(select_nodes(two, 2, "component")) == 2  # none fits → bfs fallback
    with pytest.raises(ValueError):
        select_nodes(g, 0)
    sub, back = induced_subgraph(g, [4, 5, 6])
    assert sorted(sub.nodes) == [0, 1, 2] and back == {0: 4, 1: 5, 2: 6}
    assert sub.number_of_edges() == 2


# --------------------------------------------------------------------------- synthetic


def test_synthetic_instances_are_seeded() -> None:
    a = synthetic_problem("max_independent_set", "regular", 10, seed=1, d=3)
    b = synthetic_problem("max_independent_set", "regular", 10, seed=1, d=3)
    c = synthetic_problem("max_independent_set", "regular", 10, seed=2, d=3)
    assert a.id == b.id != c.id
    assert all(d == 3 for _, d in a.graph.degree())
    assert set(np.unique(a.weights)) <= set(range(1, 11))
    assert a.metadata["source"] == "synthetic"
    with pytest.raises(ValueError):
        random_graph("regular", 5, seed=0, d=3)  # n*d odd
    with pytest.raises(ValueError):
        random_graph("nope", 5, seed=0)  # type: ignore[arg-type]
    unit = synthetic_problem("vertex_cover", "erdos_renyi", 6, seed=0, weights="unit")
    assert np.all(unit.weights == 1.0)
