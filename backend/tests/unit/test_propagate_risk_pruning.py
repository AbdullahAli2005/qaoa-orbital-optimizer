import math
from datetime import timedelta

import numpy as np
import pytest

from core.ingestion.tle import TLE, checksum, parse_tle
from core.orbital import pruning
from core.orbital.propagate import PointPropagator, propagate
from core.orbital.risk import RiskModel
from core.orbital.time import Epochs, TimeGrid
from tests.unit.test_tle import ISS_L1, ISS_L2, OLD_L1, OLD_L2

ISS = parse_tle(ISS_L1, ISS_L2, "ISS")
OLD = parse_tle(OLD_L1, OLD_L2, "OLD ISS")


def _fix(l2: str) -> TLE:
    """ISS elements under a new id with the given line 2 (checksums recomputed)."""
    l1 = "1 99999" + ISS_L1[7:]
    l1 = l1[:68] + str(checksum(l1))
    l2 = "2 99999" + l2[7:]
    l2 = l2[:68] + str(checksum(l2))
    return parse_tle(l1, l2, "DOOMED")


# --------------------------------------------------------------------------- propagate


def test_ephemeris_shape_and_matches_scalar_sgp4() -> None:
    grid = TimeGrid.span(ISS.epoch, ISS.epoch + timedelta(hours=2), 600)
    eph = propagate([ISS, OLD], grid)
    assert eph.r.shape == (2, grid.n, 3) and eph.n_objects == 2 and eph.n_times == grid.n
    assert eph.valid.all()
    sat = ISS.to_satrec()
    for k in (0, 5, grid.n - 1):
        _, r, v = sat.sgp4(grid.epochs.jd[k], grid.epochs.fr[k])
        np.testing.assert_allclose(eph.r[0, k], r, atol=1e-9)
        np.testing.assert_allclose(eph.v[0, k], v, atol=1e-12)
    radius = np.linalg.norm(eph.r[0], axis=1)
    assert np.all((radius > 6700) & (radius < 6830))
    assert eph.index_of(25544) == 0
    with pytest.raises(KeyError):
        eph.index_of(1)


def test_point_propagator_matches_grid() -> None:
    grid = TimeGrid.span(ISS.epoch, ISS.epoch + timedelta(hours=1), 60)
    eph = propagate([ISS], grid)
    prop = PointPropagator(ISS, grid)
    r, v = prop.state(1800.0)
    np.testing.assert_allclose(r, eph.r[0, 30], atol=1e-8)
    np.testing.assert_allclose(v, eph.v[0, 30], atol=1e-11)
    assert prop.epochs([1800.0]).datetimes()[0] == grid.at(1800)


def test_frames_from_ephemeris() -> None:
    grid = TimeGrid.span(ISS.epoch, ISS.epoch + timedelta(minutes=30), 300)
    eph = propagate([ISS], grid)
    for frame in ("teme", "gcrs", "itrs"):
        r, v = eph.states(0, frame)  # type: ignore[arg-type]
        assert r.shape == v.shape == (grid.n, 3)
        np.testing.assert_allclose(np.linalg.norm(r, axis=1), np.linalg.norm(eph.r[0], axis=1))
    _, v_itrs = eph.states(0, "itrs")
    assert np.all(np.linalg.norm(v_itrs, axis=1) < np.linalg.norm(eph.v[0], axis=1))


def test_propagation_errors_become_nan() -> None:
    doomed = _fix(ISS_L2[:52] + "18.00000000" + ISS_L2[63:])
    eph = propagate([ISS, doomed], Epochs.single(ISS.epoch + timedelta(hours=1)))
    assert eph.valid[0].all() and not eph.valid[1].any()
    assert np.isnan(eph.r[1]).all()
    assert list(eph.errors_summary()) == [99999]
    with pytest.raises(ValueError):
        propagate([], Epochs.single(ISS.epoch))


# --------------------------------------------------------------------------- pruning


def brute_overlap_count(lo: np.ndarray, hi: np.ndarray) -> int:
    n = lo.size
    return sum(lo[i] <= hi[j] and lo[j] <= hi[i] for i in range(n) for j in range(i + 1, n))


def test_altitude_band_helpers() -> None:
    lo = np.array([400.0, 410.0, 1000.0, 35700.0, 35780.0])
    hi = np.array([420.0, 430.0, 1010.0, 35790.0, 35800.0])
    assert pruning.count_overlapping_pairs(lo, hi) == brute_overlap_count(lo, hi) == 2
    np.testing.assert_array_equal(pruning.has_overlap(lo, hi), [True, True, False, True, True])
    i, j = np.array([0, 0, 3]), np.array([1, 2, 4])
    np.testing.assert_array_equal(pruning.bands_overlap(lo, hi, i, j), [True, False, True])


def test_close_pairs_matches_brute_force_and_skips_nan() -> None:
    rng = np.random.default_rng(0)
    pts = rng.uniform(-100, 100, size=(60, 3))
    pts[7] = np.nan
    got = {tuple(p) for p in pruning.close_pairs(pts, 30.0)}
    want = {
        (i, j)
        for i in range(60)
        for j in range(i + 1, 60)
        if np.isfinite(pts[[i, j]]).all() and np.linalg.norm(pts[i] - pts[j]) <= 30.0
    }
    assert got == want and want
    assert pruning.close_pairs(pts[:1], 30.0).shape == (0, 2)


def test_pair_codes_round_trip() -> None:
    pairs = np.array([[0, 1], [3, 9], [8, 9]])
    np.testing.assert_array_equal(pruning.decode_pairs(pruning.encode_pairs(pairs, 10), 10), pairs)


# --------------------------------------------------------------------------- risk


def test_pc_zero_miss_has_closed_form() -> None:
    model = RiskModel(hard_body_radius_km=0.02)
    sigma = 1.0
    assert model.probability(0.0, sigma) == pytest.approx(1 - math.exp(-(0.02**2) / 2), rel=1e-9)


def test_pc_small_hbr_approximation_and_monotonicity() -> None:
    model = RiskModel(hard_body_radius_km=0.01)
    sigma = 2.0
    pcs = [model.probability(d, sigma) for d in (0.0, 1.0, 2.0, 5.0, 10.0)]
    assert pcs == sorted(pcs, reverse=True)
    for d in (1.0, 3.0):
        approx = (0.01**2 / (2 * sigma**2)) * math.exp(-(d**2) / (2 * sigma**2))
        assert model.probability(d, sigma) == pytest.approx(approx, rel=1e-3)


def test_sigma_growth_score_and_levels() -> None:
    model = RiskModel(sigma0_km=1.0, sigma_growth_km_per_day=2.0)
    assert model.sigma_km(-1.5) == model.sigma_km(1.5) == 4.0
    assert model.combined_sigma_km(0, 0) == pytest.approx(math.sqrt(2))
    assert model.score(1e-12) == 0.0 and model.score(1e-2) == 1.0
    assert model.score(1e-6) == pytest.approx(4 / 7)
    assert (model.level(2e-4), model.level(5e-6), model.level(1e-9)) == ("high", "medium", "low")
    sigma, pc, score, level = model.assess(0.05, 0.0, 0.0)
    assert sigma == pytest.approx(math.sqrt(2)) and 0 < pc < 1 and 0 <= score <= 1
    assert level in {"high", "medium", "low"}
    with pytest.raises(ValueError):
        model.probability(1.0, 0.0)
