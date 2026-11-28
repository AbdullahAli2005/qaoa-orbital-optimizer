"""Every classical solver against brute-force ground truth, plus solver-specific behaviour."""

import networkx as nx
import numpy as np
import pytest

from core.ingestion import Catalog, SnapshotStore
from core.orbital import ScreeningConfig, screen
from core.problems import (
    P1Config,
    SlotAvailability,
    build_collision_avoidance,
    build_docking_schedule,
    generate_vehicles,
    load_docking_config,
    synthetic_problem,
)
from core.problems.base import GraphProblem, MaxIndependentSetProblem, VertexCoverProblem
from core.solvers import get_solver
from tests import fixtures as fx

EXACT = ("cpsat", "pulp_cbc")
HEURISTIC = ("greedy", "simulated_annealing")

INSTANCES = [
    synthetic_problem(kind, family, n, seed=seed, **kw)  # type: ignore[arg-type]
    for kind in ("vertex_cover", "max_independent_set")
    for family, n, seed, kw in (
        ("erdos_renyi", 12, 1, {"p": 0.3}),
        ("regular", 14, 2, {"d": 3}),
        ("barabasi_albert", 16, 3, {"m": 2}),
        ("erdos_renyi", 10, 4, {"p": 0.6}),
    )
] + [synthetic_problem("vertex_cover", "erdos_renyi", 12, seed=5, weights="uniform")]


def ids(p: GraphProblem) -> str:
    return p.name


@pytest.fixture(scope="module")
def ground_truth() -> dict[str, float]:
    return {p.id: get_solver("brute_force").solve(p).objective for p in INSTANCES}


@pytest.mark.parametrize("problem", INSTANCES, ids=ids)
@pytest.mark.parametrize("name", EXACT)
def test_exact_solvers_match_brute_force(
    problem: GraphProblem, name: str, ground_truth: dict[str, float]
) -> None:
    r = get_solver(name).solve(problem, seed=1)
    assert r.status == "optimal" and r.proven_optimal and r.feasible
    assert r.objective == pytest.approx(ground_truth[problem.id], abs=1e-6)
    assert r.bound == pytest.approx(r.objective, abs=1e-4)


@pytest.mark.parametrize("problem", INSTANCES, ids=ids)
@pytest.mark.parametrize("name", HEURISTIC)
def test_heuristics_are_feasible_and_bounded(
    problem: GraphProblem, name: str, ground_truth: dict[str, float]
) -> None:
    r = get_solver(name).solve(problem, seed=1)
    assert r.feasible and not r.proven_optimal
    ratio = r.approximation_ratio(ground_truth[problem.id])
    assert 0 < ratio <= 1 + 1e-9
    if name == "simulated_annealing":  # small instances: SA should reach the optimum
        assert ratio == pytest.approx(1.0)


# --------------------------------------------------------------------------- brute force


def test_brute_force_reports_degeneracy() -> None:
    c4 = VertexCoverProblem(nx.cycle_graph(4), np.ones(4))  # optimal covers {0,2}, {1,3}
    r = get_solver("brute_force").solve(c4)
    assert r.objective == 2 and r.extras["n_optimal"] == 2
    assert sorted(r.extras["optimal_bitstrings"]) == ["0101", "1010"]
    assert r.extras["n_states"] == 16 and r.extras["n_feasible"] == 7
    small = get_solver("brute_force", {"chunk_qubits": 4, "keep_optimal": 1}).solve(
        synthetic_problem("max_independent_set", "regular", 12, seed=1, weights="unit")
    )
    assert len(small.extras["optimal_bitstrings"]) == 1 and small.extras["n_optimal"] >= 1


# --------------------------------------------------------------------------- CP-SAT / CBC


@pytest.fixture(scope="module")
def mis80() -> GraphProblem:
    return synthetic_problem("max_independent_set", "erdos_renyi", 80, seed=1, p=0.1)


def test_cbc_regression_threads_flag(mis80: GraphProblem) -> None:
    """Bundled CBC 2.10.3 hung/crashed on this model when given ``-threads 1``."""
    r = get_solver("pulp_cbc", {"time_limit_s": 30}).solve(mis80, seed=2)
    assert r.proven_optimal and r.objective == 175.0 and r.wall_time_s < 30


def test_cpsat_linearization_regression() -> None:
    """With the default linearization level one worker could not prove this in 20 s."""
    p = synthetic_problem("vertex_cover", "erdos_renyi", 150, seed=5, p=0.05)
    r = get_solver("cpsat", {"time_limit_s": 20}).solve(p, seed=1)
    assert r.proven_optimal and r.objective == 468.0 and r.wall_time_s < 10
    assert r.trace and all(b.value <= a.value for a, b in zip(r.trace, r.trace[1:], strict=False))


def test_time_limited_runs_report_timeout_with_valid_bounds() -> None:
    hard = synthetic_problem("max_independent_set", "erdos_renyi", 200, seed=7, p=0.05)
    for name in EXACT:
        r = get_solver(name, {"time_limit_s": 1.0}).solve(hard, seed=1)
        assert r.feasible and r.status in ("timeout", "optimal")
        if r.status == "timeout":
            assert not r.proven_optimal
        if r.bound is not None:
            assert r.bound >= r.objective - 1e-6  # maximization: bound is an upper bound


def test_cpsat_is_deterministic(mis80: GraphProblem) -> None:
    a = get_solver("cpsat").solve(mis80, seed=5)
    b = get_solver("cpsat").solve(mis80, seed=5)
    assert a.bitstring == b.bitstring


# --------------------------------------------------------------------------- greedy


def test_greedy_vc_is_minimal_and_mis_is_maximal() -> None:
    vc = synthetic_problem("vertex_cover", "erdos_renyi", 30, seed=3, p=0.2)
    x = np.array(list(get_solver("greedy").solve(vc).bitstring), dtype=int)
    for i in np.flatnonzero(x):
        y = x.copy()
        y[i] = 0
        assert not vc.is_feasible(y)
    mis = synthetic_problem("max_independent_set", "erdos_renyi", 30, seed=3, p=0.2)
    x = np.array(list(get_solver("greedy").solve(mis).bitstring), dtype=int)
    for i in np.flatnonzero(x == 0):
        y = x.copy()
        y[i] = 1
        assert not mis.is_feasible(y)


def test_gwmin_guarantee() -> None:
    for seed in range(5):
        p = synthetic_problem("max_independent_set", "erdos_renyi", 40, seed=seed, p=0.15)
        bound = sum(p.weights[v] / (p.graph.degree[v] + 1) for v in p.graph.nodes)
        assert get_solver("greedy", {"polish": False}).solve(p).objective >= bound - 1e-9


def test_greedy_strategies_and_ties() -> None:
    p = MaxIndependentSetProblem(nx.cycle_graph(8), np.ones(8))
    assert get_solver("greedy", {"strategy": "degree"}).solve(p).objective == 4
    a = get_solver("greedy", {"randomized_ties": True}).solve(p, seed=1).bitstring
    assert a == get_solver("greedy", {"randomized_ties": True}).solve(p, seed=1).bitstring
    seen = {
        get_solver("greedy", {"randomized_ties": True}).solve(p, seed=s).bitstring
        for s in range(10)
    }
    assert len(seen) > 1  # ties really are broken randomly
    assert get_solver("greedy").solve(p).bitstring == "10101010"  # lowest index wins


# --------------------------------------------------------------------------- annealing


def test_annealing_outputs_and_determinism() -> None:
    p = synthetic_problem("vertex_cover", "regular", 16, seed=8, d=3)
    cfg = {"num_reads": 40, "num_sweeps": 300}
    a = get_solver("simulated_annealing", cfg).solve(p, seed=11)
    b = get_solver("simulated_annealing", cfg).solve(p, seed=11)
    assert a.bitstring == b.bitstring and a.distribution == b.distribution
    assert a.trace_kind == "energy"
    assert a.distribution is not None and sum(a.distribution.values()) == pytest.approx(1.0)
    assert all(y.value <= x.value + 1e-12 for x, y in zip(a.trace, a.trace[1:], strict=False))
    assert 0.0 <= a.extras["feasible_fraction"] <= 1.0
    assert a.extras["lowest_energy"] <= a.qubo_energy + 1e-9
    lo, hi = a.extras["beta_range"]
    assert 0 < lo < hi


def test_annealing_config_validation() -> None:
    with pytest.raises(ValueError):
        get_solver("simulated_annealing", {"beta_min": 0.1})
    with pytest.raises(ValueError):
        get_solver("simulated_annealing", {"beta_min": 2.0, "beta_max": 1.0})
    p = synthetic_problem("max_independent_set", "regular", 10, seed=1)
    r = get_solver(
        "simulated_annealing", {"beta_min": 0.01, "beta_max": 5.0, "schedule": "linear"}
    ).solve(p)
    assert r.feasible and r.extras["beta_range"] == [0.01, 5.0]


def test_annealing_dwave_backend() -> None:
    pytest.importorskip("dwave.samplers")
    p = synthetic_problem("max_independent_set", "regular", 20, seed=2)
    opt = get_solver("cpsat").solve(p).objective
    r = get_solver("simulated_annealing", {"backend": "dwave"}).solve(p, seed=4)
    assert r.feasible and r.objective == opt


# --------------------------------------------------------------------------- real instances


@pytest.fixture(scope="module")
def real_instances() -> list[GraphProblem]:
    from app.config import REPO_ROOT

    store = SnapshotStore(fx.SNAPSHOTS_DIR)
    cat = Catalog.from_snapshot(store, fx.STARLINK_SAMPLE)
    assert cat.reference_epoch is not None
    res = screen(
        cat, ScreeningConfig(start=cat.reference_epoch.replace(microsecond=0), duration_hours=24)
    )
    p1 = build_collision_avoidance(res, cat, P1Config(target_qubits=16, extraction="dense"))
    cfg = load_docking_config(REPO_ROOT / "configs" / "docking_ports.yaml")
    p2 = build_docking_schedule(
        cfg,
        generate_vehicles(cfg, 3, seed=1),
        SlotAvailability.unconstrained(cfg, res.config.start),
    )
    return [p1, p2]


def test_all_solvers_agree_on_real_instances(real_instances: list[GraphProblem]) -> None:
    for problem in real_instances:
        truth = get_solver("brute_force").solve(problem)
        for name in (*EXACT, *HEURISTIC):
            r = get_solver(name).solve(problem, seed=0)
            assert r.feasible
            if name in EXACT:
                assert r.objective == pytest.approx(truth.objective, abs=1e-6)
            assert r.approximation_ratio(truth.objective) <= 1 + 1e-9


def test_gurobi_when_installed() -> None:
    pytest.importorskip("gurobipy")
    p = INSTANCES[0]
    r = get_solver("gurobi").solve(p, seed=1)
    assert r.proven_optimal
    assert r.objective == pytest.approx(get_solver("brute_force").solve(p).objective)
