"""Vectorized SGP4 propagation (O-01).

Wraps ``sgp4.api.SatrecArray`` (C implementation, all objects × all epochs in one call).
Output is in the TEME frame; see :mod:`core.orbital.frames` for conversions.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Literal

import numpy as np
from numpy.typing import NDArray
from sgp4.api import SGP4_ERRORS, Satrec, SatrecArray

from core.ingestion.catalog import Catalog
from core.ingestion.tle import TLE
from core.orbital import frames
from core.orbital.time import SECONDS_PER_DAY, Epochs, FloatArray, TimeGrid

Frame = Literal["teme", "gcrs", "itrs"]


def _tles(objects: Catalog | Iterable[TLE]) -> list[TLE]:
    return objects.tles() if isinstance(objects, Catalog) else list(objects)


@dataclass(frozen=True)
class Ephemeris:
    """States of ``n_obj`` objects at ``n_t`` epochs.

    ``r``/``v`` have shape ``(n_obj, n_t, 3)`` (km, km/s, TEME). Entries where SGP4
    reported an error (e.g. decayed orbit) are NaN; ``error`` holds the SGP4 codes.
    """

    norad_ids: NDArray[np.int64]
    names: list[str]
    epochs: Epochs
    r: NDArray[np.float64]
    v: NDArray[np.float64]
    error: NDArray[np.uint8]
    grid: TimeGrid | None = None

    @property
    def n_objects(self) -> int:
        return int(self.r.shape[0])

    @property
    def n_times(self) -> int:
        return int(self.r.shape[1])

    @property
    def valid(self) -> NDArray[np.bool_]:
        return np.asarray(self.error == 0, dtype=np.bool_)

    def index_of(self, norad_id: int) -> int:
        hits = np.flatnonzero(self.norad_ids == norad_id)
        if hits.size == 0:
            raise KeyError(f"NORAD {norad_id} not in ephemeris")
        return int(hits[0])

    def errors_summary(self) -> dict[int, str]:
        """First SGP4 error per failing object: ``{norad_id: message}``."""
        out: dict[int, str] = {}
        for i in np.flatnonzero((self.error != 0).any(axis=1)):
            code = int(self.error[i][self.error[i] != 0][0])
            out[int(self.norad_ids[i])] = SGP4_ERRORS.get(code, f"error {code}")
        return out

    def states(
        self, index: int, frame: Frame = "teme", *, dut1_s: float = 0.0
    ) -> tuple[FloatArray, FloatArray]:
        """``(n_t, 3)`` position and velocity of one object in the requested frame."""
        r, v = self.r[index], self.v[index]
        if frame == "teme":
            return r, v
        if frame == "gcrs":
            rg, vg = frames.teme_to_gcrs(r, v, self.epochs)
        else:
            rg, vg = frames.teme_to_itrs(r, v, self.epochs, dut1_s=dut1_s)
        assert vg is not None
        return rg, vg


def propagate(objects: Catalog | Iterable[TLE], epochs: Epochs | TimeGrid) -> Ephemeris:
    """Propagate every object to every epoch."""
    tles = _tles(objects)
    if not tles:
        raise ValueError("nothing to propagate")
    grid = epochs if isinstance(epochs, TimeGrid) else None
    ep = epochs.epochs if isinstance(epochs, TimeGrid) else epochs
    sats = SatrecArray([t.to_satrec() for t in tles])
    error, r, v = sats.sgp4(ep.jd, ep.fr)
    bad = error != 0
    r[bad] = np.nan
    v[bad] = np.nan
    return Ephemeris(
        norad_ids=np.array([t.norad_id for t in tles], dtype=np.int64),
        names=[t.name for t in tles],
        epochs=ep,
        r=r,
        v=v,
        error=error.astype(np.uint8),
        grid=grid,
    )


class PointPropagator:
    """Fast scalar SGP4 evaluation of one object at offsets from a reference grid start.

    Used by root finders (TCA, window boundaries) that need states at arbitrary times.
    """

    def __init__(self, tle: TLE, grid: TimeGrid):
        self.tle = tle
        self.sat: Satrec = tle.to_satrec()
        jd0, fr0 = grid.epochs.jd[0], grid.epochs.fr[0]
        self._jd0, self._fr0 = float(jd0), float(fr0)

    def state(self, offset_s: float) -> tuple[FloatArray, FloatArray]:
        err, r, v = self.sat.sgp4(self._jd0, self._fr0 + offset_s / SECONDS_PER_DAY)
        if err != 0:
            raise ValueError(f"SGP4 error for {self.tle.norad_id}: {SGP4_ERRORS[err]}")
        return np.asarray(r), np.asarray(v)

    def epochs(self, offsets_s: Sequence[float] | FloatArray) -> Epochs:
        offsets = np.atleast_1d(np.asarray(offsets_s, dtype=np.float64))
        return Epochs(np.full(offsets.shape, self._jd0), self._fr0 + offsets / SECONDS_PER_DAY)
