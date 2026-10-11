"""Global seeding for reproducible runs.

Every run is deterministic given (instance, solver config, seed). A single base seed is
fanned out into independent, stable sub-seeds for each RNG consumer (simulator, transpiler,
optimizer, ...) so that changing one consumer never shifts the random stream of another.
"""

from __future__ import annotations

import hashlib
import random
from dataclasses import dataclass

import numpy as np

_MAX_SEED = 2**32 - 1


def derive_seed(base: int, *labels: str | int) -> int:
    """Derive a stable 32-bit sub-seed from a base seed and a label path.

    >>> derive_seed(42, "qaoa", "restart", 0) == derive_seed(42, "qaoa", "restart", 0)
    True
    """
    key = ":".join([str(base), *map(str, labels)]).encode()
    return int.from_bytes(hashlib.sha256(key).digest()[:4], "big") & _MAX_SEED


@dataclass(frozen=True)
class SeedBundle:
    """Sub-seeds for every RNG source touched by a single run."""

    base: int
    numpy: int
    python: int
    simulator: int
    transpiler: int
    optimizer: int
    sampler: int

    @classmethod
    def from_base(cls, base: int) -> SeedBundle:
        return cls(
            base=base,
            numpy=derive_seed(base, "numpy"),
            python=derive_seed(base, "python"),
            simulator=derive_seed(base, "simulator"),
            transpiler=derive_seed(base, "transpiler"),
            optimizer=derive_seed(base, "optimizer"),
            sampler=derive_seed(base, "sampler"),
        )

    def rng(self) -> np.random.Generator:
        """A fresh NumPy generator seeded from this bundle (prefer this over global state)."""
        return np.random.default_rng(self.numpy)


def seed_everything(seed: int) -> SeedBundle:
    """Seed Python ``random``, NumPy's legacy global RNG and Qiskit's algorithm globals.

    Returns the :class:`SeedBundle` so callers can pass explicit seeds to the simulator,
    transpiler and optimizer, which do not read global state.
    """
    if not 0 <= seed <= _MAX_SEED:
        raise ValueError(f"seed must be in [0, {_MAX_SEED}], got {seed}")
    bundle = SeedBundle.from_base(seed)
    random.seed(bundle.python)
    np.random.seed(bundle.numpy)  # some third-party code still uses the global RNG
    # Imported lazily: qiskit-algorithms takes seconds to import and most callers of
    # core.utils (API startup, hashing, logging) never need it.
    from qiskit_algorithms.utils import algorithm_globals  # noqa: PLC0415

    algorithm_globals.random_seed = bundle.optimizer
    return bundle
