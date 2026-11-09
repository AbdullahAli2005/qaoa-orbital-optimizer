"""QUBO and Ising representations and conversions (P-07).

Conventions (used everywhere in the project):

- A solution is a 0/1 vector ``x`` indexed by variable ``i``.
- A **bitstring** is written in *variable order*: character ``i`` is ``x_i``
  (``"100"`` means ``x0 = 1``). Qiskit prints counts the other way round (qubit 0 is the
  rightmost character); use :func:`from_qiskit_bitstring` / :func:`to_qiskit_bitstring`.
- A **basis-state index** ``k`` has ``x_i = (k >> i) & 1`` — the same ordering as Qiskit
  statevectors, so :meth:`Ising.diagonal` lines up with ``Statevector.probabilities()``.
- Spins use ``x = (1 − z) / 2``: ``z = +1 ↔ x = 0`` (Qiskit's ``Z|0⟩ = +|0⟩``).
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
from numpy.typing import NDArray

FloatArray = NDArray[np.float64]
BitArray = NDArray[np.int8]

MAX_ENUMERATION_QUBITS = 26


def bits_to_array(bits: str | Sequence[int] | NDArray[np.integer]) -> BitArray:
    """``"0110"`` / ``[0, 1, 1, 0]`` → ``int8`` array in variable order."""
    if isinstance(bits, str):
        if not bits or set(bits) - {"0", "1"}:
            raise ValueError(f"not a bitstring: {bits!r}")
        return np.frombuffer(bits.encode(), dtype=np.uint8).astype(np.int8) - ord("0")
    arr = np.asarray(bits, dtype=np.int8)
    if arr.ndim != 1 or not np.isin(arr, (0, 1)).all():
        raise ValueError("expected a 1-D 0/1 vector")
    return arr


def array_to_bits(x: Sequence[int] | NDArray[np.integer]) -> str:
    return "".join("1" if v else "0" for v in np.asarray(x).tolist())


def from_qiskit_bitstring(bits: str) -> str:
    """Qiskit counts key (qubit 0 rightmost) → variable-order bitstring."""
    return bits.replace(" ", "")[::-1]


def to_qiskit_bitstring(bits: str) -> str:
    return bits[::-1]


def index_to_bits(index: int, n: int) -> BitArray:
    return np.array([(index >> i) & 1 for i in range(n)], dtype=np.int8)


def bits_to_index(x: Sequence[int] | NDArray[np.integer]) -> int:
    return int(sum(int(b) << i for i, b in enumerate(np.asarray(x).tolist())))


def basis_states(n: int, start: int = 0, stop: int | None = None) -> BitArray:
    """``(k, n)`` matrix of all basis states ``start..stop-1`` in index order."""
    idx = np.arange(start, (1 << n) if stop is None else stop, dtype=np.int64)
    return ((idx[:, None] >> np.arange(n, dtype=np.int64)) & 1).astype(np.int8)


@dataclass(frozen=True)
class Qubo:
    """``E(x) = offset + Σ_i linear_i x_i + Σ_{i<j} quadratic_ij x_i x_j`` (minimize).

    ``quadratic`` is strictly upper-triangular.
    """

    linear: FloatArray
    quadratic: FloatArray
    offset: float = 0.0

    def __post_init__(self) -> None:
        n = self.linear.shape[0]
        if self.linear.ndim != 1 or self.quadratic.shape != (n, n):
            raise ValueError("linear must be (n,) and quadratic (n, n)")
        if np.any(np.tril(self.quadratic) != 0):
            raise ValueError("quadratic must be strictly upper-triangular")

    @classmethod
    def from_terms(
        cls,
        n: int,
        linear: dict[int, float],
        quadratic: dict[tuple[int, int], float],
        offset: float = 0.0,
    ) -> Qubo:
        lin = np.zeros(n)
        quad = np.zeros((n, n))
        for i, v in linear.items():
            lin[i] += v
        for (i, j), v in quadratic.items():
            if i == j:
                lin[i] += v  # x_i² = x_i for binaries
            else:
                a, b = min(i, j), max(i, j)
                quad[a, b] += v
        return cls(lin, quad, float(offset))

    @property
    def n(self) -> int:
        return int(self.linear.shape[0])

    def energy(self, x: Sequence[int] | NDArray[np.integer] | str) -> float:
        v = bits_to_array(x) if isinstance(x, str) else np.asarray(x, dtype=np.float64)
        return float(self.offset + v @ self.linear + v @ self.quadratic @ v)

    def energies(self, xs: NDArray[np.integer]) -> FloatArray:
        """Vectorized energies for a ``(k, n)`` batch of solutions."""
        v = np.asarray(xs, dtype=np.float64)
        quad = np.einsum("ki,ij,kj->k", v, self.quadratic, v)
        return np.asarray(self.offset + v @ self.linear + quad, dtype=np.float64)

    def iter_energies(self, chunk_qubits: int = 18) -> Iterator[tuple[int, FloatArray]]:
        """Energies of all ``2**n`` basis states in index order, in chunks: ``(start, E)``."""
        if self.n > MAX_ENUMERATION_QUBITS:
            raise ValueError(f"refusing to enumerate 2**{self.n} states")
        total = 1 << self.n
        size = 1 << min(chunk_qubits, self.n)
        for start in range(0, total, size):
            yield start, self.energies(basis_states(self.n, start, min(start + size, total)))

    def all_energies(self) -> FloatArray:
        return np.concatenate([e for _, e in self.iter_energies()])

    def symmetric_matrix(self) -> FloatArray:
        """``Q`` with ``E(x) = offset + xᵀ Q x`` (linear terms on the diagonal)."""
        return np.diag(self.linear) + (self.quadratic + self.quadratic.T) / 2

    def to_ising(self) -> Ising:
        """Substitute ``x = (1 − z)/2``."""
        q = self.quadratic
        sym = q + q.T
        h = -self.linear / 2 - sym.sum(axis=1) / 4
        j = q / 4
        offset = self.offset + self.linear.sum() / 2 + q.sum() / 4
        return Ising(h, j, float(offset))

    def scaled(self, factor: float) -> Qubo:
        return Qubo(self.linear * factor, self.quadratic * factor, self.offset * factor)


@dataclass(frozen=True)
class Ising:
    """``E(z) = offset + Σ_i h_i z_i + Σ_{i<j} J_ij z_i z_j`` with ``z ∈ {±1}``."""

    h: FloatArray
    j: FloatArray
    offset: float = 0.0

    @property
    def n(self) -> int:
        return int(self.h.shape[0])

    def energy_spins(self, z: Sequence[int] | NDArray[np.integer]) -> float:
        v = np.asarray(z, dtype=np.float64)
        return float(self.offset + v @ self.h + v @ self.j @ v)

    def energy(self, x: Sequence[int] | NDArray[np.integer] | str) -> float:
        """Energy of a 0/1 solution (converted with ``z = 1 − 2x``)."""
        v = bits_to_array(x) if isinstance(x, str) else np.asarray(x)
        return self.energy_spins(1 - 2 * v.astype(np.int64))

    def diagonal(self) -> FloatArray:
        """Hamiltonian diagonal over basis-state indices (Qiskit ordering)."""
        if self.n > MAX_ENUMERATION_QUBITS:
            raise ValueError(f"refusing to build a 2**{self.n} diagonal")
        z = 1 - 2 * basis_states(self.n).astype(np.float64)
        quad = np.einsum("ki,ij,kj->k", z, self.j, z)
        return np.asarray(self.offset + z @ self.h + quad, dtype=np.float64)

    def terms(self, tol: float = 0.0) -> list[tuple[tuple[int, ...], float]]:
        """Non-zero ``((i,), h_i)`` and ``((i, j), J_ij)`` terms."""
        out: list[tuple[tuple[int, ...], float]] = [
            ((i,), float(v)) for i, v in enumerate(self.h) if abs(v) > tol
        ]
        rows, cols = np.nonzero(np.abs(self.j) > tol)
        out += [((int(a), int(b)), float(self.j[a, b])) for a, b in zip(rows, cols, strict=True)]
        return out

    def to_sparse_pauli_op(self) -> tuple[Any, float]:
        """Qiskit ``SparsePauliOp`` (qubit ``i`` ↔ variable ``i``) and the constant offset."""
        from qiskit.quantum_info import SparsePauliOp  # noqa: PLC0415 - heavy import

        terms = [(("Z", [i]), c) for (i,), c in ((t, c) for t, c in self.terms() if len(t) == 1)]
        terms += [(("ZZ", list(t)), c) for t, c in self.terms() if len(t) == 2]
        if not terms:
            return SparsePauliOp("I" * self.n, coeffs=[0.0]), self.offset
        op = SparsePauliOp.from_sparse_list([(p, q, c) for (p, q), c in terms], num_qubits=self.n)
        return op.simplify(), self.offset
