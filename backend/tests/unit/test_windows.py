from datetime import UTC, datetime, timedelta
from itertools import pairwise

import numpy as np
import pytest

from app.config import REPO_ROOT
from core.ingestion import Catalog, SnapshotStore
from core.ingestion.tle import TLE
from core.orbital import frames
from core.orbital.time import Epochs
from core.orbital.windows import (
    GroundStation,
    Window,
    coverage_fraction,
    eclipse_windows,
    ground_station_passes,
    lighting_windows,
    load_ground_stations,
    look_angles,
    shadow_functions,
    slot_coverage,
)
from tests import fixtures as fx

HOUSTON = GroundStation(name="houston", latitude_deg=29.56, longitude_deg=-95.09)


@pytest.fixture(scope="module")
def iss() -> TLE:
    obj = Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.STATIONS_TLE).get(25544)
    assert obj is not None
    return obj.tle


def t0(tle: TLE) -> datetime:
    return tle.epoch.replace(microsecond=0)


# --------------------------------------------------------------------------- passes


def test_passes_match_skyfield(iss: TLE) -> None:
    """Independent reference: skyfield's own SGP4 + frames + event finder (offline)."""
    from skyfield.api import EarthSatellite, load, wgs84

    ts = load.timescale(builtin=True)
    sat = EarthSatellite(iss.line1, iss.line2, "ISS", ts)
    site = wgs84.latlon(HOUSTON.latitude_deg, HOUSTON.longitude_deg)
    start, stop = t0(iss), t0(iss) + timedelta(hours=24)
    times, events = sat.find_events(
        site,
        ts.from_datetime(start),
        ts.from_datetime(stop),
        altitude_degrees=HOUSTON.min_elevation_deg,
    )
    rises = [t.utc_datetime() for t, e in zip(times, events, strict=True) if e == 0]
    sets = [t.utc_datetime() for t, e in zip(times, events, strict=True) if e == 2]
    peaks = [
        (t.utc_datetime(), (sat - site).at(t).altaz()[0].degrees)
        for t, e in zip(times, events, strict=True)
        if e == 1
    ]

    ours = ground_station_passes(iss, HOUSTON, start, stop)
    assert len(ours) == len(rises) == len(sets) == len(peaks) >= 2
    for p, rise, set_, (peak_t, peak_el) in zip(ours, rises, sets, peaks, strict=True):
        assert abs((p.start - rise).total_seconds()) < 0.5
        assert abs((p.end - set_).total_seconds()) < 0.5
        assert abs((p.max_elevation_time - peak_t).total_seconds()) < 1.0
        assert p.max_elevation_deg == pytest.approx(peak_el, abs=0.02)
        assert p.start < p.max_elevation_time < p.end
        assert p.max_elevation_deg >= HOUSTON.min_elevation_deg


def test_higher_mask_gives_fewer_shorter_passes(iss: TLE) -> None:
    start, stop = t0(iss), t0(iss) + timedelta(hours=24)
    low = ground_station_passes(iss, HOUSTON, start, stop)
    high = ground_station_passes(
        iss, HOUSTON.model_copy(update={"min_elevation_deg": 40}), start, stop
    )
    assert len(high) < len(low)
    assert sum(p.duration_s for p in high) < sum(p.duration_s for p in low)


def test_look_angles_geometry() -> None:
    site = GroundStation(name="null-island", latitude_deg=0.0, longitude_deg=0.0)
    az, el, rng = look_angles(
        np.array([[7000.0, 0.0, 0.0], [0.0, 7000.0, 0.0], [6500.0, 0.0, 500.0]]), site
    )
    assert el[0] == pytest.approx(90.0) and rng[0] == pytest.approx(7000.0 - 6378.137)
    assert el[1] < 0
    assert az[2] == pytest.approx(0.0, abs=1e-9) and 0 < el[2] < 90  # due north


# --------------------------------------------------------------------------- lighting


def test_lighting_timeline_is_complete_and_physical(iss: TLE) -> None:
    start, stop = t0(iss), t0(iss) + timedelta(hours=12)
    timeline = lighting_windows(iss, start, stop)
    assert timeline[0].start == start and timeline[-1].end == stop
    assert timeline[0].starts_before_range and timeline[-1].ends_after_range
    for a, b in pairwise(timeline):
        assert a.end == b.start and a.kind != b.kind
    umbra = [
        w
        for w in timeline
        if w.kind == "umbra" and not (w.starts_before_range or w.ends_after_range)
    ]
    penumbra = [w for w in timeline if w.kind == "penumbra"]
    assert len(umbra) >= 6  # ~8 orbits in 12 h
    assert all(25 * 60 < w.duration_s < 40 * 60 for w in umbra)
    assert all(0 < w.duration_s < 30 for w in penumbra)  # ISS penumbra lasts ~10 s
    sunlit = coverage_fraction([w for w in timeline if w.kind == "sunlit"], start, stop)
    assert 0.55 < sunlit < 0.75


def test_window_edges_are_shadow_boundaries(iss: TLE) -> None:
    from core.orbital.propagate import propagate

    start, stop = t0(iss), t0(iss) + timedelta(hours=6)
    shadows = eclipse_windows(iss, start, stop)
    edges = [
        t
        for w in shadows
        for t, open_ in ((w.start, w.starts_before_range), (w.end, w.ends_after_range))
        if not open_
    ]
    ep = Epochs.from_datetimes(edges)
    eph = propagate([iss], ep)
    r, _ = frames.teme_to_gcrs(eph.r[0], None, ep)
    f_pen, _ = shadow_functions(r, frames.sun_position_gcrs(ep))
    assert np.all(np.abs(f_pen) < 1e-5)  # rad; ~0.1 s of ISS motion


def test_eclipse_windows_match_timeline(iss: TLE) -> None:
    start, stop = t0(iss), t0(iss) + timedelta(hours=6)
    timeline = lighting_windows(iss, start, stop)
    dark = [w for w in timeline if w.kind != "sunlit"]
    merged: list[list[datetime]] = []
    for w in dark:
        if merged and merged[-1][1] == w.start:
            merged[-1][1] = w.end
        else:
            merged.append([w.start, w.end])
    shadows = eclipse_windows(iss, start, stop)
    assert len(shadows) == len(merged)
    for s, (a, b) in zip(shadows, merged, strict=True):
        assert abs((s.start - a).total_seconds()) < 0.05
        assert abs((s.end - b).total_seconds()) < 0.05
    umbra_only = eclipse_windows(iss, start, stop, include_penumbra=False)
    assert sum(w.duration_s for w in umbra_only) < sum(w.duration_s for w in shadows)


def test_shadow_functions_simple_geometry() -> None:
    sun = np.array([[1.496e8, 0.0, 0.0]] * 3)
    sat = np.array([[7000.0, 0.0, 0.0], [-7000.0, 0.0, 0.0], [0.0, 7000.0, 0.0]])
    f_pen, f_umb = shadow_functions(sat, sun)
    assert f_pen[0] > 0 and f_pen[2] > 0  # day side and terminator-plane: lit
    assert f_umb[1] < 0  # directly behind Earth: umbra


# --------------------------------------------------------------------------- coverage


def win(a: int, b: int) -> Window:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    return Window(kind="x", start=base + timedelta(minutes=a), end=base + timedelta(minutes=b))


def test_coverage_fraction_handles_overlap_and_clipping() -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    end = base + timedelta(minutes=100)
    assert coverage_fraction([win(0, 10), win(5, 20), win(90, 120)], base, end) == pytest.approx(
        0.30
    )
    assert coverage_fraction([], base, end) == 0.0
    assert coverage_fraction([win(-10, 200)], base, end) == 1.0
    with pytest.raises(ValueError):
        coverage_fraction([], end, base)


def test_slot_coverage() -> None:
    base = datetime(2026, 1, 1, tzinfo=UTC)
    slots = [base + timedelta(minutes=m) for m in (0, 10, 20)]
    np.testing.assert_allclose(slot_coverage([win(5, 15)], slots, 600), [0.5, 0.5, 0.0])


def test_ground_station_config_loads() -> None:
    stations = load_ground_stations(REPO_ROOT / "configs" / "ground_stations.yaml")
    names = {s.name for s in stations}
    assert {"houston", "islamabad"} <= names
    for s in stations:
        assert np.linalg.norm(s.ecef_km) == pytest.approx(6371, abs=25)
