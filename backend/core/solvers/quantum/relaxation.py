"""LP relaxation used by warm-start QAOA (Q-06; Egger, Mareček & Woerner, Quantum 5, 479, 2021).

1. Solve the continuous relaxation of the *constrained* problem with an LP
   (``scipy.optimize.linprog``/HiGHS): ``0 ≤ x ≤ 1`` plus the edge constraints.
2. Regularize: ``c_i = clip(x*_i, ε, 1 − ε)`` so no qubit starts frozen in a basis state.
3. Initial state ``⊗ R_Y(θ_i)|0⟩`` with ``θ_i = 2 arcsin √c_i`` (so ``P(x_i = 1) = c_i``),
   and the matching mixer ``R_Y(θ_i) R_Z(2β) R_Y(−θ_i)``.

Vertex-cover and independent-set LPs have half-integral optima (values 0, ½, 1). Variables
at ½ get ``θ = π/2`` — exactly the standard QAOA start — so the warm start only biases the
variables the LP fixes to 0 or 1.
"""

from __future__ import annotations

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import linprog

from core.problems.base import GraphProblem

FloatArray = NDArray[np.float64]


def lp_relaxation(problem: GraphProblem) -> tuple[FloatArray, float]:
    """Optimal fractional solution and its objective (a bound on the integer optimum)."""
    n, edges = problem.n_qubits, problem.edges
    m = edges.shape[0]
    a_ub = np.zeros((m, n))
    a_ub[np.arange(m), edges[:, 0]] = 1.0
    a_ub[np.arange(m), edges[:, 1]] = 1.0
    if problem.kind == "vertex_cover":  # x_a + x_b >= 1  ->  -x_a - x_b <= -1
        res = linprog(problem.weights, A_ub=-a_ub, b_ub=-np.ones(m), bounds=(0, 1), method="highs")
    else:
        res = linprog(-problem.weights, A_ub=a_ub, b_ub=np.ones(m), bounds=(0, 1), method="highs")
    if not res.success:
        raise RuntimeError(f"LP relaxation failed: {res.message}")
    x = np.clip(np.asarray(res.x, dtype=np.float64), 0.0, 1.0)
    return x, float(problem.weights @ x)


def warm_start_angles(relaxed: FloatArray, epsilon: float) -> FloatArray:
    c = np.clip(relaxed, epsilon, 1.0 - epsilon)
    return np.asarray(2.0 * np.arcsin(np.sqrt(c)), dtype=np.float64)
