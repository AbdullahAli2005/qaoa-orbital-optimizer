"""Simulated annealing on the penalty QUBO — strong heuristic baseline (C-07).

It samples the *same* QUBO energy landscape QAOA works on, so it is the most direct
classical comparison for the quantum solvers (and reports the same sample-distribution
metrics).

Backends:

- ``numpy`` (default): ``num_reads`` independent Metropolis chains run in lock-step,
  single-bit-flip sweeps, geometric inverse-temperature schedule, incremental local fields
  (``O(n)`` per flip). Each read returns the lowest-energy state it visited.
- ``dwave``: D-Wave's C++ ``SimulatedAnnealingSampler`` (``dwave-samplers``/``neal``), if
  installed. Returns each read's final state.

Default β range follows the usual heuristic: hot enough that the largest possible energy
change is accepted with probability 1/2, cold enough that the smallest is accepted with
probability 1/100.

The reported solution is the **best feasible** sample (lowest objective, then energy); if no
sample is feasible, the lowest-energy one. The distribution over reads is returned.
"""

from __future__ import annotations

import importlib
import math
from collections import Counter
from collections.abc import Callable
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray
from pydantic import Field, model_validator

from core.problems.base import GraphProblem
from core.problems.qubo import Qubo, array_to_bits
from core.solvers.base import RawSolution, Solver, SolverConfig, TracePoint, register
from core.utils.seeding import derive_seed
from core.utils.timing import Timer


class AnnealingConfig(SolverConfig):
    backend: Literal["numpy", "dwave"] = "numpy"
    num_reads: int = Field(default=100, ge=1, le=100_000)
    num_sweeps: int = Field(default=1000, ge=1, le=1_000_000)
    beta_min: float | None = Field(default=None, gt=0)
    beta_max: float | None = Field(default=None, gt=0)
    schedule: Literal["geometric", "linear"] = "geometric"
    trace_points: int = Field(default=50, ge=1, le=10_000)

    @model_validator(mode="after")
    def _betas(self) -> AnnealingConfig:
        if (self.beta_min is None) != (self.beta_max is None):
            raise ValueError("set both beta_min and beta_max, or neither")
        if (
            self.beta_min is not None
            and self.beta_max is not None
            and self.beta_min >= self.beta_max
        ):
            raise ValueError("beta_min must be < beta_max")
        return self


def default_beta_range(qubo: Qubo) -> tuple[float, float]:
    sym = qubo.quadratic + qubo.quadratic.T
    max_delta = float(np.max(np.abs(qubo.linear) + np.abs(sym).sum(axis=1)))
    coeffs = np.concatenate([np.abs(qubo.linear), np.abs(qubo.quadratic[qubo.quadratic != 0])])
    coeffs = coeffs[coeffs > 1e-12]
    min_delta = float(np.min(coeffs)) if coeffs.size else 1.0
    if max_delta <= 0:
        return 0.1, 1.0
    return math.log(2) / max_delta, max(math.log(100) / min_delta, math.log(2) / max_delta * 10)


def anneal_numpy(
    qubo: Qubo,
    betas: NDArray[np.float64],
    num_reads: int,
    seed: int,
    trace_every: int,
    timer: Timer,
    emit: Callable[[TracePoint], None] | None = None,
) -> tuple[NDArray[np.int8], NDArray[np.float64], list[TracePoint]]:
    """Run ``num_reads`` chains; return each chain's best state and energy, plus a trace."""
    rng = np.random.default_rng(seed)
    n = qubo.n
    sym = qubo.quadratic + qubo.quadratic.T
    x = rng.integers(0, 2, size=(num_reads, n)).astype(np.float64)
    field = qubo.linear + x @ sym  # ∂E/∂x_i given the other bits
    energy = qubo.energies(x)
    best_x = x.copy()
    best_e = energy.copy()
    trace: list[TracePoint] = []
    rows = np.arange(num_reads)
    for s, beta in enumerate(betas):
        uniforms = rng.random((n, num_reads))
        for i in range(n):
            flip = 1.0 - 2.0 * x[:, i]  # +1: 0→1, -1: 1→0
            delta = flip * field[:, i]
            accept = (delta <= 0) | (uniforms[i] < np.exp(-beta * np.maximum(delta, 0.0)))
            if not accept.any():
                continue
            idx = rows[accept]
            step = flip[idx]
            x[idx, i] += step
            field[idx] += step[:, None] * sym[i][None, :]
            energy[idx] += delta[idx]
        better = energy < best_e - 1e-12
        if better.any():
            best_e[better] = energy[better]
            best_x[better] = x[better]
        if s % trace_every == 0 or s == len(betas) - 1:
            point = TracePoint(iteration=s, value=float(np.min(best_e)), elapsed_s=timer.elapsed_s)
            trace.append(point)
            if emit is not None:
                emit(point)
    return best_x.astype(np.int8), best_e, trace


@register
class SimulatedAnnealingSolver(Solver[AnnealingConfig]):
    name = "simulated_annealing"
    family = "heuristic"
    description = "Simulated annealing on the penalty QUBO (numpy or D-Wave backend)."
    Config = AnnealingConfig

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        cfg: AnnealingConfig = self.config  # type: ignore[assignment]
        qubo = problem.qubo
        if cfg.beta_min is not None and cfg.beta_max is not None:
            b_min, b_max = cfg.beta_min, cfg.beta_max
        else:
            b_min, b_max = default_beta_range(qubo)
        chain_seed = derive_seed(seed, "annealing")

        with Timer() as timer:
            if cfg.backend == "numpy":
                betas = (
                    np.geomspace(b_min, b_max, cfg.num_sweeps)
                    if cfg.schedule == "geometric"
                    else np.linspace(b_min, b_max, cfg.num_sweeps)
                )
                trace_every = max(1, cfg.num_sweeps // cfg.trace_points)
                samples, energies, trace = anneal_numpy(
                    qubo, betas, cfg.num_reads, chain_seed, trace_every, timer, self._emit
                )
            else:
                samples, energies = _anneal_dwave(qubo, cfg, b_min, b_max, chain_seed)
                trace = [
                    TracePoint(
                        iteration=cfg.num_sweeps,
                        value=float(np.min(energies)),
                        elapsed_s=timer.elapsed_s,
                    )
                ]

        feasible = np.asarray(problem.is_feasible(samples))
        objective = np.asarray(problem.objective(samples), dtype=np.float64)
        if feasible.any():
            cand = np.flatnonzero(feasible)
            key = objective[cand] if problem.sense == "minimize" else -objective[cand]
            order = np.lexsort((energies[cand], key))
            chosen = int(cand[order[0]])
        else:
            chosen = int(np.argmin(energies))
        counts = Counter(array_to_bits(s) for s in samples)
        distribution = {b: c / len(samples) for b, c in counts.most_common()}
        extras: dict[str, Any] = {
            "beta_range": [b_min, b_max],
            "feasible_fraction": float(feasible.mean()),
            "lowest_energy": float(np.min(energies)),
            "mean_energy": float(energies.mean()),
            "n_unique_samples": len(counts),
        }
        return RawSolution(
            x=samples[chosen],
            status="feasible",
            trace=trace,
            trace_kind="energy",
            distribution=distribution,
            extras=extras,
        )


def _dwave_sampler_class() -> Any:
    """D-Wave's C++ sampler from ``dwave-samplers`` (or the older ``neal`` shim)."""
    for module in ("dwave.samplers", "neal"):
        try:
            return importlib.import_module(module).SimulatedAnnealingSampler
        except ImportError:
            continue
    raise ImportError("backend 'dwave' needs dwave-samplers or dwave-neal")


def _anneal_dwave(
    qubo: Qubo, cfg: AnnealingConfig, b_min: float, b_max: float, seed: int
) -> tuple[NDArray[np.int8], NDArray[np.float64]]:
    sampler_cls = _dwave_sampler_class()
    q: dict[tuple[int, int], float] = {(i, i): float(v) for i, v in enumerate(qubo.linear) if v}
    rows, cols = np.nonzero(qubo.quadratic)
    q |= {(int(a), int(b)): float(qubo.quadratic[a, b]) for a, b in zip(rows, cols, strict=True)}
    for i in range(qubo.n):  # keep every variable in the sample even if it has no bias
        q.setdefault((i, i), 0.0)
    result = sampler_cls().sample_qubo(
        q,
        num_reads=cfg.num_reads,
        num_sweeps=cfg.num_sweeps,
        beta_range=(b_min, b_max),
        beta_schedule_type=cfg.schedule,
        seed=seed % 2**31,  # the C++ sampler rejects seeds >= 2**31
    )
    samples = np.array([[s[i] for i in range(qubo.n)] for s in result.samples()], dtype=np.int8)
    energies = np.asarray(result.record.energy, dtype=np.float64) + qubo.offset
    return samples, energies
