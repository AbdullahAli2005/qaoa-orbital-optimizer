"""Spatial pruning for conjunction screening (O-05).

Two complementary filters keep screening near-linear in the number of objects:

1. **Apogee/perigee (altitude-band) filter** — two objects whose radial bands
   ``[perigee - pad, apogee + pad]`` do not overlap can never come close (Hoots et al.
   1984). Objects whose band overlaps nobody's are dropped before propagation.
2. **KD-tree proximity** — at each time step, only pairs closer than the screening radius
   are kept (``scipy.spatial.cKDTree.query_pairs``), instead of all ``n²/2`` pairs.
"""

from __future__ import annotations

from collections.abc import Sequence

import numpy as np
from numpy.typing import NDArray
from scipy.spatial import cKDTree

from core.ingestion.tle import TLE

IntArray = NDArray[np.int64]


def altitude_bands(
    tles: Sequence[TLE], pad_km: float
) -> tuple[NDArray[np.float64], NDArray[np.float64]]:
    lo = np.array([t.perigee_alt_km for t in tles]) - pad_km
    hi = np.array([t.apogee_alt_km for t in tles]) + pad_km
    return lo, hi


def bands_overlap(
    lo: NDArray[np.float64], hi: NDArray[np.float64], i: IntArray, j: IntArray
) -> NDArray[np.bool_]:
    """Vectorized: do the bands of objects ``i[k]`` and ``j[k]`` overlap?"""
    return (lo[i] <= hi[j]) & (lo[j] <= hi[i])


def count_overlapping_pairs(lo: NDArray[np.float64], hi: NDArray[np.float64]) -> int:
    """Number of unordered pairs with overlapping bands, in O(n log n).

    Pairs that do *not* overlap are those with ``lo_j > hi_i`` for some ordering, and each
    such pair is counted exactly once by ``Σ_i #{j : lo_j > hi_i}``.
    """
    n = lo.size
    lo_sorted = np.sort(lo)
    disjoint = int(np.sum(n - np.searchsorted(lo_sorted, hi, side="right")))
    return n * (n - 1) // 2 - disjoint


def has_overlap(lo: NDArray[np.float64], hi: NDArray[np.float64]) -> NDArray[np.bool_]:
    """Per object: does its band overlap at least one *other* object's band?"""
    lo_sorted, hi_sorted = np.sort(lo), np.sort(hi)
    starts_before_my_end = np.searchsorted(lo_sorted, hi, side="right")
    ends_before_my_start = np.searchsorted(hi_sorted, lo, side="left")
    return (starts_before_my_end - ends_before_my_start - 1) > 0


def close_pairs(points: NDArray[np.float64], radius_km: float) -> IntArray:
    """``(m, 2)`` index pairs ``i < j`` with distance ≤ ``radius_km`` (NaN rows skipped)."""
    ok = np.flatnonzero(np.isfinite(points).all(axis=1))
    if ok.size < 2:
        return np.empty((0, 2), dtype=np.int64)
    pairs = cKDTree(points[ok]).query_pairs(radius_km, output_type="ndarray")
    if pairs.size == 0:
        return np.empty((0, 2), dtype=np.int64)
    mapped = ok[pairs]
    return np.asarray(np.sort(mapped, axis=1), dtype=np.int64)


def encode_pairs(pairs: IntArray, n: int) -> IntArray:
    return pairs[:, 0] * n + pairs[:, 1]


def decode_pairs(codes: IntArray, n: int) -> IntArray:
    return np.stack([codes // n, codes % n], axis=1)
