"""QAOA engine and the vanilla ``qaoa`` solver (Q-02, Q-07, Q-08, Q-11).

One engine serves all QAOA variants (``qaoa``, ``cvar_qaoa``, ``warm_start_qaoa``); they
differ only in config defaults. A solve:

1. **Hamiltonian.** The penalty QUBO's Ising form, normalized by its largest coefficient
   (``normalize``) so angles live on a problem-independent scale. Reported energies are
   always in original QUBO units.
2. **Backend.** An executor from :mod:`.backends`. With ``optimize_on = "statevector"``
   the angles are optimized on the exact simulator and only the final distribution is
   sampled on the chosen backend — the default for IBM hardware, where each objective call
   would be a queued job.
3. **Optimization.** ``n_restarts`` independent starts (``init`` strategy, perturbed or
   re-drawn per restart); ``interp`` grows the depth 1 → p, reusing each optimum. Every
   objective evaluation is recorded in the trace.
4. **Final distribution and extraction (Q-07).** ``final_shots`` samples are drawn (from the
   exact distribution on the statevector backend). Reported: the *best feasible* sampled
   bitstring (the solution), the *most probable* bitstring, feasible/success
   probabilities, expectation and CVaR, and the top-k distribution.
5. **Resources (Q-08).** Logical circuit (all-to-all, ``{rz, sx, x, cx}``) and, for device
   backends, the routed target circuit: depth, size, 2-qubit gates; plus evaluations and
   total shots.

Seeding (Q-11): one base seed fans out (:class:`core.utils.seeding.SeedBundle`) into
independent streams for initialization, each restart's optimizer, the simulator, the
transpiler and final sampling.
"""

from __future__ import annotations

from typing import Any, Literal

import numpy as np
from pydantic import Field, model_validator

from core.problems.base import GraphProblem
from core.problems.qubo import array_to_bits, basis_states, bits_to_array, bits_to_index
from core.solvers.base import RawSolution, Solver, SolverConfig, TracePoint, register
from core.solvers.quantum import circuits
from core.solvers.quantum.backends import BackendKind, Distribution, Executor, make_executor
from core.solvers.quantum.initialization import (
    InitStrategy,
    interp,
    join,
    linear_ramp,
    perturb,
    random_angles,
    split,
)
from core.solvers.quantum.noise import NoiseConfig
from core.solvers.quantum.optimizers import OptimizerName, minimize
from core.solvers.quantum.relaxation import lp_relaxation, warm_start_angles
from core.utils.seeding import SeedBundle, derive_seed
from core.utils.timing import Timer

ENERGY_TOL = 1e-9
FULL_ENUMERATION_MAX = 24


class QAOAConfig(SolverConfig):
    p: int = Field(default=1, ge=1, le=12, description="number of QAOA layers")
    optimizer: OptimizerName = "COBYLA"
    maxiter: int = Field(default=200, ge=1, le=100_000, description="per optimization run")
    tol: float | None = Field(default=1e-6, gt=0)
    init: InitStrategy = "linear_ramp"
    initial_point: list[float] | None = Field(
        default=None, description="[gamma_1..gamma_p, beta_1..beta_p]"
    )
    ramp_dt: float = Field(default=0.75, gt=0)
    n_restarts: int = Field(default=1, ge=1, le=100)
    objective: Literal["expectation", "cvar"] = "expectation"
    alpha: float = Field(default=1.0, gt=0, le=1, description="CVaR tail fraction")
    warm_start: bool = False
    epsilon: float = Field(default=0.25, gt=0, lt=0.5, description="warm-start regularization")
    backend: BackendKind = "statevector"
    optimize_on: Literal["backend", "statevector"] | None = Field(
        default=None, description="default: statevector for ibm_runtime, else the backend"
    )
    shots: int = Field(default=1024, ge=1, le=1_000_000, description="per objective call")
    final_shots: int = Field(default=4096, ge=1, le=1_000_000)
    noise: NoiseConfig = Field(default_factory=NoiseConfig)
    fake_backend: str = "FakeBrisbane"
    ibm_backend: str | None = Field(
        default=None, description="device name, 'least_busy', or fake_* for a dry run"
    )
    optimization_level: int = Field(default=1, ge=0, le=3)
    normalize: bool = True
    compute_metrics: bool = True
    max_qubits: int = Field(default=22, ge=1, le=26)
    top_k: int = Field(default=64, ge=1, le=4096)
    track_bitstrings: list[str] | None = Field(
        default=None,
        max_length=4096,
        description="report the exact total probability of these bitstrings "
        "(benchmarks pass the constrained-optimal solutions here)",
    )

    @model_validator(mode="after")
    def _check(self) -> QAOAConfig:
        if self.init == "fixed":
            if self.initial_point is None or len(self.initial_point) != 2 * self.p:
                raise ValueError("init='fixed' needs initial_point with 2*p values")
        elif self.initial_point is not None:
            raise ValueError("initial_point is only used with init='fixed'")
        if self.objective == "expectation" and self.alpha != 1.0:
            raise ValueError("alpha < 1 requires objective='cvar'")
        return self


def _energy_scale(problem: GraphProblem, normalize: bool) -> float:
    if not normalize:
        return 1.0
    ising = problem.ising
    coeffs = np.concatenate([np.abs(ising.h), np.abs(ising.j[ising.j != 0])])
    top = float(np.max(coeffs)) if coeffs.size else 0.0
    return top if top > 0 else 1.0


def _feasible_mass(problem: GraphProblem, dist: Distribution) -> float:
    """Probability of sampling a feasible bitstring (exact for exact distributions)."""
    if not dist.exact:
        assert dist.states is not None
        return float(dist.probs[np.asarray(problem.is_feasible(dist.states))].sum())
    total, size = 0.0, 1 << 18
    for start in range(0, dist.probs.size, size):
        stop = min(start + size, dist.probs.size)
        feasible = np.asarray(problem.is_feasible(basis_states(dist.n, start, stop)))
        total += float(dist.probs[start:stop][feasible].sum())
    return total


def ratios(objective: Any, feasible: Any, optimum: float, sense: str) -> np.ndarray:
    """Vectorized ARCHITECTURE §8.1 approximation ratio (infeasible → 0)."""
    obj = np.asarray(objective, dtype=np.float64)
    if sense == "minimize":
        with np.errstate(divide="ignore", invalid="ignore"):
            r = np.where(obj > 0, optimum / obj, 1.0 if optimum <= 0 else 0.0)
    else:
        r = obj / optimum if optimum > 0 else np.ones_like(obj)
    return np.where(np.asarray(feasible, dtype=bool), np.clip(r, 0.0, 1.0), 0.0)


def _expected_ratio(problem: GraphProblem, dist: Distribution, optimum: float) -> float:
    """E_x~dist[r(x)]: the approximation ratio of one random sample, averaged exactly.

    Unlike the best-of-``final_shots`` ratio (which saturates at 1 whenever the shots cover
    the low-energy states, i.e. at every simulable size), this measures the state itself.
    """
    if not dist.exact:
        assert dist.states is not None
        r = ratios(
            problem.objective(dist.states), problem.is_feasible(dist.states), optimum, problem.sense
        )
        return float(dist.probs @ r)
    total, size = 0.0, 1 << 18
    for start in range(0, dist.probs.size, size):
        stop = min(start + size, dist.probs.size)
        states = basis_states(dist.n, start, stop)
        r = ratios(problem.objective(states), problem.is_feasible(states), optimum, problem.sense)
        total += float(dist.probs[start:stop] @ r)
    return total


class QAOASolverBase(Solver[QAOAConfig]):
    family = "quantum"
    Config = QAOAConfig

    def __init__(self, config: QAOAConfig | dict[str, Any] | None = None, *, service: Any = None):
        super().__init__(config)
        self.service = service  # IBM Runtime service (credentials never enter the config)

    def _limit(self) -> int:
        return int(self.config.max_qubits)  # type: ignore[attr-defined]

    def _warmup(self) -> None:
        cfg: QAOAConfig = self.config  # type: ignore[assignment]
        if cfg.compute_metrics or cfg.backend != "statevector":
            import qiskit  # noqa: F401, PLC0415
            import qiskit_aer  # noqa: F401, PLC0415
        if cfg.backend in ("ibm_runtime", "fake_backend"):
            import qiskit_ibm_runtime  # noqa: F401, PLC0415

    # ------------------------------------------------------------------ solve

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        cfg: QAOAConfig = self.config  # type: ignore[assignment]
        seeds = SeedBundle.from_base(seed)
        qubo = problem.qubo
        n = problem.n_qubits
        energies = qubo.all_energies() if n <= FULL_ENUMERATION_MAX else None
        scale = _energy_scale(problem, cfg.normalize)

        thetas = None
        extras: dict[str, Any] = {"energy_scale": scale}
        if cfg.warm_start:
            relaxed, lp_obj = lp_relaxation(problem)
            thetas = warm_start_angles(relaxed, cfg.epsilon)
            extras["warm_start"] = {
                "lp_solution": relaxed.round(6).tolist(),
                "lp_objective": lp_obj,
                "n_fractional": int(np.sum((relaxed > 1e-6) & (relaxed < 1 - 1e-6))),
            }

        def executor(kind: BackendKind) -> tuple[Executor, dict[str, Any] | None]:
            return make_executor(
                kind,
                qubo=qubo,
                energies=energies,
                scale=scale,
                p=cfg.p,
                thetas=thetas,
                noise=cfg.noise,
                fake_name=cfg.fake_backend,
                ibm_backend=cfg.ibm_backend,
                optimization_level=cfg.optimization_level,
                seed_simulator=seeds.simulator,
                seed_transpiler=seeds.transpiler,
                service=self.service,
            )

        final_exec, target_metrics = executor(cfg.backend)
        optimize_on = cfg.optimize_on or (
            "statevector" if cfg.backend == "ibm_runtime" else "backend"
        )
        opt_exec = final_exec if optimize_on == "backend" else executor("statevector")[0]

        trace: list[TracePoint] = []
        with Timer() as timer:

            def objective(x: np.ndarray) -> float:
                g, b = split(x)
                value = opt_exec.run(g, b, cfg.shots).objective(cfg.objective, cfg.alpha)
                point = TracePoint(iteration=len(trace), value=value, elapsed_s=timer.elapsed_s)
                trace.append(point)
                self._emit(point)
                return value

            restarts = [self._optimize(objective, cfg, seed, r) for r in range(cfg.n_restarts)]
            best = min(restarts, key=lambda run: run["fun"])
            gammas, betas = split(np.asarray(best["x"], dtype=np.float64))
            final = final_exec.run(gammas, betas, cfg.final_shots)

        chosen, extraction = self._extract(problem, final, cfg, seeds)
        extras.update(extraction)
        extras.update(
            {
                "optimal_gammas": gammas.tolist(),
                "optimal_betas": betas.tolist(),
                "optimize_on": optimize_on if cfg.backend != "statevector" else "statevector",
                "n_evals": len(trace),
                "total_shots": final_exec.total_shots
                + (opt_exec.total_shots if opt_exec is not final_exec else 0),
                "restarts": [
                    {"fun": r["fun"], "nfev": r["nfev"], "stages": r["stages"]} for r in restarts
                ],
                "best_restart": restarts.index(best),
                "objective_value": best["fun"],
                "backend": {"kind": cfg.backend, **final_exec.info},
                "ground_energy": float(np.min(energies)) if energies is not None else None,
            }
        )
        if cfg.compute_metrics:
            extras["circuit"] = {
                "logical": circuits.logical_metrics(
                    problem.ising,
                    cfg.p,
                    warm_thetas=thetas,
                    optimization_level=cfg.optimization_level,
                    seed=seeds.transpiler,
                ),
                "target": target_metrics,
            }
        return RawSolution(
            x=chosen,
            status="feasible",
            trace=trace,
            trace_kind="energy",
            distribution=final.top(cfg.top_k),
            extras=extras,
        )

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _optimize(objective: Any, cfg: QAOAConfig, seed: int, restart: int) -> dict[str, Any]:
        rng = np.random.default_rng(derive_seed(seed, "init", restart))
        opt_seed = derive_seed(seed, "optimizer", restart)

        def run(x0: np.ndarray) -> Any:
            return minimize(
                objective, x0, method=cfg.optimizer, maxiter=cfg.maxiter, tol=cfg.tol, seed=opt_seed
            )

        stages: list[dict[str, Any]] = []
        if cfg.init == "interp":
            g, b = linear_ramp(1, cfg.ramp_dt)
            if restart:
                g, b = perturb(g, b, rng)
            for depth in range(1, cfg.p + 1):
                res = run(join(g, b))
                stages.append({"p": depth, "fun": res.fun, "nfev": res.nfev})
                g, b = split(res.x)
                if depth < cfg.p:
                    g, b = interp(g, b)
            return {
                "x": res.x.tolist(),
                "fun": res.fun,
                "nfev": sum(s["nfev"] for s in stages),
                "stages": stages,
            }

        if cfg.init == "fixed":
            assert cfg.initial_point is not None
            g, b = split(np.asarray(cfg.initial_point, dtype=np.float64))
            if restart:
                g, b = perturb(g, b, rng)
        elif cfg.init == "random":
            g, b = random_angles(cfg.p, rng)
        else:
            g, b = linear_ramp(cfg.p, cfg.ramp_dt)
            if restart:
                g, b = perturb(g, b, rng)
        res = run(join(g, b))
        return {
            "x": res.x.tolist(),
            "fun": res.fun,
            "nfev": res.nfev,
            "stages": [{"p": cfg.p, "fun": res.fun, "nfev": res.nfev}],
        }

    @staticmethod
    def _extract(
        problem: GraphProblem, final: Distribution, cfg: QAOAConfig, seeds: SeedBundle
    ) -> tuple[np.ndarray, dict[str, Any]]:
        """Best-feasible and most-probable bitstrings plus distribution statistics (Q-07)."""
        if final.exact:
            states, counts = final.sample(cfg.final_shots, np.random.default_rng(seeds.sampler))
        else:
            assert final.states is not None
            states, counts = final.states, final.probs * final.shots

        feasible = np.asarray(problem.is_feasible(states))
        objective = np.asarray(problem.objective(states), dtype=np.float64)
        energies = problem.qubo.energies(states)

        top_idx = int(np.argmax(final.probs))
        most_probable = final.rows(np.array([top_idx], dtype=np.int64))[0]
        mp_eval = problem.evaluate(most_probable)

        if feasible.any():
            cand = np.flatnonzero(feasible)
            key = objective[cand] if problem.sense == "minimize" else -objective[cand]
            chosen = states[int(cand[np.lexsort((energies[cand], key))[0]])]
            source = "best_feasible_sample"
        else:
            chosen = most_probable
            source = "most_probable"

        e_min = float(np.min(final.energies)) if final.exact else None
        ground = (
            e_min
            if final.exact
            else (
                float(np.min(problem.qubo.all_energies()))
                if problem.n_qubits <= FULL_ENUMERATION_MAX
                else None
            )
        )
        success = (
            float(final.probs[np.abs(final.energies - ground) <= ENERGY_TOL].sum())
            if ground is not None
            else None
        )
        tracked = None
        expected_ratio = None
        if cfg.track_bitstrings:
            reference = next((b for b in cfg.track_bitstrings if len(b) == problem.n_qubits), None)
            if reference is not None:
                optimum = float(problem.evaluate(reference).objective)
                expected_ratio = _expected_ratio(problem, final, optimum)
            wanted = {b for b in cfg.track_bitstrings if len(b) == problem.n_qubits}
            if final.exact:
                idx = np.array([bits_to_index(bits_to_array(b)) for b in wanted], dtype=np.int64)
                tracked = float(final.probs[idx].sum()) if idx.size else 0.0
            else:
                assert final.states is not None
                hits = [i for i, row in enumerate(final.states) if array_to_bits(row) in wanted]
                tracked = float(final.probs[hits].sum()) if hits else 0.0
        return chosen, {
            "tracked_probability": tracked,
            "expected_ratio": expected_ratio,
            "solution_source": source,
            "most_probable": {
                "bitstring": array_to_bits(most_probable),
                "probability": float(final.probs[top_idx]),
                "feasible": mp_eval.feasible,
                "objective": mp_eval.objective,
            },
            "expected_energy": final.expectation(),
            "cvar_energy": final.cvar(cfg.alpha),
            "feasible_probability": _feasible_mass(problem, final),
            "success_probability": success,
            "sampled_feasible_fraction": float(counts[feasible].sum() / counts.sum()),
            "n_unique_samples": int(states.shape[0]),
            "final_exact": final.exact,
        }


@register
class QAOASolver(QAOASolverBase):
    name = "qaoa"
    description = "Vanilla QAOA (expectation objective) on statevector, Aer, noisy or IBM backends."
    Config = QAOAConfig
