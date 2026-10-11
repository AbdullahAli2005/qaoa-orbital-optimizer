"""Stable hashing for configs, snapshots and result provenance."""

from __future__ import annotations

import hashlib
import json
import platform
from collections.abc import Iterable, Mapping
from importlib import metadata
from pathlib import Path
from typing import Any

# Libraries whose versions are stored alongside every result (ARCHITECTURE §8.3).
TRACKED_PACKAGES: tuple[str, ...] = (
    "qiskit",
    "qiskit-algorithms",
    "qiskit-optimization",
    "qiskit-aer",
    "qiskit-ibm-runtime",
    "ortools",
    "pulp",
    "networkx",
    "numpy",
    "scipy",
    "sgp4",
    "skyfield",
)


def _default(obj: Any) -> Any:
    if isinstance(obj, set | frozenset):
        return sorted(obj)
    if isinstance(obj, Path):
        return obj.as_posix()
    if hasattr(obj, "model_dump"):  # pydantic v2 models
        return obj.model_dump(mode="json")
    if hasattr(obj, "tolist"):  # numpy arrays / scalars
        return obj.tolist()
    raise TypeError(f"Object of type {type(obj).__name__} is not hashable as config")


def canonical_json(obj: Any) -> str:
    """Serialize ``obj`` deterministically (sorted keys, no whitespace)."""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), default=_default)


def config_hash(obj: Any, length: int = 16) -> str:
    """Short SHA-256 hex digest of the canonical JSON form of ``obj``.

    Key order does not matter: ``config_hash({"a": 1, "b": 2}) == config_hash({"b": 2, "a": 1})``.
    """
    digest = hashlib.sha256(canonical_json(obj).encode()).hexdigest()
    return digest[:length]


def file_sha256(path: str | Path, chunk_size: int = 1 << 20) -> str:
    """Full SHA-256 hex digest of a file, read in chunks."""
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def library_versions(packages: Iterable[str] = TRACKED_PACKAGES) -> Mapping[str, str | None]:
    """Installed versions of ``packages`` (``None`` if missing) plus the Python version."""
    versions: dict[str, str | None] = {"python": platform.python_version()}
    for name in packages:
        try:
            versions[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            versions[name] = None
    return versions
