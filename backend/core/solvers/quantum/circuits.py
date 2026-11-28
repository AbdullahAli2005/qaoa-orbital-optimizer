"""QAOA circuits in Qiskit and their resource metrics (Q-08).

The circuit is built directly from the Ising form ``E(z) = c + Σ h_i Z_i + Σ J_ij Z_i Z_j``
(divided by ``scale``) with one ``RZ``/``RZZ`` per term — the same unitary the NumPy
simulator applies (global phases aside):

- cost layer ``exp(−iγ H/scale)``: ``RZ(2γ h_i / scale)`` and ``RZZ(2γ J_ij / scale)``;
- standard mixer ``exp(−iβ Σ X)``: ``RX(2β)`` per qubit;
- warm-start mixer: ``RY(−θ_i) · RZ(2β) · RY(θ_i)`` per qubit, initial state ``RY(θ_i)|0⟩``.

Resource metrics are reported for two compilations: *logical* (all-to-all connectivity,
``{rz, sx, x, cx}`` basis — the algorithm's intrinsic cost) and, when a hardware/fake
backend is given, *target* (its native gates and coupling map, including routing SWAPs).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray

from core.problems.qubo import Ising

LOGICAL_BASIS = ("rz", "sx", "x", "cx")
Angles = Sequence[float] | NDArray[np.float64]
TWO_QUBIT_GATES = frozenset({"cx", "cz", "ecr", "rzz", "swap", "iswap", "rxx", "ryy"})


def build_qaoa_circuit(
    ising: Ising,
    p: int,
    *,
    scale: float = 1.0,
    warm_thetas: Angles | None = None,
    measure: bool = True,
) -> Any:
    """Parametrized QAOA circuit with parameter vectors ``gamma[0..p-1]`` and ``beta[0..p-1]``."""
    from qiskit import QuantumCircuit  # noqa: PLC0415 - heavy import
    from qiskit.circuit import ParameterVector  # noqa: PLC0415

    if p < 1:
        raise ValueError("p must be >= 1")
    n = ising.n
    gammas = ParameterVector("gamma", p)
    betas = ParameterVector("beta", p)
    qc = QuantumCircuit(n, name=f"qaoa_p{p}")
    thetas = None if warm_thetas is None else [float(t) for t in warm_thetas]
    if thetas is None:
        qc.h(range(n))
    else:
        for q, t in enumerate(thetas):
            qc.ry(t, q)
    terms = ising.terms()
    linear = [(t[0], v / scale) for t, v in terms if len(t) == 1]
    quadratic = [(t[0], t[1], v / scale) for t, v in terms if len(t) == 2]
    for layer in range(p):
        for i, h in linear:
            qc.rz(2 * h * gammas[layer], i)
        for a, b, j in quadratic:
            qc.rzz(2 * j * gammas[layer], a, b)
        for q in range(n):
            if thetas is None:
                qc.rx(2 * betas[layer], q)
            else:
                qc.ry(-thetas[q], q)
                qc.rz(2 * betas[layer], q)
                qc.ry(thetas[q], q)
    if measure:
        qc.measure_all()
    return qc


def parameter_values(circuit: Any, gammas: Angles, betas: Angles) -> list[float]:
    """Values for ``circuit.parameters`` (in Qiskit's order), looked up by vector name/index."""
    vectors = {"gamma": gammas, "beta": betas}
    return [float(vectors[param.vector.name][param.index]) for param in circuit.parameters]


def two_qubit_count(circuit: Any) -> int:
    return int(sum(c for name, c in circuit.count_ops().items() if name in TWO_QUBIT_GATES))


def circuit_metrics(circuit: Any) -> dict[str, Any]:
    ops = {str(k): int(v) for k, v in circuit.count_ops().items()}
    return {
        "depth": int(circuit.depth()),
        "size": int(circuit.size()),
        "two_qubit_gates": two_qubit_count(circuit),
        "two_qubit_depth": int(circuit.depth(lambda instr: instr.operation.num_qubits == 2)),
        "num_qubits": int(circuit.num_qubits),
        "num_parameters": int(circuit.num_parameters),
        "ops": ops,
    }


def transpile_logical(circuit: Any, *, optimization_level: int = 1, seed: int = 0) -> Any:
    from qiskit.transpiler import generate_preset_pass_manager  # noqa: PLC0415

    pm = generate_preset_pass_manager(
        optimization_level=optimization_level, basis_gates=list(LOGICAL_BASIS), seed_transpiler=seed
    )
    return pm.run(circuit)


def transpile_for_backend(
    circuit: Any, backend: Any, *, optimization_level: int = 1, seed: int = 0
) -> Any:
    from qiskit.transpiler import generate_preset_pass_manager  # noqa: PLC0415

    pm = generate_preset_pass_manager(
        optimization_level=optimization_level, backend=backend, seed_transpiler=seed
    )
    return pm.run(circuit)


def logical_metrics(
    ising: Ising,
    p: int,
    *,
    warm_thetas: Angles | None = None,
    optimization_level: int = 1,
    seed: int = 0,
) -> dict[str, Any]:
    qc = build_qaoa_circuit(ising, p, warm_thetas=warm_thetas, measure=False)
    return circuit_metrics(transpile_logical(qc, optimization_level=optimization_level, seed=seed))


def angle_bounds(p: int) -> list[tuple[float, float]]:
    """Box for ``[γ..., β...]`` used by bounded optimizers (γ ∈ [−π, π], β ∈ [−π/2, π/2])."""
    return [(-np.pi, np.pi)] * p + [(-np.pi / 2, np.pi / 2)] * p
