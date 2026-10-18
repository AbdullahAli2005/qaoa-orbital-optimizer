"""NAIF SPICE kernel management and a thin ``spiceypy`` wrapper (D-06).

Kernels are downloaded on demand into ``data/kernels/`` (gitignored) and recorded in
``kernels.json`` with their SHA-256, so a run can state exactly which kernels it used.

SPICE keeps a process-global kernel pool, so :class:`SpiceSession` serializes access with
a lock and unloads its kernels on exit.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from types import TracebackType
from typing import Any, Literal

import httpx
import numpy as np
import spiceypy as spice
from numpy.typing import NDArray

from core.ingestion.errors import FetchError, IngestionError
from core.ingestion.http import RetryPolicy, build_client, raise_for_status, request_with_retry
from core.utils.hashing import file_sha256

NAIF_BASE = "https://naif.jpl.nasa.gov/pub/naif/generic_kernels"
KERNEL_INDEX = "kernels.json"
# High-precision Earth-fixed frame (from earth_latest_high_prec.bpc). Use this name rather
# than EARTH_FIXED, which would need an extra frame kernel.
EARTH_FIXED_FRAME = "ITRF93"


@dataclass(frozen=True)
class KernelSpec:
    name: str
    url: str
    kind: Literal["lsk", "pck", "fk", "spk"]
    description: str
    approx_size: str


KERNELS: dict[str, KernelSpec] = {
    spec.name: spec
    for spec in (
        KernelSpec(
            "naif0012.tls",
            f"{NAIF_BASE}/lsk/naif0012.tls",
            "lsk",
            "Leap seconds (UTC <-> TDB)",
            "5 KB",
        ),
        KernelSpec(
            "pck00011.tpc",
            f"{NAIF_BASE}/pck/pck00011.tpc",
            "pck",
            "Planetary constants, body shapes/orientation",
            "130 KB",
        ),
        KernelSpec(
            "earth_latest_high_prec.bpc",
            f"{NAIF_BASE}/pck/earth_latest_high_prec.bpc",
            "pck",
            "High-precision Earth orientation (ITRF93)",
            "5 MB",
        ),
        KernelSpec(
            "earth_assoc_itrf93.tf",
            f"{NAIF_BASE}/fk/planets/earth_assoc_itrf93.tf",
            "fk",
            "Makes ITRF93 the Earth body-fixed frame for SPICE lookups",
            "2 KB",
        ),
        KernelSpec(
            "de440s.bsp",
            f"{NAIF_BASE}/spk/planets/de440s.bsp",
            "spk",
            "Planetary ephemeris 1849-2150 (Sun/Moon positions)",
            "32 MB",
        ),
    )
}

# Named bundles: what each kind of computation needs loaded.
KERNEL_SETS: dict[str, tuple[str, ...]] = {
    "time": ("naif0012.tls",),
    "earth": (
        "naif0012.tls",
        "pck00011.tpc",
        "earth_latest_high_prec.bpc",
        "earth_assoc_itrf93.tf",
    ),
    "ephemeris": (
        "naif0012.tls",
        "pck00011.tpc",
        "earth_latest_high_prec.bpc",
        "earth_assoc_itrf93.tf",
        "de440s.bsp",
    ),
}


class KernelManager:
    """Downloads and tracks kernels in ``kernels_dir``."""

    def __init__(
        self,
        kernels_dir: str | Path,
        client: httpx.Client | None = None,
        *,
        retry: RetryPolicy | None = None,
    ):
        self.kernels_dir = Path(kernels_dir)
        self._client = client
        self.retry = retry or RetryPolicy()

    # ------------------------------------------------------------ index

    def _index_path(self) -> Path:
        return self.kernels_dir / KERNEL_INDEX

    def index(self) -> dict[str, dict[str, Any]]:
        try:
            data: dict[str, dict[str, Any]] = json.loads(
                self._index_path().read_text(encoding="utf-8")
            )
        except FileNotFoundError:
            return {}
        return data

    def _write_index(self, index: dict[str, dict[str, Any]]) -> None:
        self._index_path().write_text(
            json.dumps(index, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )

    # ------------------------------------------------------------ download

    def path(self, name: str) -> Path:
        return self.kernels_dir / name

    def is_available(self, name: str) -> bool:
        return self.path(name).is_file()

    def download(self, name: str, *, force: bool = False) -> Path:
        """Fetch one registered kernel (atomic write) and record it in the index."""
        spec = KERNELS.get(name)
        if spec is None:
            raise IngestionError(f"unknown kernel {name!r}; known: {sorted(KERNELS)}")
        target = self.path(name)
        if target.is_file() and not force:
            return target

        self.kernels_dir.mkdir(parents=True, exist_ok=True)
        client = self._client or build_client(120.0)
        try:
            response = request_with_retry(client, "GET", spec.url, policy=self.retry)
            raise_for_status(response, "NAIF")
        finally:
            if self._client is None:
                client.close()
        if not response.content:
            raise FetchError(f"NAIF returned an empty file for {name}", url=spec.url)

        tmp = target.with_name(target.name + ".part")
        tmp.write_bytes(response.content)
        tmp.replace(target)

        index = self.index()
        index[name] = {
            "url": spec.url,
            "sha256": file_sha256(target),
            "bytes": target.stat().st_size,
            "fetched_at": datetime.now(UTC).isoformat(),
        }
        self._write_index(index)
        return target

    def ensure(self, names: Iterable[str], *, download: bool = True) -> list[Path]:
        """Paths for ``names``, downloading missing ones (or raising if ``download=False``)."""
        paths = []
        for name in names:
            if not self.is_available(name):
                if not download:
                    raise IngestionError(
                        f"kernel {name} is missing from {self.kernels_dir}; "
                        "run `python -m cli data kernels --download`"
                    )
                self.download(name)
            paths.append(self.path(name))
        return paths

    def ensure_set(self, set_name: str, *, download: bool = True) -> list[Path]:
        if set_name not in KERNEL_SETS:
            raise IngestionError(f"unknown kernel set {set_name!r}; known: {sorted(KERNEL_SETS)}")
        return self.ensure(KERNEL_SETS[set_name], download=download)

    def session(self, set_name: str = "time", *, download: bool = True) -> SpiceSession:
        return SpiceSession(self.ensure_set(set_name, download=download))

    def write_metakernel(self, set_name: str, out: Path | None = None) -> Path:
        """A SPICE ``.tm`` file listing a kernel set (handy for notebooks and other tools)."""
        paths = self.ensure_set(set_name, download=False)
        out = out or self.kernels_dir / f"{set_name}.tm"
        files = ",\n".join(f"    '{p.resolve().as_posix()}'" for p in paths)
        out.write_text(
            f"KPL/MK\n\n\\begindata\nKERNELS_TO_LOAD = (\n{files}\n)\n\\begintext\n",
            encoding="utf-8",
        )
        return out


_POOL_LOCK = threading.RLock()


class SpiceSession:
    """Context manager that loads kernels into the global SPICE pool for its duration."""

    def __init__(self, kernel_paths: Sequence[Path]):
        self.kernel_paths = [Path(p) for p in kernel_paths]

    def __enter__(self) -> SpiceSession:
        _POOL_LOCK.acquire()
        loaded: list[Path] = []
        try:
            for p in self.kernel_paths:
                spice.furnsh(str(p))
                loaded.append(p)
        except Exception:
            for p in reversed(loaded):
                spice.unload(str(p))
            _POOL_LOCK.release()
            raise
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            for p in reversed(self.kernel_paths):
                spice.unload(str(p))
        finally:
            _POOL_LOCK.release()

    # ------------------------------------------------------------ time

    @staticmethod
    def utc_to_et(dt: datetime) -> float:
        """UTC datetime → ephemeris time (TDB seconds past J2000). Needs an LSK."""
        if dt.tzinfo is None:
            raise ValueError("datetime must be timezone-aware (UTC)")
        return float(spice.str2et(dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%S.%f")))

    @staticmethod
    def et_to_utc(et: float) -> datetime:
        iso = spice.et2utc(et, "ISOC", 6)
        return datetime.fromisoformat(iso).replace(tzinfo=UTC)

    # ------------------------------------------------------------ geometry

    def positions_km(
        self,
        target: str,
        epochs: Sequence[datetime],
        *,
        observer: str = "EARTH",
        frame: str = "J2000",
        abcorr: str = "NONE",
    ) -> NDArray[np.float64]:
        """``(N, 3)`` positions of ``target`` relative to ``observer``. Needs an SPK."""
        ets = [self.utc_to_et(e) for e in epochs]
        positions, _ = spice.spkpos(target, ets, frame, abcorr, observer)
        return np.asarray(positions, dtype=np.float64).reshape(len(ets), 3)

    def sun_positions_km(
        self, epochs: Sequence[datetime], frame: str = "J2000"
    ) -> NDArray[np.float64]:
        """Geocentric Sun positions (light-time + aberration corrected, as seen from Earth)."""
        return self.positions_km("SUN", epochs, frame=frame, abcorr="LT+S")

    def rotation(self, from_frame: str, to_frame: str, epoch: datetime) -> NDArray[np.float64]:
        """3x3 rotation matrix from ``from_frame`` to ``to_frame`` (e.g. J2000 → ITRF93).

        Earth-fixed frames need the ``earth`` kernel set.
        """
        return np.asarray(
            spice.pxform(from_frame, to_frame, self.utc_to_et(epoch)), dtype=np.float64
        )
