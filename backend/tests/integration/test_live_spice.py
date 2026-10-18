"""SPICE geometry with real kernels. Downloads ~37 MB into data/kernels on first run.

Excluded by default; run with ``pytest -m network``.
"""

from datetime import UTC, datetime, timedelta

import numpy as np
import pytest

from app.config import get_settings
from core.ingestion.spice import EARTH_FIXED_FRAME, KernelManager

pytestmark = [pytest.mark.network, pytest.mark.slow]
T = datetime(2026, 10, 18, 12, tzinfo=UTC)


def test_earth_rotation_rate() -> None:
    with KernelManager(get_settings().kernels_dir).session("earth") as s:
        r1 = s.rotation("J2000", EARTH_FIXED_FRAME, T)
        r2 = s.rotation("J2000", EARTH_FIXED_FRAME, T + timedelta(hours=1))
    assert np.allclose(r1 @ r1.T, np.eye(3))
    d = r2 @ r1.T
    degrees_per_hour = -np.degrees(np.arctan2(d[1, 0], d[0, 0]))
    assert degrees_per_hour == pytest.approx(15.0411, abs=1e-3)  # sidereal rate


def test_sun_distance_is_about_one_au() -> None:
    with KernelManager(get_settings().kernels_dir).session("ephemeris") as s:
        sun = s.sun_positions_km([T, T + timedelta(days=1)])
    assert sun.shape == (2, 3)
    distances_au = np.linalg.norm(sun, axis=1) / 149_597_870.7
    assert np.all((distances_au > 0.98) & (distances_au < 1.02))
