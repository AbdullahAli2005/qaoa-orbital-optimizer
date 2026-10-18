"""Offline sample data committed for tests and CI (D-03).

Regenerate with ``python scripts/refresh_fixtures.py`` (needs network), then update the
ids below.
"""

from pathlib import Path

FIXTURES_DIR = Path(__file__).resolve().parent
SNAPSHOTS_DIR = FIXTURES_DIR / "snapshots"
KERNELS_DIR = FIXTURES_DIR / "kernels"

STATIONS = "snap_2026-10-18_celestrak_stations"  # OMM JSON, 21 objects (4 with NORAD > 99999)
STATIONS_TLE = "snap_2026-10-18_celestrak_stations-tle"  # same group as TLE (17 objects)
VISUAL = "snap_2026-10-18_celestrak_visual"  # ~155 bright payloads and rocket bodies
COSMOS_1408 = "snap_2026-10-18_celestrak_cosmos-1408-debris"
STARLINK_SAMPLE = "snap_2026-10-18_celestrak_starlink-shell-sample"  # 120 objects, one shell
HORIZONS_ISS = "snap_2026-10-18_horizons_iss-20261018t0510-20261018t1710-10m"  # 73 vectors

ALL_SNAPSHOTS = (STATIONS, STATIONS_TLE, VISUAL, COSMOS_1408, STARLINK_SAMPLE, HORIZONS_ISS)
