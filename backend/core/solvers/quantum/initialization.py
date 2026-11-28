"""Initial QAOA angles (Q-04).

Angles are for the *normalized* cost Hamiltonian (largest |Ising coefficient| = 1), so the
same initializations work across instances.

- ``linear_ramp``: a discretized linear annealing schedule (TQA, Sack & Serbyn 2021):
  ``γ_k = s_k · Δt``, ``β_k = −(1 − s_k) · Δt`` with ``s_k = (k + ½)/p``.
  The **negative β** follows from this project's mixer ``exp(−iβ ΣX)``: the adiabatic path
  starts from ``H_M = −ΣX`` (whose ground state is ``|+⟩ⁿ``), and Trotterizing
  ``exp(−iΔt (1−s) H_M)`` gives ``β = −(1−s)Δt``. (With positive β the ramp starts in the
  wrong basin: on a test instance p = 3 then converged to a worse energy than p = 1.)
- ``random``: ``γ ~ U(0, π/2)``, ``β ~ U(−π/2, π/2)`` (``E(γ, β) = E(−γ, −β)`` for real
  Hamiltonians, so restricting γ ≥ 0 loses nothing, but β needs both signs).
- ``interp``: layer-by-layer parameter transfer (Zhou et al. 2020, INTERP). Optimize at
  depth 1, then initialize depth ``q + 1`` by linear interpolation of the optimum at ``q``:
  ``γ'_i = (i−1)/q · γ_{i−1} + (q−i+1)/q · γ_i`` (``γ_0 = γ_{q+1} = 0``), same for ``β``.
- ``fixed``: user-supplied ``initial_point`` (e.g. transferred from a similar instance).
"""

from __future__ import annotations

from typing import Literal

import numpy as np
from numpy.typing import NDArray

InitStrategy = Literal["linear_ramp", "random", "interp", "fixed"]
FloatArray = NDArray[np.float64]


def linear_ramp(p: int, dt: float = 0.75) -> tuple[FloatArray, FloatArray]:
    s = (np.arange(p) + 0.5) / p
    return s * dt, -(1.0 - s) * dt


def random_angles(p: int, rng: np.random.Generator) -> tuple[FloatArray, FloatArray]:
    return rng.uniform(0, np.pi / 2, p), rng.uniform(-np.pi / 2, np.pi / 2, p)


def interp(gammas: FloatArray, betas: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Depth ``q`` optimum → depth ``q + 1`` starting point (INTERP)."""
    q = len(gammas)

    def grow(v: FloatArray) -> FloatArray:
        padded = np.concatenate([[0.0], v, [0.0]])
        i = np.arange(1, q + 2)
        return np.asarray(
            (i - 1) / q * padded[i - 1] + (q - i + 1) / q * padded[i], dtype=np.float64
        )

    return grow(np.asarray(gammas, dtype=np.float64)), grow(np.asarray(betas, dtype=np.float64))


def perturb(
    gammas: FloatArray, betas: FloatArray, rng: np.random.Generator, scale: float = 0.1
) -> tuple[FloatArray, FloatArray]:
    """Small Gaussian kick (used to diversify restarts of deterministic strategies)."""
    return gammas + rng.normal(0, scale, gammas.size), betas + rng.normal(0, scale, betas.size)


def split(x: FloatArray) -> tuple[FloatArray, FloatArray]:
    """Optimizer vector ``[γ_1..γ_p, β_1..β_p]`` → (γ, β)."""
    p = x.size // 2
    return x[:p], x[p:]


def join(gammas: FloatArray, betas: FloatArray) -> FloatArray:
    return np.concatenate(
        [np.asarray(gammas, dtype=np.float64), np.asarray(betas, dtype=np.float64)]
    )
