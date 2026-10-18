from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest

from core.ingestion.cache import RequestInfo, SnapshotStore
from core.ingestion.celestrak import CelestrakClient
from core.ingestion.errors import FetchError
from core.ingestion.horizons import HorizonsClient
from core.ingestion.http import RetryPolicy
from core.ingestion.nasa_open import DonkiClient
from core.ingestion.pipeline import (
    SnapshotPayload,
    ingest,
    ingest_celestrak_group,
    ingest_celestrak_objects,
    ingest_donki,
    ingest_horizons_vectors,
    load_donki_records,
    load_horizons_vectors,
)
from tests.conftest import Recorder
from tests.unit.test_donki import GST
from tests.unit.test_horizons import payload as horizons_payload
from tests.unit.test_tle import ISS_L1, ISS_L2, OMM_SOYUZ

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]
NOW = datetime(2026, 10, 18, 12, tzinfo=UTC)
NO_RETRY = RetryPolicy(max_retries=0)


def fake_payload(content: bytes = b"x") -> SnapshotPayload:
    return SnapshotPayload(
        files={"gp.tle": content},
        fmt="tle",
        request=RequestInfo(url="u"),
        primary_file="gp.tle",
        n_objects=1,
    )


class Fetcher:
    def __init__(self, *results: SnapshotPayload | Exception):
        self.results = list(results)
        self.calls = 0

    def __call__(self) -> SnapshotPayload:
        self.calls += 1
        item = self.results.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def test_fetches_then_reuses_same_day(store: SnapshotStore) -> None:
    fetch = Fetcher(fake_payload())
    first = ingest(store, "celestrak", "g", fetch, now=NOW)
    assert first.status == "fetched" and first.error is None
    second = ingest(store, "celestrak", "g", fetch, now=NOW + timedelta(hours=5))
    assert second.status == "cached" and second.manifest == first.manifest
    assert fetch.calls == 1


def test_new_day_fetches_new_snapshot(store: SnapshotStore) -> None:
    ingest(store, "celestrak", "g", Fetcher(fake_payload(b"a")), now=NOW)
    out = ingest(store, "celestrak", "g", Fetcher(fake_payload(b"b")), now=NOW + timedelta(days=1))
    assert out.status == "fetched"
    assert len(store.list()) == 2


def test_max_age_allows_reuse_across_days(store: SnapshotStore) -> None:
    ingest(store, "celestrak", "g", Fetcher(fake_payload()), now=NOW)
    fetch = Fetcher(fake_payload())
    out = ingest(store, "celestrak", "g", fetch, now=NOW + timedelta(hours=20), max_age_hours=24)
    assert out.status == "cached" and fetch.calls == 0


def test_failure_serves_stale_snapshot(store: SnapshotStore) -> None:
    good = ingest(store, "celestrak", "g", Fetcher(fake_payload()), now=NOW)
    out = ingest(store, "celestrak", "g", Fetcher(FetchError("down")), now=NOW + timedelta(days=2))
    assert out.status == "stale" and out.is_stale
    assert out.manifest == good.manifest
    assert out.error == "down"


def test_failure_without_any_snapshot_raises(store: SnapshotStore) -> None:
    with pytest.raises(FetchError):
        ingest(store, "celestrak", "g", Fetcher(FetchError("down")), now=NOW)


def test_unexpected_errors_are_not_swallowed(store: SnapshotStore) -> None:
    ingest(store, "celestrak", "g", Fetcher(fake_payload()), now=NOW)
    with pytest.raises(ZeroDivisionError):
        ingest(store, "celestrak", "g", Fetcher(ZeroDivisionError()), now=NOW + timedelta(days=1))


def test_celestrak_group_end_to_end(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, json=[OMM_SOYUZ]))
    out = ingest_celestrak_group(store, "stations", client=CelestrakClient(client, retry=NO_RETRY))
    m = out.manifest
    assert m.group == "stations" and m.format == "omm_json" and m.n_objects == 1
    assert m.primary_file == "gp.json"
    assert m.request.params == {"GROUP": "stations", "FORMAT": "JSON"}


def test_celestrak_tle_group_gets_suffix(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, text=f"ISS\n{ISS_L1}\n{ISS_L2}\n"))
    out = ingest_celestrak_group(
        store, "stations", fmt="tle", client=CelestrakClient(client, retry=NO_RETRY)
    )
    assert out.manifest.group == "stations-tle" and out.manifest.format == "tle"


def test_celestrak_objects_label_and_ids(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, json=[OMM_SOYUZ]))
    out = ingest_celestrak_objects(
        store, [100057], label="Soyuz", client=CelestrakClient(client, retry=NO_RETRY)
    )
    assert out.manifest.group == "soyuz"
    assert out.manifest.extras["norad_ids"] == [100057]


def test_caller_client_is_not_closed(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, json=[OMM_SOYUZ]))
    ingest_celestrak_group(store, "stations", client=CelestrakClient(client, retry=NO_RETRY))
    assert not client.is_closed


def test_horizons_end_to_end(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(horizons_payload())
    start = datetime(2026, 10, 17, tzinfo=UTC)
    out = ingest_horizons_vectors(
        store,
        "iss",
        start,
        start + timedelta(hours=6),
        "6h",
        client=HorizonsClient(client, retry=NO_RETRY),
    )
    m = out.manifest
    assert m.group == "iss-20261017t0000-20261017t0600-6h"
    assert m.extras["time_scale"] == "UT" and m.extras["n_epochs"] == 2
    assert {f.name for f in m.files} == {"vectors.csv", "horizons.txt"}
    vectors = load_horizons_vectors(store, m.id)
    assert vectors[0].x_km == pytest.approx(-3732.610112981325)


def test_donki_end_to_end(store: SnapshotStore, mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, json=GST))
    out = ingest_donki(
        store,
        "GST",
        date(2024, 5, 1),
        date(2024, 5, 31),
        client=DonkiClient("k", client, retry=NO_RETRY),
    )
    assert out.manifest.group == "gst-2024-05-01-2024-05-31"
    assert out.manifest.n_objects == 2
    assert load_donki_records(store, out.manifest.id)[0]["gstID"] == GST[0]["gstID"]
