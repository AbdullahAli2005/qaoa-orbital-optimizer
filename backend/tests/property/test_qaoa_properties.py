"""Property tests for the QAOA simulator and aggregation."""

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from core.solvers.quantum.simulator import QAOASimulator, cvar, expectation

angles = st.floats(-3.0, 3.0, allow_nan=False)


@settings(max_examples=60, deadline=None)
@given(st.integers(1, 7), st.integers(1, 3), st.data())
def test_probabilities_are_a_distribution(n: int, p: int, data) -> None:  # type: ignore[no-untyped-def]
    energies = np.array(
        data.draw(st.lists(st.floats(-20, 20, allow_nan=False), min_size=2**n, max_size=2**n))
    )
    gammas = data.draw(st.lists(angles, min_size=p, max_size=p))
    betas = data.draw(st.lists(angles, min_size=p, max_size=p))
    warm = data.draw(st.one_of(st.none(), st.lists(st.floats(0.05, 3.1), min_size=n, max_size=n)))
    probs = QAOASimulator(energies, scale=2.0, warm_thetas=warm).probabilities(gammas, betas)
    assert np.all(probs >= -1e-15) and abs(probs.sum() - 1) < 1e-9
    e = expectation(probs, energies)
    assert energies.min() - 1e-9 <= e <= energies.max() + 1e-9
    alpha = data.draw(st.floats(0.01, 1.0))
    c = cvar(probs, energies, alpha)
    assert energies.min() - 1e-9 <= c <= e + 1e-9  # the tail mean never exceeds the mean


@settings(max_examples=40, deadline=None)
@given(st.integers(1, 6), angles)
def test_zero_beta_leaves_measurement_uniform(n: int, gamma: float) -> None:
    """With β = 0 the cost layer only adds phases: |+⟩^n stays uniform in the Z basis."""
    energies = np.random.default_rng(n).normal(size=2**n)
    probs = QAOASimulator(energies).probabilities([gamma], [0.0])
    assert np.allclose(probs, 1 / 2**n)
