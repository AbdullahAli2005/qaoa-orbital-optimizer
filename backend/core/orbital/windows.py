"""Sunlight/eclipse and ground-station visibility windows (O-06).

Both are found the same way: sample a smooth scalar function of time on a grid, locate
sign changes, and refine each boundary with Brent's method on exact SGP4 states. Events
shorter than ``step_s`` can fall between samples, so pick ``step_s`` below the shortest
window of interest (defaults: 30 s for eclipses, 20 s for passes).

Eclipse model: conical shadow of a spherical Earth (R = 6378.137 km) lit by a spherical
Sun (R = 695 700 km); atmospheric refraction and Earth oblateness are ignored (seconds of
timing error). Sun position from ERFA's EPV00 (:func:`core.orbital.frames.sun_position_gcrs`).
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from itertools import pairwise
from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import brentq, minimize_scalar

from core.ingestion.tle import TLE
from core.orbital import frames
from core.orbital.propagate import PointPropagator, propagate
from core.orbital.time import Epochs, FloatArray, TimeGrid

R_EARTH_KM = 6378.137
R_SUN_KM = 695_700.0

LightingKind = Literal["sunlit", "penumbra", "umbra"]


class Window(BaseModel):
    model_config = ConfigDict(frozen=True)

    kind: str
    start: datetime
    end: datetime
    starts_before_range: bool = False  # window was already open at the range start
    ends_after_range: bool = False  # window was still open at the range end

    @property
    def duration_s(self) -> float:
        return (self.end - self.start).total_seconds()


class GroundStation(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    latitude_deg: float = Field(ge=-90, le=90)
    longitude_deg: float = Field(ge=-180, le=360)
    altitude_km: float = 0.0
    min_elevation_deg: float = Field(default=10.0, ge=-5, le=90)

    @property
    def ecef_km(self) -> FloatArray:
        return frames.geodetic_to_ecef(self.latitude_deg, self.longitude_deg, self.altitude_km)


class Pass(Window):
    station: str
    max_elevation_deg: float
    max_elevation_time: datetime
    aos_azimuth_deg: float
    los_azimuth_deg: float


def load_ground_stations(path: str | Path) -> list[GroundStation]:
    data = yaml.safe_load(Path(path).read_text(encoding="utf-8"))
    return [GroundStation.model_validate(item) for item in data["stations"]]


# --------------------------------------------------------------------------- geometry


def shadow_functions(r_sat: FloatArray, r_sun: FloatArray) -> tuple[FloatArray, FloatArray]:
    """``(f_penumbra, f_umbra)`` in radians for ``(n, 3)`` geocentric positions.

    With θ the Sun–Earth-centre angular separation seen from the satellite and α_E, α_S the
    apparent radii: fully sunlit when ``f_penumbra = θ − (α_E + α_S) > 0``; in umbra when
    ``f_umbra = θ − (α_E − α_S) < 0``; penumbra in between.
    """
    to_sun = r_sun - r_sat
    to_earth = -r_sat
    d_sun = np.linalg.norm(to_sun, axis=-1)
    d_earth = np.linalg.norm(to_earth, axis=-1)
    cos_theta = np.einsum("...i,...i->...", to_sun, to_earth) / (d_sun * d_earth)
    theta = np.arccos(np.clip(cos_theta, -1.0, 1.0))
    alpha_e = np.arcsin(np.clip(R_EARTH_KM / d_earth, -1.0, 1.0))
    alpha_s = np.arcsin(np.clip(R_SUN_KM / d_sun, -1.0, 1.0))
    return theta - (alpha_e + alpha_s), theta - (alpha_e - alpha_s)


def lighting_state(f_penumbra: FloatArray, f_umbra: FloatArray) -> NDArray[np.str_]:
    return np.where(f_penumbra > 0, "sunlit", np.where(f_umbra < 0, "umbra", "penumbra"))


def look_angles(
    r_ecef_km: FloatArray, station: GroundStation
) -> tuple[FloatArray, FloatArray, FloatArray]:
    """Topocentric ``(azimuth deg, elevation deg, range km)`` of ECEF positions."""
    lat, lon = np.radians(station.latitude_deg), np.radians(station.longitude_deg)
    rho = np.atleast_2d(r_ecef_km) - station.ecef_km
    east = np.array([-np.sin(lon), np.cos(lon), 0.0])
    north = np.array([-np.sin(lat) * np.cos(lon), -np.sin(lat) * np.sin(lon), np.cos(lat)])
    up = np.array([np.cos(lat) * np.cos(lon), np.cos(lat) * np.sin(lon), np.sin(lat)])
    e, n, u = rho @ east, rho @ north, rho @ up
    rng = np.linalg.norm(rho, axis=-1)
    elevation = np.degrees(np.arcsin(np.clip(u / rng, -1.0, 1.0)))
    azimuth = np.degrees(np.arctan2(e, n)) % 360.0
    return azimuth, elevation, rng


# --------------------------------------------------------------------------- intervals


def _positive_intervals(
    values: FloatArray, offsets: FloatArray, f: Callable[[float], float]
) -> list[tuple[float, float, bool, bool]]:
    """Intervals where ``f > 0`` given samples ``values = f(offsets)``, with refined edges."""
    positive = values > 0
    if not positive.any():
        return []
    edges = np.flatnonzero(positive[1:] != positive[:-1])
    edge_list: list[int] = edges.tolist()
    crossings = [float(brentq(f, offsets[k], offsets[k + 1], xtol=1e-3)) for k in edge_list]
    out: list[tuple[float, float, bool, bool]] = []
    start = float(offsets[0]) if positive[0] else None
    opened_at_range_start = bool(positive[0])
    for k, t in zip(edge_list, crossings, strict=True):
        if positive[k + 1]:  # rising edge
            start, opened_at_range_start = t, False
        else:  # falling edge
            assert start is not None
            out.append((start, t, opened_at_range_start, False))
            start = None
    if start is not None:
        out.append((start, float(offsets[-1]), opened_at_range_start, True))
    return out


class _Evaluator:
    """Scalar geometry of one satellite at grid offsets (for boundary refinement)."""

    def __init__(self, tle: TLE, grid: TimeGrid, dut1_s: float = 0.0):
        self.prop = PointPropagator(tle, grid)
        self.dut1_s = dut1_s

    def gcrs(self, t: float) -> tuple[FloatArray, Epochs]:
        r, _ = self.prop.state(t)
        ep = self.prop.epochs([t])
        rg, _ = frames.teme_to_gcrs(r[None], None, ep)
        return rg, ep

    def shadow(self, t: float) -> tuple[float, float]:
        rg, ep = self.gcrs(t)
        f_pen, f_umb = shadow_functions(rg, frames.sun_position_gcrs(ep))
        return float(f_pen[0]), float(f_umb[0])

    def elevation(self, t: float, station: GroundStation) -> float:
        r, _ = self.prop.state(t)
        ep = self.prop.epochs([t])
        re, _ = frames.teme_to_itrs(r[None], None, ep, dut1_s=self.dut1_s)
        return float(look_angles(re, station)[1][0])

    def look(self, t: float, station: GroundStation) -> tuple[float, float]:
        r, _ = self.prop.state(t)
        ep = self.prop.epochs([t])
        re, _ = frames.teme_to_itrs(r[None], None, ep, dut1_s=self.dut1_s)
        az, el, _ = look_angles(re, station)
        return float(az[0]), float(el[0])


# --------------------------------------------------------------------------- public API


def lighting_windows(
    tle: TLE, start: datetime, stop: datetime, step_s: float = 30.0
) -> list[Window]:
    """Complete sunlit / penumbra / umbra timeline for ``[start, stop]``."""
    grid = TimeGrid.span(start, stop, step_s)
    eph = propagate([tle], grid)
    r_gcrs, _ = eph.states(0, "gcrs")
    f_pen, f_umb = shadow_functions(r_gcrs, frames.sun_position_gcrs(grid.epochs))
    ev = _Evaluator(tle, grid)
    offsets = grid.offsets_s

    shadow = _positive_intervals(-f_pen, offsets, lambda t: -ev.shadow(t)[0])
    umbra = _positive_intervals(-f_umb, offsets, lambda t: -ev.shadow(t)[1])

    # Build the timeline from all boundaries, then label each segment by its midpoint.
    cuts = sorted(
        {
            float(offsets[0]),
            float(offsets[-1]),
            *(t for a, b, _, _ in shadow + umbra for t in (a, b)),
        }
    )
    windows: list[Window] = []
    for a, b in pairwise(cuts):
        if b - a < 1e-6:
            continue
        f_p, f_u = ev.shadow((a + b) / 2)
        kind: LightingKind = "sunlit" if f_p > 0 else ("umbra" if f_u < 0 else "penumbra")
        if windows and windows[-1].kind == kind:
            windows[-1] = windows[-1].model_copy(update={"end": grid.at(b)})
            continue
        windows.append(Window(kind=kind, start=grid.at(a), end=grid.at(b)))
    if windows:
        windows[0] = windows[0].model_copy(update={"starts_before_range": True})
        windows[-1] = windows[-1].model_copy(update={"ends_after_range": True})
    return windows


def eclipse_windows(
    tle: TLE,
    start: datetime,
    stop: datetime,
    step_s: float = 30.0,
    *,
    include_penumbra: bool = True,
) -> list[Window]:
    """Contiguous shadow intervals (penumbra+umbra, or umbra only)."""
    grid = TimeGrid.span(start, stop, step_s)
    eph = propagate([tle], grid)
    r_gcrs, _ = eph.states(0, "gcrs")
    f_pen, f_umb = shadow_functions(r_gcrs, frames.sun_position_gcrs(grid.epochs))
    ev = _Evaluator(tle, grid)
    idx, values = (0, -f_pen) if include_penumbra else (1, -f_umb)
    kind = "eclipse" if include_penumbra else "umbra"
    return [
        Window(
            kind=kind, start=grid.at(a), end=grid.at(b), starts_before_range=s, ends_after_range=e
        )
        for a, b, s, e in _positive_intervals(values, grid.offsets_s, lambda t: -ev.shadow(t)[idx])
    ]


def ground_station_passes(
    tle: TLE,
    station: GroundStation,
    start: datetime,
    stop: datetime,
    step_s: float = 20.0,
    *,
    dut1_s: float = 0.0,
) -> list[Pass]:
    """Visibility passes above ``station.min_elevation_deg``."""
    grid = TimeGrid.span(start, stop, step_s)
    eph = propagate([tle], grid)
    r_ecef, _ = frames.teme_to_itrs(eph.r[0], None, grid.epochs, dut1_s=dut1_s)
    _, elevation, _ = look_angles(r_ecef, station)
    ev = _Evaluator(tle, grid, dut1_s)
    mask = station.min_elevation_deg

    passes: list[Pass] = []
    intervals = _positive_intervals(
        elevation - mask, grid.offsets_s, lambda t: ev.elevation(t, station) - mask
    )
    for a, b, s, e in intervals:
        best = minimize_scalar(
            lambda t: -ev.elevation(t, station),
            bounds=(a, b),
            method="bounded",
            options={"xatol": 0.1},
        )
        t_max = float(best.x)
        aos_az, _ = ev.look(a, station)
        los_az, _ = ev.look(b, station)
        passes.append(
            Pass(
                kind="pass",
                station=station.name,
                start=grid.at(a),
                end=grid.at(b),
                starts_before_range=s,
                ends_after_range=e,
                max_elevation_deg=ev.elevation(t_max, station),
                max_elevation_time=grid.at(t_max),
                aos_azimuth_deg=aos_az,
                los_azimuth_deg=los_az,
            )
        )
    return passes


def coverage_fraction(windows: Sequence[Window], start: datetime, end: datetime) -> float:
    """Fraction of ``[start, end]`` covered by the union of ``windows``."""
    total = (end - start).total_seconds()
    if total <= 0:
        raise ValueError("end must be after start")
    spans = sorted(
        (max(w.start, start), min(w.end, end)) for w in windows if w.end > start and w.start < end
    )
    covered, cursor = 0.0, start
    for span_start, span_end in spans:
        a = max(span_start, cursor)
        if span_end > a:
            covered += (span_end - a).total_seconds()
            cursor = span_end
    return covered / total


def slot_coverage(
    windows: Sequence[Window], slot_starts: Sequence[datetime], slot_seconds: float
) -> FloatArray:
    """Coverage fraction of each fixed-length slot (feeds P2 docking-window availability)."""
    width = timedelta(seconds=slot_seconds)
    return np.array([coverage_fraction(windows, s, s + width) for s in slot_starts])
