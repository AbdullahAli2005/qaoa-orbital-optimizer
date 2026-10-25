"""Epoch arrays and regular time grids.

Times are carried as two-part UTC Julian dates ``(jd, fr)`` — the same split ``sgp4`` uses —
so propagation keeps sub-millisecond precision over long spans.
"""

from __future__ import annotations

import math
import warnings
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import cached_property

import erfa
import numpy as np
from numpy.typing import NDArray
from sgp4.api import jday

FloatArray = NDArray[np.float64]

JD_UNIX_EPOCH = 2440587.5
SECONDS_PER_DAY = 86400.0
_UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _require_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetimes must be timezone-aware (UTC)")
    return dt.astimezone(UTC)


def datetime_to_jd(dt: datetime) -> tuple[float, float]:
    """UTC datetime → ``(jd, fr)`` with ``jd`` ending in .5 (as ``sgp4.api.jday``)."""
    dt = _require_utc(dt)
    jd, fr = jday(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second + dt.microsecond / 1e6)
    return float(jd), float(fr)


def jd_to_datetime(jd: float, fr: float = 0.0) -> datetime:
    seconds = (jd - JD_UNIX_EPOCH) * SECONDS_PER_DAY + fr * SECONDS_PER_DAY
    return _UNIX_EPOCH + timedelta(seconds=round(seconds, 6))


@dataclass(frozen=True)
class Epochs:
    """A vector of UTC epochs as two-part Julian dates."""

    jd: FloatArray
    fr: FloatArray

    def __post_init__(self) -> None:
        if self.jd.shape != self.fr.shape or self.jd.ndim != 1:
            raise ValueError("jd and fr must be 1-D arrays of equal length")

    def __len__(self) -> int:
        return int(self.jd.shape[0])

    @classmethod
    def from_datetimes(cls, times: Sequence[datetime]) -> Epochs:
        parts = [datetime_to_jd(t) for t in times]
        return cls(np.array([p[0] for p in parts]), np.array([p[1] for p in parts]))

    @classmethod
    def single(cls, t: datetime) -> Epochs:
        return cls.from_datetimes([t])

    def datetimes(self) -> list[datetime]:
        return [jd_to_datetime(j, f) for j, f in zip(self.jd, self.fr, strict=True)]

    def seconds_since(self, ref: datetime) -> FloatArray:
        ref_jd, ref_fr = datetime_to_jd(ref)
        return ((self.jd - ref_jd) + (self.fr - ref_fr)) * SECONDS_PER_DAY

    def tt(self) -> tuple[FloatArray, FloatArray]:
        """Terrestrial Time two-part JD (UTC → TAI via leap seconds → TT)."""
        with warnings.catch_warnings():
            # ERFA flags dates past its leap-second table as "dubious"; no leap second has
            # been announced since 2017, so the table is still correct.
            warnings.simplefilter("ignore", erfa.ErfaWarning)
            tai1, tai2 = erfa.utctai(self.jd, self.fr)
            tt1, tt2 = erfa.taitt(tai1, tai2)
        return np.asarray(tt1), np.asarray(tt2)

    def ut1(self, dut1_s: float = 0.0) -> tuple[FloatArray, FloatArray]:
        """UT1 two-part JD. ``dut1_s`` = UT1 − UTC (|dut1| < 0.9 s; 0 if unknown)."""
        return self.jd, self.fr + dut1_s / SECONDS_PER_DAY


@dataclass(frozen=True)
class TimeGrid:
    """``n`` epochs starting at ``start`` spaced ``step_s`` seconds apart."""

    start: datetime
    step_s: float
    n: int

    def __post_init__(self) -> None:
        object.__setattr__(self, "start", _require_utc(self.start))
        if self.step_s <= 0 or self.n < 1:
            raise ValueError("step_s must be positive and n >= 1")

    @classmethod
    def span(cls, start: datetime, stop: datetime, step_s: float) -> TimeGrid:
        """Grid covering ``[start, stop]`` (the last point is ≤ ``stop``)."""
        duration = (_require_utc(stop) - _require_utc(start)).total_seconds()
        if duration <= 0:
            raise ValueError("stop must be after start")
        return cls(start, step_s, math.floor(duration / step_s + 1e-9) + 1)

    @property
    def stop(self) -> datetime:
        return self.start + timedelta(seconds=self.step_s * (self.n - 1))

    @property
    def duration_s(self) -> float:
        return self.step_s * (self.n - 1)

    @cached_property
    def offsets_s(self) -> FloatArray:
        return np.arange(self.n, dtype=np.float64) * self.step_s

    @cached_property
    def epochs(self) -> Epochs:
        jd0, fr0 = datetime_to_jd(self.start)
        return Epochs(np.full(self.n, jd0), fr0 + self.offsets_s / SECONDS_PER_DAY)

    def at(self, offset_s: float) -> datetime:
        return self.start + timedelta(seconds=float(offset_s))

    def epochs_at(self, offsets_s: FloatArray | Sequence[float]) -> Epochs:
        """Epochs at arbitrary offsets (seconds) from ``start``."""
        offsets = np.asarray(offsets_s, dtype=np.float64)
        jd0, fr0 = datetime_to_jd(self.start)
        return Epochs(np.full(offsets.shape, jd0), fr0 + offsets / SECONDS_PER_DAY)
