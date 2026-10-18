import json
from collections.abc import Callable

import httpx
import pytest

from core.ingestion.celestrak import CelestrakClient
from core.ingestion.errors import FetchError, RateLimitedError
from core.ingestion.http import RetryPolicy
from tests.conftest import Recorder
from tests.unit.test_tle import ISS_L1, ISS_L2, OMM_SOYUZ

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]
TLE_BODY = f"ISS (ZARYA)             \r\n{ISS_L1}\r\n{ISS_L2}\r\n"


def test_group_tle(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    client, rec = mock_http(httpx.Response(200, text=TLE_BODY))
    result = CelestrakClient(client, retry=no_retry).group("stations", "tle")
    assert result.n_objects == 1
    assert result.content == TLE_BODY.encode()
    assert result.params == {"GROUP": "stations", "FORMAT": "TLE"}
    assert rec.requests[0].url.params["GROUP"] == "stations"
    assert rec.requests[0].url.host == "celestrak.org"


def test_group_json_is_default(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    client, rec = mock_http(httpx.Response(200, json=[OMM_SOYUZ]))
    result = CelestrakClient(client, retry=no_retry).group("stations")
    assert result.fmt == "json"
    assert result.n_objects == 1
    assert rec.requests[0].url.params["FORMAT"] == "JSON"


def test_invalid_records_are_counted_not_fatal(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    bad = ISS_L1[:-1] + "0"
    client, _ = mock_http(httpx.Response(200, text=f"{TLE_BODY}BAD\n{bad}\n{ISS_L2}\n"))
    result = CelestrakClient(client, retry=no_retry).group("stations", "tle")
    assert (result.n_objects, result.n_invalid) == (1, 1)
    assert "checksum" in result.warnings[0]


@pytest.mark.parametrize(
    "body",
    ['Invalid query: "GROUP=nope&FORMAT=tle" (GROUP=nope not found)', "No GP data found", ""],
)
def test_no_data_responses(mock_http: MockHttp, no_retry: RetryPolicy, body: str) -> None:
    client, _ = mock_http(httpx.Response(200, text=body))
    with pytest.raises(FetchError):
        CelestrakClient(client, retry=no_retry).group("nope", "tle")


def test_403_means_not_updated_yet(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    msg = "GP data has not updated since your last successful download of GROUP=starlink"
    client, _ = mock_http(httpx.Response(403, text=msg))
    with pytest.raises(RateLimitedError, match="has not updated"):
        CelestrakClient(client, retry=no_retry).group("starlink")


def test_all_records_invalid_is_an_error(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    client, _ = mock_http(httpx.Response(200, json=[{"OBJECT_NAME": "BROKEN"}]))
    with pytest.raises(FetchError, match="no valid records"):
        CelestrakClient(client, retry=no_retry).group("stations")


def test_invalid_json(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    client, _ = mock_http(httpx.Response(200, text="[not json"))
    with pytest.raises(FetchError, match="invalid JSON"):
        CelestrakClient(client, retry=no_retry).group("stations")


def test_server_errors_are_retried(mock_http: MockHttp) -> None:
    client, rec = mock_http(httpx.Response(503), httpx.Response(200, text=TLE_BODY))
    policy = RetryPolicy(max_retries=1, backoff_base_s=0, backoff_cap_s=0)
    assert CelestrakClient(client, retry=policy).group("stations", "tle").n_objects == 1
    assert len(rec.requests) == 2


def test_catalog_numbers_merges_one_request_per_id(
    mock_http: MockHttp, no_retry: RetryPolicy
) -> None:
    other = OMM_SOYUZ | {"NORAD_CAT_ID": 100712, "OBJECT_NAME": "PROGRESS-MS 35"}
    client, rec = mock_http(
        httpx.Response(200, json=[OMM_SOYUZ]), httpx.Response(200, json=[other])
    )
    result = CelestrakClient(client, retry=no_retry).catalog_numbers([100057, 100712, 100057])
    assert [r.url.params["CATNR"] for r in rec.requests] == ["100057", "100712"]
    assert result.n_objects == 2
    assert [r["NORAD_CAT_ID"] for r in json.loads(result.content)] == [100057, 100712]
    assert result.params["CATNR"] == "100057,100712"


def test_catalog_numbers_tle_concatenates(mock_http: MockHttp, no_retry: RetryPolicy) -> None:
    client, _ = mock_http(httpx.Response(200, text=TLE_BODY), httpx.Response(200, text=TLE_BODY))
    result = CelestrakClient(client, retry=no_retry).catalog_numbers([1, 2], "tle")
    assert result.content.count(b"\n1 25544") == 2


def test_catalog_numbers_requires_ids() -> None:
    with pytest.raises(ValueError):
        CelestrakClient(httpx.Client()).catalog_numbers([])
