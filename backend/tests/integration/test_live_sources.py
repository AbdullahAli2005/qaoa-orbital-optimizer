"""Live checks against the real services. Excluded by default; run with ``pytest -m network``."""

from datetime import UTC, datetime, timedelta

import pytest

from core.ingestion.celestrak import CelestrakClient
from core.ingestion.errors import RateLimitedError
from core.ingestion.horizons import HorizonsClient
from core.ingestion.tle import parse_omm_records

pytestmark = pytest.mark.network


def test_celestrak_iss_json() -> None:
    with CelestrakClient() as client:
        try:
            result = client.catalog_numbers([25544])
        except RateLimitedError:
            pytest.skip("CelesTrak says no new data since the last download")
    import json

    (tle,), _ = parse_omm_records(json.loads(result.content))
    assert tle.norad_id == 25544
    assert tle.age_days() < 7


def test_horizons_iss_vectors() -> None:
    start = datetime.now(UTC).replace(minute=0, second=0, microsecond=0) - timedelta(days=1)
    with HorizonsClient() as client:
        result = client.vectors("iss", start, start + timedelta(hours=1), "30m")
    assert len(result.vectors) == 3
    assert result.frame == "ICRF"
