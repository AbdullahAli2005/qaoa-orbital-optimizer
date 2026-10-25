from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from core.orbital import frames
from core.orbital.time import Epochs, TimeGrid, datetime_to_jd, jd_to_datetime

T = datetime(2026, 10, 18, 11, 12, 47, 40768, tzinfo=UTC)


# --------------------------------------------------------------------------- time


def test_jd_round_trip_microseconds() -> None:
    jd, fr = datetime_to_jd(T)
    assert jd % 1 == 0.5
    assert jd_to_datetime(jd, fr) == T
    assert datetime_to_jd(datetime(2000, 1, 1, 12, tzinfo=UTC)) == (2451544.5, 0.5)


def test_naive_datetimes_rejected() -> None:
    with pytest.raises(ValueError):
        datetime_to_jd(datetime(2026, 1, 1))
    with pytest.raises(ValueError):
        TimeGrid(datetime(2026, 1, 1), 10, 5)


def test_grid_span_and_offsets() -> None:
    grid = TimeGrid.span(T, T + timedelta(hours=1), 60)
    assert grid.n == 61
    assert grid.stop == T + timedelta(hours=1)
    assert grid.offsets_s[-1] == 3600
    assert grid.epochs.datetimes()[30] == T + timedelta(minutes=30)
    assert TimeGrid.span(T, T + timedelta(seconds=95), 30).n == 4  # last point ≤ stop
    with pytest.raises(ValueError):
        TimeGrid.span(T, T, 10)


def test_epochs_helpers() -> None:
    ep = Epochs.from_datetimes([T, T + timedelta(seconds=90)])
    assert len(ep) == 2
    np.testing.assert_allclose(ep.seconds_since(T), [0.0, 90.0], atol=1e-6)
    tt1, tt2 = ep.tt()
    tt_minus_utc = ((tt1 - ep.jd) + (tt2 - ep.fr)) * 86400
    np.testing.assert_allclose(tt_minus_utc, 69.184, atol=1e-6)  # 37 leap s + 32.184 s
    with pytest.raises(ValueError):
        Epochs(np.zeros(2), np.zeros(3))


# --------------------------------------------------------------------------- frames

R = np.array([[-6102.44328, -986.33201, -2820.31301], [5000.0, -3000.0, 3500.0]])
V = np.array([[-1.455, -5.527, 5.101], [1.0, 5.0, -4.0]])
T2008 = [datetime(2008, 9, 20, 12, 25, 40, tzinfo=UTC), datetime(2008, 9, 21, tzinfo=UTC)]


def test_teme_to_gcrs_matches_astropy() -> None:
    """Independent implementation (astropy, IAU 2006 + IERS) agrees to ~1 m (frame bias)."""
    from astropy import units as u
    from astropy.coordinates import GCRS, TEME, CartesianRepresentation
    from astropy.time import Time

    ep = Epochs.from_datetimes(T2008)
    ours, _ = frames.teme_to_gcrs(R, None, ep)
    t = Time(T2008)
    ref = TEME(CartesianRepresentation(R.T * u.km), obstime=t).transform_to(GCRS(obstime=t))
    diff_m = np.linalg.norm(ours - ref.cartesian.xyz.to(u.km).value.T, axis=1) * 1000
    assert np.all(diff_m < 2.0), diff_m


def test_teme_to_itrs_matches_astropy_given_dut1() -> None:
    from astropy import units as u
    from astropy.coordinates import ITRS, TEME, CartesianDifferential, CartesianRepresentation
    from astropy.time import Time

    t = Time(T2008)
    dut1 = float(np.mean(t.delta_ut1_utc))
    ep = Epochs.from_datetimes(T2008)
    r_ours, v_ours = frames.teme_to_itrs(R, V, ep, dut1_s=dut1)
    rep = CartesianRepresentation(R.T * u.km, differentials=CartesianDifferential(V.T * u.km / u.s))
    ref = TEME(rep, obstime=t).transform_to(ITRS(obstime=t))
    dr_m = np.linalg.norm(r_ours - ref.cartesian.xyz.to(u.km).value.T, axis=1) * 1000
    dv_m_s = np.linalg.norm(v_ours - ref.velocity.d_xyz.to(u.km / u.s).value.T, axis=1) * 1000
    assert np.all(dr_m < 30.0), dr_m  # remaining difference: polar motion (ignored by design)
    assert np.all(dv_m_s < 0.1), dv_m_s


def test_round_trips_and_orthonormality() -> None:
    ep = Epochs.from_datetimes([T, T + timedelta(hours=3)])
    rg, vg = frames.teme_to_gcrs(R, V, ep)
    r_back, v_back = frames.gcrs_to_teme(rg, vg, ep)
    np.testing.assert_allclose(r_back, R, atol=1e-9)
    np.testing.assert_allclose(v_back, V, atol=1e-12)
    re, ve = frames.teme_to_itrs(R, V, ep, dut1_s=0.1)
    r_back, v_back = frames.itrs_to_teme(re, ve, ep, dut1_s=0.1)
    np.testing.assert_allclose(r_back, R, atol=1e-9)
    np.testing.assert_allclose(v_back, V, atol=1e-12)
    m = frames.teme_to_gcrs_matrix(ep)
    np.testing.assert_allclose(
        m @ np.swapaxes(m, 1, 2), np.broadcast_to(np.eye(3), m.shape), atol=1e-14
    )
    np.testing.assert_allclose(np.linalg.norm(rg, axis=1), np.linalg.norm(R, axis=1))


def test_shape_validation() -> None:
    with pytest.raises(ValueError):
        frames.teme_to_gcrs(R[:1], None, Epochs.from_datetimes(T2008))


def test_geodetic_round_trip_and_known_points() -> None:
    np.testing.assert_allclose(frames.geodetic_to_ecef(0.0, 0.0, 0.0), [6378.137, 0, 0], atol=1e-9)
    north_pole = frames.geodetic_to_ecef(90.0, 0.0, 0.0)
    assert north_pole[2] == pytest.approx(6356.752314245, abs=1e-6)  # WGS-84 polar radius
    pts = frames.geodetic_to_ecef(
        np.array([33.68, -45.0]), np.array([73.05, 170.0]), np.array([0.5, 420.0])
    )
    lat, lon, h = frames.ecef_to_geodetic(pts)
    np.testing.assert_allclose(lat, [33.68, -45.0], atol=1e-9)
    np.testing.assert_allclose(lon, [73.05, 170.0], atol=1e-9)
    np.testing.assert_allclose(h, [0.5, 420.0], atol=1e-9)


@pytest.mark.parametrize(
    ("when", "ra_deg", "dec_deg"),
    [
        (datetime(2026, 3, 20, 14, 46, tzinfo=UTC), 0.0, 0.0),  # March equinox
        (datetime(2026, 6, 21, 8, 24, tzinfo=UTC), 90.0, 23.44),  # June solstice
        (datetime(2026, 12, 21, 20, 50, tzinfo=UTC), 270.0, -23.44),  # December solstice
    ],
)
def test_sun_direction_at_equinox_and_solstices(
    when: datetime, ra_deg: float, dec_deg: float
) -> None:
    # Equinoxes/solstices are defined in the equator-and-equinox *of date*; GCRS uses J2000
    # axes (~0.37 deg of precession away by 2026), so compare in TEME (of-date) axes.
    ep = Epochs.single(when)
    sun_gcrs = frames.sun_position_gcrs(ep)
    sun = frames.gcrs_to_teme(sun_gcrs, None, ep)[0][0]
    ra_j2000 = np.degrees(np.arctan2(sun_gcrs[0, 1], sun_gcrs[0, 0])) % 360
    assert 0.3 < (ra_deg - ra_j2000) % 360 < 0.45  # precession J2000 -> 2026
    dist_au = np.linalg.norm(sun) / frames.AU_KM
    assert 0.98 < dist_au < 1.02
    ra = np.degrees(np.arctan2(sun[1], sun[0])) % 360
    dec = np.degrees(np.arcsin(sun[2] / np.linalg.norm(sun)))
    assert min(abs(ra - ra_deg), 360 - abs(ra - ra_deg)) < 0.05
    assert dec == pytest.approx(dec_deg, abs=0.01)


def test_ric_basis() -> None:
    basis = frames.ric_basis(R, V)
    np.testing.assert_allclose(
        basis @ np.swapaxes(basis, 1, 2), np.broadcast_to(np.eye(3), basis.shape), atol=1e-12
    )
    radial = np.einsum("nij,nj->ni", basis, R)
    np.testing.assert_allclose(radial[:, 0], np.linalg.norm(R, axis=1))
    np.testing.assert_allclose(radial[:, 1:], 0, atol=1e-9)
    along = np.einsum("nij,nj->ni", basis, V)
    assert np.all(along[:, 1] > 0) and np.allclose(along[:, 2], 0, atol=1e-12)
