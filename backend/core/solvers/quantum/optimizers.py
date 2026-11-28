"""Classical optimizers for the QAOA angles (Q-03).

- ``COBYLA`` (scipy): derivative-free trust region; the usual default for exact
  expectation values.
- ``L-BFGS-B`` (scipy): quasi-Newton with finite-difference gradients; best with exact
  (statevector) objectives — shot noise breaks finite differences.
- ``SPSA``: simultaneous-perturbation stochastic approximation (Spall 1998), two objective
  calls per iteration regardless of dimension and robust to shot/hardware noise. Gains use
  Spall's exponents (0.602, 0.101) with the step size calibrated from a few initial gradient
  estimates. Seeded, so runs are reproducible.

All share one signature and return the best point *evaluated* (not just the last iterate),
together with the number of objective evaluations.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from scipy.optimize import minimize as scipy_minimize

OptimizerName = Literal["COBYLA", "L-BFGS-B", "SPSA"]
FloatArray = NDArray[np.float64]


@dataclass
class OptimizeResult:
    x: FloatArray
    fun: float
    nfev: int
    nit: int
    message: str


class _Tracked:
    """Wraps the objective: counts calls and remembers the best point seen."""

    def __init__(self, fun: Callable[[FloatArray], float]):
        self.fun = fun
        self.nfev = 0
        self.best_x: FloatArray | None = None
        self.best_f = np.inf

    def __call__(self, x: FloatArray) -> float:
        value = float(self.fun(np.asarray(x, dtype=np.float64)))
        self.nfev += 1
        if value < self.best_f:
            self.best_f, self.best_x = value, np.array(x, dtype=np.float64)
        return value


def spsa(
    fun: Callable[[FloatArray], float],
    x0: FloatArray,
    *,
    maxiter: int,
    seed: int,
    c: float = 0.1,
    target_step: float = 0.2,
    alpha: float = 0.602,
    gamma: float = 0.101,
    calibration_steps: int = 5,
) -> OptimizeResult:
    rng = np.random.default_rng(seed)
    x = np.array(x0, dtype=np.float64)
    big_a = 0.1 * maxiter

    def delta() -> FloatArray:
        return np.asarray(rng.choice([-1.0, 1.0], size=x.size), dtype=np.float64)

    # Calibrate a so that the first steps move by ~target_step (Spall's recommendation).
    grads = []
    for _ in range(calibration_steps):
        d = delta()
        grads.append(abs(fun(x + c * d) - fun(x - c * d)) / (2 * c))
    g0 = float(np.mean(grads)) or 1e-8
    a = target_step * (big_a + 1) ** alpha / g0

    nit = 0
    for k in range(maxiter):
        ak = a / (k + 1 + big_a) ** alpha
        ck = c / (k + 1) ** gamma
        d = delta()
        diff = fun(x + ck * d) - fun(x - ck * d)
        x = x - ak * diff / (2 * ck) * d
        nit += 1
    return OptimizeResult(x=x, fun=fun(x), nfev=0, nit=nit, message="SPSA finished")


def minimize(
    fun: Callable[[FloatArray], float],
    x0: FloatArray,
    *,
    method: OptimizerName,
    maxiter: int,
    tol: float | None,
    seed: int,
    rhobeg: float = 0.3,
) -> OptimizeResult:
    """Minimize ``fun`` from ``x0``; returns the best evaluated point."""
    tracked = _Tracked(fun)
    if method == "SPSA":
        res = spsa(tracked, np.asarray(x0, dtype=np.float64), maxiter=maxiter, seed=seed)
        message, nit = res.message, res.nit
    elif method == "COBYLA":
        out = scipy_minimize(
            tracked, x0, method="COBYLA", tol=tol, options={"maxiter": maxiter, "rhobeg": rhobeg}
        )
        message, nit = str(out.message), int(getattr(out, "nit", 0) or 0)
    elif method == "L-BFGS-B":
        out = scipy_minimize(tracked, x0, method="L-BFGS-B", tol=tol, options={"maxiter": maxiter})
        message, nit = str(out.message), int(out.nit)
    else:
        raise ValueError(f"unknown optimizer {method!r}")
    assert tracked.best_x is not None
    return OptimizeResult(
        x=tracked.best_x, fun=tracked.best_f, nfev=tracked.nfev, nit=nit, message=message
    )
