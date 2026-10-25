"""SGP4 vs reference-ephemeris validation (O-03).

Propagates a TLE to the epochs of a reference trajectory (e.g. JPL Horizons ISS vectors,
geocentric ICRF), converts SGP4's TEME output to GCRS, and reports position/velocity
differences in the reference's radial / in-track / cross-track (RIC) frame.

Caveat for the ISS: Horizons' ISS trajectory is itself fitted to TLEs, so agreement mostly
measures implementation + frame consistency and differences between element sets, not the
true accuracy of SGP4 against GPS-grade orbits.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime

import numpy as np
from pydantic import BaseModel, ConfigDict

from core.ingestion.horizons import StateVector
from core.ingestion.tle import TLE
from core.orbital import frames
from core.orbital.propagate import propagate
from core.orbital.time import Epochs


class ValidationSample(BaseModel):
    model_config = ConfigDict(frozen=True)

    epoch: datetime
    hours_from_tle_epoch: float
    position_error_km: float
    radial_km: float
    in_track_km: float
    cross_track_km: float
    velocity_error_m_s: float


class ErrorStats(BaseModel):
    rms: float
    max_abs: float
    mean: float


class ValidationReport(BaseModel):
    norad_id: int
    name: str
    tle_epoch: datetime
    reference: str
    n_samples: int
    span_hours: tuple[float, float]
    position_km: ErrorStats
    radial_km: ErrorStats
    in_track_km: ErrorStats
    cross_track_km: ErrorStats
    velocity_m_s: ErrorStats
    samples: list[ValidationSample]

    def markdown(self) -> str:
        rows = [
            ("total position (km)", self.position_km),
            ("radial (km)", self.radial_km),
            ("in-track (km)", self.in_track_km),
            ("cross-track (km)", self.cross_track_km),
            ("velocity (m/s)", self.velocity_m_s),
        ]
        lines = ["| component | RMS | max abs | mean |", "|---|---|---|---|"]
        lines += [f"| {n} | {s.rms:.3f} | {s.max_abs:.3f} | {s.mean:+.3f} |" for n, s in rows]
        return "\n".join(lines)


def _stats(x: np.ndarray) -> ErrorStats:
    return ErrorStats(
        rms=float(np.sqrt(np.mean(x**2))), max_abs=float(np.max(np.abs(x))), mean=float(np.mean(x))
    )


def compare_to_reference(
    tle: TLE, reference: Sequence[StateVector], reference_name: str = "reference"
) -> ValidationReport:
    """SGP4 (TEME → GCRS) minus reference (geocentric ICRF), per epoch."""
    if not reference:
        raise ValueError("reference trajectory is empty")
    epochs = Epochs.from_datetimes([s.epoch for s in reference])
    eph = propagate([tle], epochs)
    if not eph.valid.all():
        raise ValueError(f"SGP4 failed for {tle.norad_id}: {eph.errors_summary()}")
    r_sgp4, v_sgp4 = frames.teme_to_gcrs(eph.r[0], eph.v[0], epochs)
    assert v_sgp4 is not None
    r_ref = np.array([[s.x_km, s.y_km, s.z_km] for s in reference])
    v_ref = np.array([[s.vx_km_s, s.vy_km_s, s.vz_km_s] for s in reference])

    dr = r_sgp4 - r_ref
    ric = np.einsum("nij,nj->ni", frames.ric_basis(r_ref, v_ref), dr)
    dv = np.linalg.norm(v_sgp4 - v_ref, axis=1) * 1000.0
    pos = np.linalg.norm(dr, axis=1)
    hours = epochs.seconds_since(tle.epoch) / 3600.0

    samples = [
        ValidationSample(
            epoch=s.epoch,
            hours_from_tle_epoch=float(h),
            position_error_km=float(p),
            radial_km=float(c[0]),
            in_track_km=float(c[1]),
            cross_track_km=float(c[2]),
            velocity_error_m_s=float(v),
        )
        for s, h, p, c, v in zip(reference, hours, pos, ric, dv, strict=True)
    ]
    return ValidationReport(
        norad_id=tle.norad_id,
        name=tle.name,
        tle_epoch=tle.epoch,
        reference=reference_name,
        n_samples=len(samples),
        span_hours=(float(np.min(hours)), float(np.max(hours))),
        position_km=_stats(pos),
        radial_km=_stats(ric[:, 0]),
        in_track_km=_stats(ric[:, 1]),
        cross_track_km=_stats(ric[:, 2]),
        velocity_m_s=_stats(dv),
        samples=samples,
    )
