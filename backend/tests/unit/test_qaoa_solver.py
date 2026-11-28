"""QAOA solvers end to end: variants, extraction, seeding, backends, noise (Q-01..Q-12)."""

import os

import numpy as np
import pytest
from pydantic import ValidationError

from core.problems import synthetic_problem
from core.problems.base import GraphProblem
from core.solvers import get_solver
from core.solvers.base import SolverError
from core.solvers.quantum.noise import NoiseConfig, build_noise_model, fake_backend

FAST = {"maxiter": 60, "compute_metrics": False}


@pytest.fixture(scope="module")
def vc8() -> GraphProblem:
    return synthetic_problem("vertex_cover", "erdos_renyi", 8, seed=3, p=0.4)


@pytest.fixture(scope="module")
def truth(vc8: GraphProblem):  # type: ignore[no-untyped-def]
    return get_solver("brute_force").solve(vc8)


def test_config_validation() -> None:
    with pytest.raises(ValidationError, match="initial_point"):
        get_solver("qaoa", {"init": "fixed"})
    with pytest.raises(ValidationError, match="initial_point"):
        get_solver("qaoa", {"initial_point": [0.1, 0.2]})
    with pytest.raises(ValidationError, match="cvar"):
        get_solver("qaoa", {"alpha": 0.5})
    assert get_solver("cvar_qaoa").config.objective == "cvar"  # type: ignore[attr-defined]
    assert get_solver("cvar_qaoa").config.alpha == 0.25  # type: ignore[attr-defined]
    assert get_solver("warm_start_qaoa").config.warm_start is True  # type: ignore[attr-defined]


@pytest.mark.parametrize("name", ["qaoa", "cvar_qaoa", "warm_start_qaoa"])
def test_variants_find_the_optimum_and_report_everything(
    name: str, vc8: GraphProblem, truth
) -> None:  # type: ignore[no-untyped-def]
    r = get_solver(name, {"p": 2}).solve(vc8, seed=1)
    e = r.extras
    assert r.family == "quantum" and r.feasible and r.status == "feasible"
    assert r.objective == truth.objective  # best feasible sample is optimal
    assert r.trace_kind == "energy" and len(r.trace) == e["n_evals"] > 0
    assert e["ground_energy"] == pytest.approx(truth.qubo_energy)
    assert 0 < e["success_probability"] <= e["feasible_probability"] <= 1
    assert e["expected_energy"] >= e["ground_energy"]
    assert e["cvar_energy"] <= e["expected_energy"] + 1e-9
    assert len(e["optimal_gammas"]) == len(e["optimal_betas"]) == 2
    assert e["circuit"]["logical"]["two_qubit_gates"] > 0 and e["circuit"]["target"] is None
    assert r.distribution and sum(r.distribution.values()) <= 1 + 1e-9
    probs = list(r.distribution.values())
    assert probs == sorted(probs, reverse=True)
    assert e["most_probable"]["bitstring"] == next(iter(r.distribution))
    if name == "warm_start_qaoa":
        assert e["warm_start"]["lp_objective"] <= truth.objective + 1e-9


def test_success_probability_matches_full_distribution(vc8: GraphProblem, truth) -> None:  # type: ignore[no-untyped-def]
    """Cross-checks bit ordering: brute-force optimal bitstrings vs QAOA probabilities."""
    r = get_solver("qaoa", {"p": 2, "top_k": 256, **FAST}).solve(vc8, seed=4)
    assert r.distribution is not None and len(r.distribution) == 256
    assert sum(r.distribution.values()) == pytest.approx(1.0)
    mass = sum(r.distribution[b] for b in truth.extras["optimal_bitstrings"])
    assert mass == pytest.approx(r.extras["success_probability"], abs=1e-9)
    feasible_mass = sum(p for b, p in r.distribution.items() if vc8.is_feasible(b))
    assert feasible_mass == pytest.approx(r.extras["feasible_probability"], abs=1e-9)


def test_qaoa_beats_random_guessing() -> None:
    for seed in range(3):
        p = synthetic_problem("max_independent_set", "erdos_renyi", 9, seed=seed, p=0.35)
        energies = p.qubo.all_energies()
        n_opt = get_solver("brute_force").solve(p).extras["n_optimal"]
        r = get_solver("qaoa", {"p": 1, **FAST}).solve(p, seed=seed)
        assert r.extras["expected_energy"] < energies.mean()
        assert r.extras["success_probability"] > n_opt / energies.size


def test_depth_and_warm_start_improve_results(vc8: GraphProblem) -> None:
    """Regression for the linear-ramp β sign: deeper circuits must not converge worse."""
    runs = {
        p: get_solver("qaoa", {"p": p, "compute_metrics": False}).solve(vc8, seed=2).extras
        for p in (1, 2, 3, 4)
    }
    energies = [runs[p]["expected_energy"] for p in (1, 2, 3, 4)]
    assert energies == sorted(energies, reverse=True)
    assert runs[4]["success_probability"] > runs[1]["success_probability"]
    warm = get_solver("warm_start_qaoa", {"p": 3}).solve(vc8, seed=2).extras
    assert warm["success_probability"] > runs[3]["success_probability"]


def test_seeded_determinism_and_restarts(vc8: GraphProblem) -> None:
    cfg = {"p": 2, "init": "random", "n_restarts": 3, **FAST}
    a = get_solver("qaoa", cfg).solve(vc8, seed=9)
    b = get_solver("qaoa", cfg).solve(vc8, seed=9)
    assert a.extras["optimal_gammas"] == b.extras["optimal_gammas"]
    assert a.distribution == b.distribution and a.bitstring == b.bitstring
    restarts = a.extras["restarts"]
    assert len(restarts) == 3 and a.extras["objective_value"] == min(r["fun"] for r in restarts)
    c = get_solver("qaoa", cfg).solve(vc8, seed=10)
    assert c.extras["optimal_gammas"] != a.extras["optimal_gammas"]


def test_interp_grows_depth(vc8: GraphProblem) -> None:
    r = get_solver("qaoa", {"p": 3, "init": "interp", **FAST}).solve(vc8, seed=1)
    stages = r.extras["restarts"][0]["stages"]
    assert [s["p"] for s in stages] == [1, 2, 3]
    assert (
        stages[-1]["fun"] <= stages[0]["fun"] + 1e-9
    )  # deeper never worse when seeded from INTERP


def test_fixed_init_and_optimizers(vc8: GraphProblem) -> None:
    fixed = get_solver(
        "qaoa",
        {
            "p": 1,
            "init": "fixed",
            "initial_point": [0.4, 0.3],
            "maxiter": 1,
            "compute_metrics": False,
        },
    ).solve(vc8)
    assert fixed.extras["n_evals"] <= 5  # COBYLA still evaluates its initial simplex
    for opt in ("SPSA", "L-BFGS-B"):
        r = get_solver("qaoa", {"p": 2, "optimizer": opt, **FAST}).solve(vc8, seed=1)
        assert r.feasible and r.extras["n_evals"] > 2


def test_qubit_limit() -> None:
    big = synthetic_problem("vertex_cover", "erdos_renyi", 23, seed=1, p=0.2)
    with pytest.raises(SolverError, match="at most 22"):
        get_solver("qaoa").solve(big)


# --------------------------------------------------------------------------- backends & noise


def test_noise_model_builder() -> None:
    nm = build_noise_model(NoiseConfig(p1=0.01, p2=0.05, readout=0.03))
    assert {"sx", "x", "cx"} <= set(nm.noise_instructions)
    assert "measure" in nm.noise_instructions
    clean = build_noise_model(NoiseConfig(p1=0, p2=0, readout=0))
    assert clean.is_ideal()
    assert fake_backend("fake_brisbane").name == fake_backend("FakeBrisbane").name
    with pytest.raises(ValueError, match="unknown fake backend"):
        fake_backend("fake_atlantis")


def test_aer_sampling_agrees_with_statevector(vc8: GraphProblem) -> None:
    fixed = {
        "p": 1,
        "init": "fixed",
        "initial_point": [0.5, 0.35],
        "maxiter": 1,
        "final_shots": 20000,
        "compute_metrics": False,
    }
    exact = get_solver("qaoa", {**fixed, "backend": "statevector"}).solve(vc8, seed=1)
    sampled = get_solver("qaoa", {**fixed, "backend": "aer", "shots": 20000}).solve(vc8, seed=1)
    assert sampled.extras["final_exact"] is False and sampled.extras["total_shots"] > 0
    assert sampled.extras["expected_energy"] == pytest.approx(
        exact.extras["expected_energy"], rel=0.03
    )
    assert sampled.extras["feasible_probability"] == pytest.approx(
        exact.extras["feasible_probability"], abs=0.02
    )


def test_noise_degrades_the_distribution(vc8: GraphProblem) -> None:
    """Same optimized angles, sampled ideally and with noise: noise pushes the distribution
    towards the uniform mixture, i.e. up from a good (below-average) expectation value."""
    common = {"p": 2, "optimize_on": "statevector", "final_shots": 20000, "compute_metrics": False}
    ideal = get_solver("qaoa", {**common, "backend": "aer"}).solve(vc8, seed=3).extras
    noisy = (
        get_solver(
            "qaoa", {**common, "backend": "aer_noisy", "noise": {"p2": 0.05, "readout": 0.05}}
        )
        .solve(vc8, seed=3)
        .extras
    )
    assert ideal["optimal_gammas"] == noisy["optimal_gammas"]
    mean_energy = float(vc8.qubo.all_energies().mean())
    assert ideal["expected_energy"] < noisy["expected_energy"] < mean_energy
    assert noisy["feasible_probability"] < ideal["feasible_probability"]
    assert noisy["success_probability"] < ideal["success_probability"]
    assert noisy["backend"]["noise"]["p2"] == 0.05


@pytest.mark.slow
def test_device_backends_route_and_dry_run(vc8: GraphProblem) -> None:
    common = {"p": 1, "optimize_on": "statevector", "final_shots": 2000}
    sim = get_solver("qaoa", {**common, "backend": "fake_backend"}).solve(vc8, seed=1)
    dry = get_solver(
        "qaoa", {**common, "backend": "ibm_runtime", "ibm_backend": "fake_brisbane"}
    ).solve(vc8, seed=1)
    for r in (sim, dry):
        c = r.extras["circuit"]
        assert c["target"]["two_qubit_gates"] >= c["logical"]["two_qubit_gates"]
        assert "ecr" in c["target"]["ops"]  # Brisbane's native 2-qubit gate
        assert r.extras["optimize_on"] == "statevector" and r.feasible
    assert dry.extras["backend"]["mode"] == "local (dry run)"
    assert sim.extras["optimal_gammas"] == dry.extras["optimal_gammas"]  # same exact optimization


@pytest.mark.hardware
def test_real_ibm_hardware(vc8: GraphProblem) -> None:  # pragma: no cover - needs IBM account
    if not os.environ.get("IBM_QUANTUM_TOKEN"):
        pytest.skip("IBM_QUANTUM_TOKEN not set")
    from core.solvers.quantum.backends import runtime_service

    solver = get_solver(
        "qaoa", {"p": 1, "backend": "ibm_runtime", "ibm_backend": "least_busy", "final_shots": 1000}
    )
    solver.service = runtime_service(os.environ["IBM_QUANTUM_TOKEN"])  # type: ignore[attr-defined]
    r = solver.solve(vc8, seed=1)
    assert r.extras["backend"]["mode"] == "hardware" and np.isfinite(r.extras["expected_energy"])
