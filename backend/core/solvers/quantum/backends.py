"""Execution backends behind one interface (Q-01).

An :class:`Executor` turns QAOA angles into a :class:`Distribution` over bitstrings:

=================  =====================================================================
``statevector``    exact probabilities (NumPy simulator); no shot noise
``aer``            ideal Aer sampling with ``shots``
``aer_noisy``      Aer sampling with a depolarizing + readout noise model
``fake_backend``   Aer sampling with an IBM device snapshot's noise model, on its
                   coupling map (routing SWAPs included)
``ibm_runtime``    Qiskit Runtime sampler on IBM hardware — or, for a ``fake_*``
                   device name, the *same code path* in local mode (a dry run)
=================  =====================================================================

Sampled bitstrings come back from Qiskit with qubit 0 rightmost and are converted to the
project's variable order (``x_0`` first).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

import numpy as np
from numpy.typing import NDArray

from core.problems.qubo import Qubo, array_to_bits, bits_to_array
from core.solvers.quantum import circuits
from core.solvers.quantum.circuits import Angles
from core.solvers.quantum.noise import NoiseConfig, build_noise_model, fake_backend
from core.solvers.quantum.simulator import QAOASimulator, cvar, expectation

BackendKind = Literal["statevector", "aer", "aer_noisy", "fake_backend", "ibm_runtime"]
FloatArray = NDArray[np.float64]


@dataclass
class Distribution:
    """Either an exact distribution over all ``2**n`` basis states (states implicit in the
    index, never materialized) or an empirical one over explicitly listed sampled states."""

    n: int
    probs: FloatArray  # (k,) sums to 1
    energies: FloatArray  # (k,) QUBO energies (unscaled)
    exact: bool
    states: NDArray[np.int8] | None = None  # (k, n) in variable order; None when exact
    shots: int = 0

    def rows(self, idx: NDArray[np.int64]) -> NDArray[np.int8]:
        if self.states is not None:
            return self.states[idx]
        return ((idx[:, None] >> np.arange(self.n, dtype=np.int64)) & 1).astype(np.int8)

    def expectation(self) -> float:
        return expectation(self.probs, self.energies)

    def cvar(self, alpha: float) -> float:
        return cvar(self.probs, self.energies, alpha)

    def objective(self, kind: str, alpha: float) -> float:
        return self.expectation() if kind == "expectation" else self.cvar(alpha)

    def top(self, k: int) -> dict[str, float]:
        order = np.argsort(-self.probs, kind="stable")[:k]
        rows = self.rows(order.astype(np.int64))
        return {
            array_to_bits(r): float(self.probs[i])
            for r, i in zip(rows, order, strict=True)
            if self.probs[i] > 0
        }

    def sample(self, shots: int, rng: np.random.Generator) -> tuple[NDArray[np.int8], FloatArray]:
        """``shots`` draws → (unique states, counts). Empirical distributions are resampled."""
        idx = rng.choice(self.probs.size, size=shots, p=self.probs)
        uniq, counts = np.unique(idx, return_counts=True)
        return self.rows(uniq.astype(np.int64)), counts.astype(np.float64)


@dataclass
class Executor:
    """Base executor; subclasses implement :meth:`run`."""

    kind: BackendKind
    info: dict[str, Any] = field(default_factory=dict)
    exact: bool = False
    total_shots: int = 0
    n_runs: int = 0

    def run(self, gammas: Angles, betas: Angles, shots: int) -> Distribution:
        raise NotImplementedError


class StatevectorExecutor(Executor):
    def __init__(self, energies: FloatArray, scale: float, thetas: Angles | None):
        super().__init__(kind="statevector", info={"engine": "numpy"}, exact=True)
        self.sim = QAOASimulator(energies, scale=scale, warm_thetas=thetas)
        self.energies = energies

    def run(self, gammas: Angles, betas: Angles, shots: int = 0) -> Distribution:
        self.n_runs += 1
        probs = self.sim.probabilities(gammas, betas)
        return Distribution(self.sim.n, probs, self.energies, exact=True)


class SamplerExecutor(Executor):
    """Runs an ISA circuit on a Qiskit ``SamplerV2`` (Aer or IBM Runtime)."""

    def __init__(
        self, kind: BackendKind, qubo: Qubo, circuit: Any, sampler: Any, info: dict[str, Any]
    ):
        super().__init__(kind=kind, info=info, exact=False)
        self.qubo = qubo
        self.circuit = circuit
        self.sampler = sampler

    def run(self, gammas: Angles, betas: Angles, shots: int) -> Distribution:
        values = circuits.parameter_values(self.circuit, gammas, betas)
        result = self.sampler.run([(self.circuit, values)], shots=shots).result()
        counts: dict[str, int] = result[0].data.meas.get_counts()
        self.n_runs += 1
        self.total_shots += shots
        keys = list(counts)
        states = np.array([bits_to_array(k.replace(" ", "")[::-1]) for k in keys], dtype=np.int8)
        c = np.array([counts[k] for k in keys], dtype=np.float64)
        return Distribution(
            self.qubo.n,
            c / c.sum(),
            self.qubo.energies(states),
            exact=False,
            states=states,
            shots=int(c.sum()),
        )


# --------------------------------------------------------------------------- factory


def make_executor(
    kind: BackendKind,
    *,
    qubo: Qubo,
    energies: FloatArray | None,
    scale: float,
    p: int,
    thetas: Angles | None,
    noise: NoiseConfig,
    fake_name: str,
    ibm_backend: str | None,
    optimization_level: int,
    seed_simulator: int,
    seed_transpiler: int,
    service: Any = None,
) -> tuple[Executor, dict[str, Any] | None]:
    """Build an executor; returns it plus target-circuit metrics (``None`` if not compiled)."""
    if kind == "statevector":
        if energies is None:
            raise ValueError("statevector backend needs the full energy vector")
        return StatevectorExecutor(energies, scale, thetas), None

    from qiskit_aer.primitives import SamplerV2 as AerSampler  # noqa: PLC0415

    logical = circuits.build_qaoa_circuit(qubo.to_ising(), p, scale=scale, warm_thetas=thetas)

    if kind in ("aer", "aer_noisy"):
        isa = circuits.transpile_logical(
            logical, optimization_level=optimization_level, seed=seed_transpiler
        )
        backend_options: dict[str, Any] = {}
        info: dict[str, Any] = {"simulator": "aer"}
        if kind == "aer_noisy":
            backend_options["noise_model"] = build_noise_model(noise)
            info["noise"] = noise.model_dump()
        sampler = AerSampler(
            seed=seed_simulator,
            options={"backend_options": backend_options} if backend_options else None,
        )
        return SamplerExecutor(kind, qubo, isa, sampler, info), circuits.circuit_metrics(isa)

    if kind == "fake_backend":
        device = fake_backend(fake_name)
        isa = circuits.transpile_for_backend(
            logical, device, optimization_level=optimization_level, seed=seed_transpiler
        )
        nm = build_noise_model(NoiseConfig(kind="backend", backend=fake_name))
        sampler = AerSampler(seed=seed_simulator, options={"backend_options": {"noise_model": nm}})
        info = {"simulator": "aer", "device": device.name, "device_qubits": device.num_qubits}
        return SamplerExecutor(kind, qubo, isa, sampler, info), circuits.circuit_metrics(isa)

    if kind == "ibm_runtime":
        sampler_cls = _runtime_sampler_class()

        name = ibm_backend or "least_busy"
        if name.lower().startswith("fake"):
            device, mode = fake_backend(name), "local (dry run)"
        else:
            device, mode = _ibm_device(name, qubo.n, service), "hardware"
        isa = circuits.transpile_for_backend(
            logical, device, optimization_level=optimization_level, seed=seed_transpiler
        )
        sampler = sampler_cls(mode=device)
        if mode != "hardware":
            sampler.options.simulator.seed_simulator = seed_simulator
        info = {"device": device.name, "device_qubits": device.num_qubits, "mode": mode}
        return SamplerExecutor(kind, qubo, isa, sampler, info), circuits.circuit_metrics(isa)

    raise ValueError(f"unknown backend {kind!r}")


def _runtime_sampler_class() -> Any:
    """IBM Runtime sampler: the client-side ``executor_sampler.Sampler`` (qiskit-ibm-runtime
    >= 0.50, where ``SamplerV2`` is deprecated), falling back to ``SamplerV2``."""
    try:
        from qiskit_ibm_runtime.executor_sampler import Sampler  # noqa: PLC0415
    except ImportError:  # pragma: no cover - older qiskit-ibm-runtime
        from qiskit_ibm_runtime import SamplerV2 as Sampler  # noqa: PLC0415
    return Sampler


def _ibm_device(name: str, n_qubits: int, service: Any) -> Any:
    """Resolve a real IBM backend. Credentials come from ``service`` or the saved account."""
    from qiskit_ibm_runtime import QiskitRuntimeService  # noqa: PLC0415

    svc = service or QiskitRuntimeService()
    if name == "least_busy":
        return svc.least_busy(min_num_qubits=n_qubits, operational=True, simulator=False)
    return svc.backend(name)


def runtime_service(
    token: str | None, channel: str = "ibm_quantum_platform", instance: str | None = None
) -> Any:
    """Explicit service from a token (the app passes ``IBM_QUANTUM_TOKEN`` here)."""
    from qiskit_ibm_runtime import QiskitRuntimeService  # noqa: PLC0415

    if not token:
        return QiskitRuntimeService(channel=channel, instance=instance)
    return QiskitRuntimeService(channel=channel, token=token, instance=instance)
