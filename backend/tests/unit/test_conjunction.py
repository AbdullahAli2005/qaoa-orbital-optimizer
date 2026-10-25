"""Conjunction screening, checked against an independent brute force on real Starlink data."""

from datetime import timedelta

import numpy as np
import pytest

from core.ingestion import Catalog, SnapshotStore
from core.ingestion.tle import TLE
from core.orbital.conjunction import ScreeningConfig, ScreeningResult, screen
from core.orbital.propagate import propagate
from core.orbital.time import TimeGrid
from tests import fixtures as fx

THRESHOLD_KM = 10.0
HOURS = 4.0


@pytest.fixture(scope="module")
def starlink() -> Catalog:
    return Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.STARLINK_SAMPLE)


@pytest.fixture(scope="module")
def stations() -> Catalog:
    return Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.STATIONS)


def start_of(catalog: Catalog):  # type: ignore[no-untyped-def]
    assert catalog.reference_epoch is not None
    return catalog.reference_epoch.replace(microsecond=0)


@pytest.fixture(scope="module")
def result(starlink: Catalog) -> ScreeningResult:
    return screen(
        starlink,
        ScreeningConfig(start=start_of(starlink), duration_hours=HOURS, threshold_km=THRESHOLD_KM),
    )


def brute_force_minima(
    tles: list[TLE], grid: TimeGrid, threshold_km: float
) -> list[tuple[int, int, float, float]]:
    """All pairs, every 1-s step, linearized closest approach inside each step.

    No KD-tree, no altitude filter, no root finding — an independent reference.
    Returns ``(norad_a, norad_b, t_offset_s, miss_km)``.
    """
    eph = propagate(tles, grid)
    dt = grid.step_s
    out = []
    ids = eph.norad_ids
    for i in range(len(tles) - 1):
        dr = eph.r[i + 1 :, :-1] - eph.r[i, :-1]
        dv = eph.v[i + 1 :, :-1] - eph.v[i, :-1]
        dv2 = np.einsum("pkd,pkd->pk", dv, dv)
        t_star = -np.einsum("pkd,pkd->pk", dr, dv) / dv2
        interior = (t_star > 0) & (t_star <= dt)
        closest = dr + t_star[..., None] * dv
        dmin = np.linalg.norm(closest, axis=-1)
        hit = interior & (dmin < threshold_km)
        for p, k in zip(*np.nonzero(hit), strict=True):
            out.append(
                (
                    int(ids[i]),
                    int(ids[i + 1 + p]),
                    float(grid.offsets_s[k] + t_star[p, k]),
                    float(dmin[p, k]),
                )
            )
    return out


@pytest.mark.slow
def test_screen_finds_exactly_the_brute_force_events(
    starlink: Catalog, result: ScreeningResult
) -> None:
    tles = sorted(starlink.tles(), key=lambda t: t.norad_id)
    grid = TimeGrid(start_of(starlink), 1.0, int(HOURS * 3600) + 1)
    margin = 0.05
    brute = brute_force_minima(tles, grid, THRESHOLD_KM + margin)
    assert brute, "fixture window should contain close approaches"

    found = {
        (
            e.primary_norad,
            e.secondary_norad,
            (e.tca - grid.start).total_seconds(),
            e.miss_distance_km,
        )
        for e in result.events
    }
    for a, b, t, d in brute:
        if d >= THRESHOLD_KM - margin:
            continue  # borderline: linearization error could flip it either way
        match = [f for f in found if f[:2] == (a, b) and abs(f[2] - t) < 1.0]
        assert match, f"missed {a}x{b} at +{t:.0f}s ({d:.3f} km)"
        assert match[0][3] == pytest.approx(d, abs=0.02)
    for a, b, t, d in found:
        assert any(x[:2] == (a, b) and abs(x[2] - t) < 1.0 for x in brute), (a, b, t, d)


def test_events_are_true_local_minima(starlink: Catalog, result: ScreeningResult) -> None:
    by_id = {t.norad_id: t.to_satrec() for t in starlink.tles()}
    for e in result.events:
        dists = []
        for dt_s in (-0.5, 0.0, 0.5):
            t = e.tca + timedelta(seconds=dt_s)
            grid = TimeGrid(t, 1.0, 1)
            jd, fr = grid.epochs.jd[0], grid.epochs.fr[0]
            _, ra, _ = by_id[e.primary_norad].sgp4(jd, fr)
            _, rb, _ = by_id[e.secondary_norad].sgp4(jd, fr)
            dists.append(float(np.linalg.norm(np.subtract(rb, ra))))
        assert dists[1] == pytest.approx(e.miss_distance_km, abs=1e-6)
        assert dists[1] <= dists[0] and dists[1] <= dists[2]


def test_event_fields_are_consistent(result: ScreeningResult) -> None:
    assert result.events
    for e in result.events:
        assert e.primary_norad < e.secondary_norad
        assert 0 <= e.miss_distance_km <= THRESHOLD_KM
        ric = np.array([e.radial_km, e.in_track_km, e.cross_track_km])
        assert np.linalg.norm(ric) == pytest.approx(e.miss_distance_km, rel=1e-9)
        assert 0 < e.relative_speed_km_s < 16
        assert e.risk_level in {"high", "medium", "low"} and 0 <= e.risk_score <= 1
        assert result.config.start <= e.tca <= result.config.start + timedelta(hours=HOURS)
    assert result.events == sorted(
        result.events, key=lambda e: (e.tca, e.primary_norad, e.secondary_norad)
    )
    assert result.pairs() == sorted({e.pair for e in result.events})
    s = result.stats
    assert s.n_events == len(result.events)
    assert s.n_candidate_pairs <= s.n_pairs_altitude_overlap <= s.n_pairs_total


def test_coarser_step_gives_the_same_events(starlink: Catalog, result: ScreeningResult) -> None:
    coarse = screen(
        starlink,
        ScreeningConfig(
            start=start_of(starlink), duration_hours=HOURS, threshold_km=THRESHOLD_KM, step_s=60
        ),
    )
    key = [(e.pair, round(e.miss_distance_km, 6)) for e in result.events]
    assert [(e.pair, round(e.miss_distance_km, 6)) for e in coarse.events] == key


def test_docked_vehicles_are_co_orbiting_not_events(stations: Catalog) -> None:
    res = screen(
        stations, ScreeningConfig(start=start_of(stations), duration_hours=6, primaries=(25544,))
    )
    assert res.events == []
    partners = {c.secondary_norad for c in res.co_orbiting if c.primary_norad == 25544}
    assert {36086, 49044} <= partners  # POISK, NAUKA (ISS modules with their own ids)
    for c in res.co_orbiting:
        assert 25544 in (c.primary_norad, c.secondary_norad)
        assert c.fraction_close >= 0.9 and c.min_distance_km <= 5.0


def test_primaries_restrict_pairs(starlink: Catalog, result: ScreeningResult) -> None:
    primary = result.events[0].primary_norad
    sub = screen(
        starlink,
        ScreeningConfig(
            start=start_of(starlink),
            duration_hours=HOURS,
            threshold_km=THRESHOLD_KM,
            primaries=(primary,),
        ),
    )
    assert sub.events
    assert all(primary in e.pair for e in sub.events)
    assert {e.pair for e in sub.events} == {e.pair for e in result.events if primary in e.pair}


def test_altitude_filter_drops_isolated_objects(starlink: Catalog) -> None:
    debris = Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.COSMOS_1408).get(50058)
    assert debris is not None and debris.tle.apogee_alt_km < 260  # far below the ~465 km shell
    tles = [*starlink.tles()[:5], debris.tle]
    res = screen(tles, ScreeningConfig(start=start_of(starlink), duration_hours=1))
    assert res.stats.n_objects == 6
    assert res.stats.n_objects_after_altitude_filter == 5
    assert res.stats.n_pairs_altitude_overlap == 10  # only shell-shell pairs remain


def test_config_validation_and_degenerate_inputs(starlink: Catalog) -> None:
    with pytest.raises(ValueError):
        ScreeningConfig(start=start_of(starlink), step_s=0)
    with pytest.raises(ValueError):
        screen(starlink.tles()[:1], ScreeningConfig(start=start_of(starlink)))
    cfg = ScreeningConfig(start=start_of(starlink), threshold_km=10, step_s=30)
    assert cfg.screening_radius_km == pytest.approx(10 + 15.8 * 15)
