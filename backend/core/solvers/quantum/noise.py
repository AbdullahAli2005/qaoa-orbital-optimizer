"""Noise models for simulated hardware (Q-09).

- ``depolarizing``: a transparent, tunable model for the noise study (E6) — depolarizing
  error ``p1`` on physical single-qubit gates (``sx``, ``x``; ``rz`` is virtual/noiseless
  on IBM hardware), ``p2`` on ``cx``, and symmetric readout error ``readout``.
- ``backend``: the calibrated model of an IBM device snapshot from
  ``qiskit_ibm_runtime.fake_provider`` (gate errors, T1/T2, readout), used with that
  device's coupling map so routing overhead is included too.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class NoiseConfig(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    kind: Literal["depolarizing", "backend"] = "depolarizing"
    p1: float = Field(default=1e-3, ge=0, le=0.75, description="1-qubit depolarizing prob.")
    p2: float = Field(default=1e-2, ge=0, le=0.9375, description="2-qubit depolarizing prob.")
    readout: float = Field(default=2e-2, ge=0, le=0.5, description="symmetric readout flip prob.")
    backend: str = Field(default="FakeBrisbane", description="fake device for kind='backend'")


def fake_backend(name: str) -> Any:
    """Instantiate an IBM fake device by class name (``FakeBrisbane``) or backend name
    (``fake_brisbane``)."""
    from qiskit_ibm_runtime import fake_provider  # noqa: PLC0415 - heavy import

    candidates = {
        name,
        "Fake" + "".join(part.capitalize() for part in name.removeprefix("fake_").split("_")),
    }
    for cls_name in candidates:
        cls = getattr(fake_provider, cls_name, None)
        if cls is not None:
            return cls()
    known = sorted(n for n in dir(fake_provider) if n.startswith("Fake") and not n.endswith("V2"))
    raise ValueError(f"unknown fake backend {name!r}; e.g. {known[:8]}")


def build_noise_model(config: NoiseConfig) -> Any:
    from qiskit_aer.noise import NoiseModel, ReadoutError, depolarizing_error  # noqa: PLC0415

    if config.kind == "backend":
        return NoiseModel.from_backend(fake_backend(config.backend))
    model = NoiseModel(basis_gates=["rz", "sx", "x", "cx"])
    if config.p1 > 0:
        model.add_all_qubit_quantum_error(depolarizing_error(config.p1, 1), ["sx", "x"])
    if config.p2 > 0:
        model.add_all_qubit_quantum_error(depolarizing_error(config.p2, 2), ["cx"])
    if config.readout > 0:
        r = config.readout
        model.add_all_qubit_readout_error(ReadoutError([[1 - r, r], [r, 1 - r]]))
    return model
