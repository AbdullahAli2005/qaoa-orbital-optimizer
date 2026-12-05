"""Fast exact QAOA statevector simulation in NumPy (the ``statevector`` backend).

For a diagonal cost Hamiltonian the QAOA state

    |γ, β⟩ = U_M(β_p) U_C(γ_p) ··· U_M(β_1) U_C(γ_1) |ψ₀⟩

needs no circuit simulation: ``U_C(γ) = exp(−iγ H_C)`` is an elementwise phase on the
precomputed energy vector, and the mixer is a product of single-qubit rotations applied
along one tensor axis at a time. Cost per layer is ``O(n · 2ⁿ)``.

Conventions match Qiskit (basis index ``k`` has qubit ``i`` = bit ``i`` = ``x_i``), so
results are directly comparable with :func:`core.solvers.quantum.circuits.build_qaoa_circuit`
run on ``qiskit.quantum_info.Statevector`` (checked in tests).

Mixers
------
- standard: ``exp(−iβ Σ X_i)``, initial state ``|+⟩^n``;
- warm start (Egger et al. 2021): per-qubit ``R_Y(θ_i) R_Z(2β) R_Y(−θ_i)`` with initial
  state ``⊗ R_Y(θ_i)|0⟩``; ``θ_i = π/2`` recovers the standard mixer exactly.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray

ComplexArray = NDArray[np.complex128]
FloatArray = NDArray[np.float64]

MAX_STATEVECTOR_QUBITS = 26


def _apply_1q(psi: ComplexArray, n: int, qubit: int, u: NDArray[np.complex128]) -> ComplexArray:
    """Apply the 2×2 unitary ``u`` to ``qubit`` (bit ``qubit`` of the basis index)."""
    view = psi.reshape(1 << (n - 1 - qubit), 2, 1 << qubit)
    a0, a1 = view[:, 0, :], view[:, 1, :]
    out = np.empty_like(view)
    out[:, 0, :] = u[0, 0] * a0 + u[0, 1] * a1
    out[:, 1, :] = u[1, 0] * a0 + u[1, 1] * a1
    return out.reshape(-1)


def _apply_1q_inplace(
    psi: ComplexArray, n: int, qubit: int, u: NDArray[np.complex128], tmp: ComplexArray
) -> None:
    """In-place variant of :func:`_apply_1q` using a half-size scratch buffer.

    Avoids the four full-size temporaries of the out-of-place version (about 2x faster:
    the simulation is memory-bound).
    """
    view = psi.reshape(1 << (n - 1 - qubit), 2, 1 << qubit)
    a0, a1 = view[:, 0, :], view[:, 1, :]
    t = tmp.reshape(a0.shape)
    np.multiply(a0, u[1, 0], out=t)  # t = u10 a0
    a0 *= u[0, 0]
    a0 += u[0, 1] * a1  # a0 = u00 a0 + u01 a1
    a1 *= u[1, 1]
    a1 += t  # a1 = u10 a0 + u11 a1


def _ry(theta: float) -> NDArray[np.complex128]:
    c, s = np.cos(theta / 2), np.sin(theta / 2)
    return np.array([[c, -s], [s, c]], dtype=np.complex128)


def _rz(phi: float) -> NDArray[np.complex128]:
    return np.diag([np.exp(-0.5j * phi), np.exp(0.5j * phi)]).astype(np.complex128)


def _rx(phi: float) -> NDArray[np.complex128]:
    c, s = np.cos(phi / 2), -1j * np.sin(phi / 2)
    return np.array([[c, s], [s, c]], dtype=np.complex128)


class QAOASimulator:
    """Exact QAOA probabilities for a diagonal cost Hamiltonian.

    ``energies`` is the cost diagonal over basis indices (e.g. ``qubo.all_energies()``);
    the phase uses ``energies / scale`` so ``γ`` lives on a problem-independent scale.
    """

    def __init__(
        self,
        energies: FloatArray,
        *,
        scale: float = 1.0,
        warm_thetas: Sequence[float] | FloatArray | None = None,
    ):
        size = energies.shape[0]
        n = size.bit_length() - 1
        if size != 1 << n or n < 1:
            raise ValueError("energies must have length 2**n")
        if n > MAX_STATEVECTOR_QUBITS:
            raise ValueError(
                f"statevector simulation is limited to {MAX_STATEVECTOR_QUBITS} qubits"
            )
        if scale <= 0:
            raise ValueError("scale must be positive")
        self.n = n
        self.energies = np.asarray(energies, dtype=np.float64)
        self.scale = float(scale)
        self._phase_energies = self.energies / self.scale
        self.thetas = (
            np.full(n, np.pi / 2)
            if warm_thetas is None
            else np.asarray(warm_thetas, dtype=np.float64)
        )
        if self.thetas.shape != (n,):
            raise ValueError("warm_thetas must have one angle per qubit")
        self.warm = warm_thetas is not None
        self._ry_pos = [_ry(t) for t in self.thetas]
        self._ry_neg = [_ry(-t) for t in self.thetas]
        self._psi0: ComplexArray | None = None
        self._tmp = np.empty(1 << (n - 1), dtype=np.complex128)

    def initial_state(self) -> ComplexArray:
        """The (parameter-independent) initial product state; computed once, then copied."""
        if self._psi0 is None:
            psi = np.zeros(1 << self.n, dtype=np.complex128)
            psi[0] = 1.0
            for q in range(self.n):
                _apply_1q_inplace(psi, self.n, q, self._ry_pos[q], self._tmp)
            self._psi0 = psi
        return self._psi0.copy()

    def state(
        self, gammas: Sequence[float] | FloatArray, betas: Sequence[float] | FloatArray
    ) -> ComplexArray:
        if len(gammas) != len(betas) or len(gammas) == 0:
            raise ValueError("need p >= 1 gammas and the same number of betas")
        psi = self.initial_state()
        for gamma, beta in zip(gammas, betas, strict=True):
            psi *= np.exp(-1j * gamma * self._phase_energies)
            if self.warm:
                rz = _rz(2 * beta)
                for q in range(self.n):
                    u = self._ry_pos[q] @ rz @ self._ry_neg[q]
                    _apply_1q_inplace(psi, self.n, q, u, self._tmp)
            else:
                rx = _rx(2 * beta)
                for q in range(self.n):
                    _apply_1q_inplace(psi, self.n, q, rx, self._tmp)
        return psi

    def probabilities(
        self, gammas: Sequence[float] | FloatArray, betas: Sequence[float] | FloatArray
    ) -> FloatArray:
        psi = self.state(gammas, betas)
        probs = np.asarray(psi.real**2 + psi.imag**2, dtype=np.float64)
        return np.asarray(probs / probs.sum(), dtype=np.float64)


# --------------------------------------------------------------------------- aggregation


def expectation(probs: FloatArray, energies: FloatArray) -> float:
    return float(probs @ energies)


def cvar(probs: FloatArray, energies: FloatArray, alpha: float) -> float:
    """Conditional value at risk: mean energy of the lowest ``alpha`` probability mass.

    Exact for a full distribution (the boundary state contributes fractionally), following
    Barkoutsos et al. 2020. ``alpha = 1`` is the plain expectation.
    """
    if not 0 < alpha <= 1:
        raise ValueError("alpha must be in (0, 1]")
    order = np.argsort(energies, kind="stable")
    p = probs[order]
    e = energies[order]
    cum = np.cumsum(p)
    k = int(np.searchsorted(cum, alpha - 1e-15))
    k = min(k, p.size - 1)
    mass_before = cum[k - 1] if k > 0 else 0.0
    total = float(p[:k] @ e[:k]) + (alpha - mass_before) * float(e[k])
    return total / alpha


def sample_cvar(sample_energies: FloatArray, counts: FloatArray, alpha: float) -> float:
    """CVaR of an empirical distribution given per-bitstring energies and counts."""
    probs = counts / counts.sum()
    return cvar(probs, sample_energies, alpha)
