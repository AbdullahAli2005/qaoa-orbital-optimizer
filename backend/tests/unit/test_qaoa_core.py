"""QAOA building blocks: simulator, circuits, aggregation, initialization, optimizers (Q-10)."""

import networkx as nx
import numpy as np
import pytest

from core.problems import synthetic_problem
from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem
from core.problems.qubo import basis_states
from core.solvers.quantum import circuits
from core.solvers.quantum.initialization import interp, join, linear_ramp, random_angles, split
from core.solvers.quantum.optimizers import minimize
from core.solvers.quantum.relaxation import lp_relaxation, warm_start_angles
from core.solvers.quantum.simulator import QAOASimulator, cvar, expectation


def maxcut_diag(g: nx.Graph) -> np.ndarray:
    z = 1 - 2 * basis_states(g.number_of_nodes()).astype(float)
    return np.array([sum(0.5 * (1 - s[u] * s[v]) for u, v in g.edges) for s in z])


def analytic_p1_maxcut(g: nx.Graph, gamma: float, beta: float) -> float:
    """Wang, Hadfield, Jiang & Rieffel, PRA 97, 022304 (2018): closed form for p = 1."""
    total = 0.0
    for u, v in g.edges:
        du, dv = g.degree[u] - 1, g.degree[v] - 1
        lam = len(set(g[u]) & set(g[v]))  # triangles through edge uv
        total += (
            0.5
            + 0.25 * np.sin(4 * beta) * np.sin(gamma) * (np.cos(gamma) ** du + np.cos(gamma) ** dv)
            - 0.25
            * np.sin(2 * beta) ** 2
            * np.cos(gamma) ** (du + dv - 2 * lam)
            * (1 - np.cos(2 * gamma) ** lam)
        )
    return total


@pytest.mark.parametrize(
    "graph",
    [
        nx.cycle_graph(6),
        nx.complete_graph(4),
        nx.petersen_graph(),
        nx.gnp_random_graph(9, 0.4, seed=2),
    ],
    ids=["C6", "K4", "Petersen", "G(9,0.4)"],
)
def test_p1_matches_analytic_maxcut_formula(graph: nx.Graph) -> None:
    diag = maxcut_diag(graph)
    sim = QAOASimulator(diag)
    rng = np.random.default_rng(3)
    for _ in range(8):
        gamma, beta = rng.uniform(-2, 2, 2)
        got = expectation(sim.probabilities([gamma], [beta]), diag)
        assert got == pytest.approx(analytic_p1_maxcut(graph, gamma, beta), abs=1e-10)


@pytest.mark.parametrize("warm", [False, True])
@pytest.mark.parametrize("p", [1, 3])
def test_simulator_matches_qiskit_statevector(warm: bool, p: int) -> None:
    from qiskit.quantum_info import Statevector

    prob = synthetic_problem("vertex_cover", "erdos_renyi", 6, seed=2, p=0.5)
    rng = np.random.default_rng(p)
    thetas = rng.uniform(0.3, 2.8, 6) if warm else None
    scale = 3.7
    g, b = rng.uniform(-1, 1, p), rng.uniform(-1, 1, p)
    sim = QAOASimulator(prob.qubo.all_energies(), scale=scale, warm_thetas=thetas)
    qc = circuits.build_qaoa_circuit(prob.ising, p, scale=scale, warm_thetas=thetas, measure=False)
    sv = Statevector(qc.assign_parameters(circuits.parameter_values(qc, g, b)))
    np.testing.assert_allclose(sv.probabilities(), sim.probabilities(g, b), atol=1e-12)


def test_warm_start_with_uniform_angles_equals_standard_qaoa() -> None:
    e = synthetic_problem("max_independent_set", "regular", 8, seed=1).qubo.all_energies()
    std = QAOASimulator(e, scale=5.0).probabilities([0.4, 0.2], [0.3, 0.1])
    warm = QAOASimulator(e, scale=5.0, warm_thetas=np.full(8, np.pi / 2)).probabilities(
        [0.4, 0.2], [0.3, 0.1]
    )
    np.testing.assert_allclose(std, warm, atol=1e-12)


def test_simulator_validation() -> None:
    with pytest.raises(ValueError):
        QAOASimulator(np.zeros(6))
    sim = QAOASimulator(np.zeros(4))
    with pytest.raises(ValueError):
        sim.probabilities([0.1], [0.1, 0.2])
    with pytest.raises(ValueError):
        QAOASimulator(np.zeros(4), warm_thetas=[0.1])
    assert sim.probabilities([0.3], [0.2]) == pytest.approx([0.25] * 4)  # constant cost


def test_cvar() -> None:
    probs = np.array([0.1, 0.2, 0.3, 0.4])
    energies = np.array([1.0, 2.0, 3.0, 4.0])
    assert cvar(probs, energies, 1.0) == pytest.approx(expectation(probs, energies))
    assert cvar(probs, energies, 0.1) == pytest.approx(1.0)
    assert cvar(probs, energies, 0.2) == pytest.approx((0.1 * 1 + 0.1 * 2) / 0.2)
    shuffled = np.array([2, 0, 3, 1])
    assert cvar(probs[shuffled], energies[shuffled], 0.3) == pytest.approx(
        cvar(probs, energies, 0.3)
    )
    with pytest.raises(ValueError):
        cvar(probs, energies, 0.0)


def test_circuit_structure_and_metrics() -> None:
    prob = synthetic_problem("vertex_cover", "erdos_renyi", 8, seed=4, p=0.4)
    n_zz = sum(1 for t, _ in prob.ising.terms() if len(t) == 2)
    for p in (1, 2):
        qc = circuits.build_qaoa_circuit(prob.ising, p, measure=False)
        assert qc.num_parameters == 2 * p
        assert qc.count_ops()["rzz"] == n_zz * p
        logical = circuits.logical_metrics(prob.ising, p)
        assert logical["two_qubit_gates"] == 2 * n_zz * p  # each RZZ compiles to 2 CX
        assert set(logical["ops"]) <= {"rz", "sx", "x", "cx"}
    warm = circuits.build_qaoa_circuit(prob.ising, 1, warm_thetas=np.full(8, 1.0))
    assert "ry" in warm.count_ops() and "h" not in warm.count_ops()
    with pytest.raises(ValueError):
        circuits.build_qaoa_circuit(prob.ising, 0)


def test_initialization_strategies() -> None:
    g, b = linear_ramp(4, dt=0.8)
    # γ ramps up from 0; β ramps from -Δt towards 0 (negative: see the module docstring).
    assert np.all(np.diff(g) > 0) and np.all(b < 0) and np.all(np.diff(b) > 0)
    assert g[0] == pytest.approx(0.1) and b[-1] == pytest.approx(-0.1)
    g2, b2 = interp(np.array([0.2, 0.6]), np.array([0.5, 0.1]))
    assert g2 == pytest.approx([0.2, 0.4, 0.6]) and b2 == pytest.approx([0.5, 0.3, 0.1])
    g1, _ = interp(np.array([0.3]), np.array([0.2]))
    assert g1 == pytest.approx([0.3, 0.3])
    x = join(*random_angles(3, np.random.default_rng(1)))
    gr, br = split(x)
    assert x.size == 6 and np.all((gr >= 0) & (gr <= np.pi / 2))
    assert np.all(np.abs(br) <= np.pi / 2)
    gg, bb = split(x)
    assert np.array_equal(join(gg, bb), x)


@pytest.mark.parametrize("method", ["COBYLA", "L-BFGS-B", "SPSA"])
def test_optimizers_minimize_a_quadratic(method: str) -> None:
    target = np.array([0.3, -0.2, 0.5])

    def f(x: np.ndarray) -> float:
        return float(np.sum((x - target) ** 2))

    res = minimize(f, np.zeros(3), method=method, maxiter=300, tol=1e-9, seed=1)  # type: ignore[arg-type]
    assert res.fun < (1e-3 if method == "SPSA" else 1e-6)
    assert res.nfev > 0 and f(res.x) == pytest.approx(res.fun)
    again = minimize(f, np.zeros(3), method=method, maxiter=300, tol=1e-9, seed=1)  # type: ignore[arg-type]
    np.testing.assert_array_equal(res.x, again.x)  # seeded / deterministic


def test_lp_relaxation_is_half_integral_and_bounds_optimum() -> None:
    from core.solvers import get_solver

    for cls, kind in ((VertexCoverProblem, "vc"), (MaxIndependentSetProblem, "mis")):
        p = cls(nx.gnp_random_graph(10, 0.35, seed=3), np.arange(1.0, 11.0))
        x, bound = lp_relaxation(p)
        assert np.all(np.isin(np.round(x * 2) / 2, [0, 0.5, 1]))
        assert np.allclose(x, np.round(x * 2) / 2, atol=1e-9)
        opt = get_solver("brute_force").solve(p).objective
        assert (bound <= opt + 1e-9) if kind == "vc" else (bound >= opt - 1e-9)
    theta = warm_start_angles(np.array([0.0, 0.5, 1.0]), 0.25)
    assert np.sin(theta / 2) ** 2 == pytest.approx([0.25, 0.5, 0.75])
