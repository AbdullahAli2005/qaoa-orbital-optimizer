"""Reference-frame transformations (O-02).

SGP4 outputs positions in **TEME** (True Equator, Mean Equinox of date). This module maps
TEME to:

- **GCRS** (≈ J2000/ICRF, geocentric inertial) via the IAU-1976/1980 precession-nutation
  matrix and the equation of the equinoxes — the classical TEME → J2000 path
  (Vallado et al. 2006, "Revisiting Spacetrack Report #3"). Earth rotation is not involved,
  so no UT1/IERS data is needed. The ~23 mas frame bias is ignored (< 1 m in LEO).
- **ITRS** (Earth-fixed, ECEF) via GMST-82 rotation. Polar motion (~10-20 m) is ignored
  and UT1 − UTC is a parameter (default 0, error ≤ ~0.4 km along-track for |dut1| ≤ 0.9 s).

All functions are vectorized: positions/velocities are ``(n, 3)`` arrays in km and km/s,
paired with an :class:`~core.orbital.time.Epochs` of length ``n``.

Geodetic conversions use WGS-84 through ERFA.
"""

from __future__ import annotations

import erfa
import numpy as np
from numpy.typing import NDArray

from core.orbital.time import Epochs, FloatArray

EARTH_ROTATION_RAD_S = 7.292115146706979e-5  # IERS conventional mean angular velocity
AU_KM = 149_597_870.7
WGS84 = 1


def rot_z(angle: FloatArray) -> NDArray[np.float64]:
    """Frame rotation about z by ``angle`` (rad): ``(n,)`` → ``(n, 3, 3)``.

    ``rot_z(a) @ r`` expresses ``r`` in axes rotated by ``+a`` (Vallado's ROT3).
    """
    c, s = np.cos(angle), np.sin(angle)
    m = np.zeros((*np.shape(angle), 3, 3))
    m[..., 0, 0], m[..., 0, 1] = c, s
    m[..., 1, 0], m[..., 1, 1] = -s, c
    m[..., 2, 2] = 1.0
    return m


def _apply(m: NDArray[np.float64], x: FloatArray) -> FloatArray:
    return np.asarray(np.einsum("nij,nj->ni", m, x), dtype=np.float64)


def _check(r: FloatArray, epochs: Epochs) -> None:
    if r.ndim != 2 or r.shape[1] != 3 or r.shape[0] != len(epochs):
        raise ValueError(f"expected ({len(epochs)}, 3) array, got {r.shape}")


def teme_to_gcrs_matrix(epochs: Epochs) -> NDArray[np.float64]:
    """``(n, 3, 3)`` rotation with ``r_gcrs = M @ r_teme``."""
    tt1, tt2 = epochs.tt()
    npb = np.asarray(erfa.pnm80(tt1, tt2))  # GCRS(J2000 mean) → true of date
    eqeq = np.asarray(erfa.eqeq94(tt1, tt2))  # GAST − GMST
    # r_tod = R3(-eqeq) r_teme ; r_gcrs = NPBᵀ r_tod
    return np.asarray(np.einsum("nji,njk->nik", npb, rot_z(-eqeq)), dtype=np.float64)


def teme_to_gcrs(
    r: FloatArray, v: FloatArray | None, epochs: Epochs
) -> tuple[FloatArray, FloatArray | None]:
    """TEME → GCRS. The slow precession/nutation rate is neglected for velocity."""
    _check(r, epochs)
    m = teme_to_gcrs_matrix(epochs)
    return _apply(m, r), (_apply(m, v) if v is not None else None)


def gcrs_to_teme(
    r: FloatArray, v: FloatArray | None, epochs: Epochs
) -> tuple[FloatArray, FloatArray | None]:
    _check(r, epochs)
    mt = np.swapaxes(teme_to_gcrs_matrix(epochs), 1, 2)
    return _apply(mt, r), (_apply(mt, v) if v is not None else None)


def gmst(epochs: Epochs, dut1_s: float = 0.0) -> FloatArray:
    """Greenwich mean sidereal time (IAU 1982), radians."""
    ut1, ut2 = epochs.ut1(dut1_s)
    return np.asarray(erfa.gmst82(ut1, ut2))


def teme_to_itrs(
    r: FloatArray, v: FloatArray | None, epochs: Epochs, *, dut1_s: float = 0.0
) -> tuple[FloatArray, FloatArray | None]:
    """TEME → ITRS/ECEF (pseudo-Earth-fixed; polar motion ignored)."""
    _check(r, epochs)
    m = rot_z(gmst(epochs, dut1_s))
    r_ecef = _apply(m, r)
    if v is None:
        return r_ecef, None
    omega = np.array([0.0, 0.0, EARTH_ROTATION_RAD_S])
    return r_ecef, _apply(m, v) - np.cross(omega, r_ecef)


def itrs_to_teme(
    r: FloatArray, v: FloatArray | None, epochs: Epochs, *, dut1_s: float = 0.0
) -> tuple[FloatArray, FloatArray | None]:
    _check(r, epochs)
    mt = np.swapaxes(rot_z(gmst(epochs, dut1_s)), 1, 2)
    if v is None:
        return _apply(mt, r), None
    omega = np.array([0.0, 0.0, EARTH_ROTATION_RAD_S])
    return _apply(mt, r), _apply(mt, v + np.cross(omega, r))


def ecef_to_geodetic(r_km: FloatArray) -> tuple[FloatArray, FloatArray, FloatArray]:
    """ECEF km → (latitude deg, longitude deg, height km) on WGS-84."""
    lon, lat, h = erfa.gc2gd(WGS84, np.asarray(r_km, dtype=np.float64) * 1000.0)
    return np.degrees(lat), np.degrees(lon), np.asarray(h) / 1000.0


def geodetic_to_ecef(
    lat_deg: float | FloatArray, lon_deg: float | FloatArray, height_km: float | FloatArray = 0.0
) -> FloatArray:
    """WGS-84 geodetic → ECEF km, shape ``(..., 3)``."""
    xyz = erfa.gd2gc(
        WGS84,
        np.radians(lon_deg),
        np.radians(lat_deg),
        np.asarray(height_km, dtype=np.float64) * 1000.0,
    )
    return np.asarray(xyz) / 1000.0


def sun_position_gcrs(epochs: Epochs) -> FloatArray:
    """Geocentric Sun position (km, GCRS axes) from ERFA's EPV00 Earth ephemeris.

    Geometric (no light-time/aberration); accurate to a few thousand km at 1 AU, i.e.
    ~1e-5 rad in direction — far below what eclipse timing needs.
    """
    tt1, tt2 = epochs.tt()  # TDB − TT < 2 ms: negligible here
    pvh, _ = erfa.epv00(tt1, tt2)
    return -np.asarray(pvh["p"]) * AU_KM


def ric_basis(r: FloatArray, v: FloatArray) -> NDArray[np.float64]:
    """Radial / in-track / cross-track unit vectors as rows: ``(n, 3, 3)``.

    ``ric_basis(r, v) @ d`` gives the (radial, in-track, cross-track) components of ``d``.
    """
    r_hat = r / np.linalg.norm(r, axis=-1, keepdims=True)
    h = np.cross(r, v)
    c_hat = h / np.linalg.norm(h, axis=-1, keepdims=True)
    i_hat = np.cross(c_hat, r_hat)
    return np.stack([r_hat, i_hat, c_hat], axis=-2)
