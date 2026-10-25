"""Property tests: the O(n log n) band-overlap helpers agree with brute force."""

import numpy as np
from hypothesis import given, settings
from hypothesis import strategies as st

from core.orbital import pruning

bands = st.lists(
    st.tuples(st.floats(0, 2000, allow_nan=False), st.floats(0, 300, allow_nan=False)),
    min_size=1,
    max_size=40,
)


def split(data: list[tuple[float, float]]) -> tuple[np.ndarray, np.ndarray]:
    lo = np.array([a for a, _ in data])
    return lo, lo + np.array([w for _, w in data])


@settings(max_examples=200, deadline=None)
@given(bands)
def test_count_overlapping_pairs(data: list[tuple[float, float]]) -> None:
    lo, hi = split(data)
    n = lo.size
    brute = sum(bool(lo[i] <= hi[j] and lo[j] <= hi[i]) for i in range(n) for j in range(i + 1, n))
    assert pruning.count_overlapping_pairs(lo, hi) == brute


@settings(max_examples=200, deadline=None)
@given(bands)
def test_has_overlap(data: list[tuple[float, float]]) -> None:
    lo, hi = split(data)
    n = lo.size
    brute = [any(lo[i] <= hi[j] and lo[j] <= hi[i] for j in range(n) if j != i) for i in range(n)]
    assert pruning.has_overlap(lo, hi).tolist() == brute
