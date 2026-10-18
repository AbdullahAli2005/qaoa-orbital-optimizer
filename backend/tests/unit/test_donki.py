from collections.abc import Callable
from datetime import UTC, date, datetime

import httpx
import pytest

from core.ingestion.errors import FetchError
from core.ingestion.http import RetryPolicy
from core.ingestion.nasa_open import DonkiClient, parse_flares, parse_storms
from tests.conftest import Recorder

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]

# Shaped like DONKI's documented GST/FLR responses; values are illustrative.
GST = [
    {
        "gstID": "2024-05-10T15:00:00-GST-001",
        "startTime": "2024-05-10T15:00Z",
        "allKpIndex": [
            {"observedTime": "2024-05-10T18:00Z", "kpIndex": 8.0, "source": "NOAA"},
            {"observedTime": "2024-05-10T21:00Z", "kpIndex": 9.0, "source": "NOAA"},
        ],
        "linkedEvents": None,
    },
    {"gstID": "2024-05-20T00:00:00-GST-001", "startTime": "2024-05-20T00:00Z", "allKpIndex": []},
]
FLR = [
    {
        "flrID": "2024-05-14T16:46:00-FLR-001",
        "beginTime": "2024-05-14T16:46Z",
        "peakTime": "2024-05-14T16:51Z",
        "endTime": None,
        "classType": "X8.7",
    },
]


def client_for(mock_http: MockHttp, *responses: httpx.Response) -> tuple[DonkiClient, Recorder]:
    client, rec = mock_http(*responses)
    return DonkiClient("secret-key", client, retry=RetryPolicy(max_retries=0)), rec


def test_storms(mock_http: MockHttp) -> None:
    donki, rec = client_for(mock_http, httpx.Response(200, json=GST))
    storms = donki.storms(date(2024, 5, 1), date(2024, 5, 31))
    assert rec.requests[0].url.path == "/DONKI/GST"
    assert rec.requests[0].url.params["startDate"] == "2024-05-01"
    assert storms[0].start_time == datetime(2024, 5, 10, 15, 0, tzinfo=UTC)
    assert storms[0].max_kp == 9.0
    assert storms[0].noaa_g_scale == 5
    assert storms[1].max_kp == 0.0 and storms[1].noaa_g_scale == 0


def test_api_key_is_sent_but_never_stored(mock_http: MockHttp) -> None:
    donki, rec = client_for(mock_http, httpx.Response(200, json=GST))
    result = donki.events("GST", date(2024, 5, 1), date(2024, 5, 31))
    assert rec.requests[0].url.params["api_key"] == "secret-key"
    assert "api_key" not in result.params
    assert b"secret-key" not in result.content


def test_flares() -> None:
    (flare,) = parse_flares(FLR)
    assert flare.class_type == "X8.7"
    assert flare.end_time is None


def test_empty_body_means_no_events(mock_http: MockHttp) -> None:
    donki, _ = client_for(mock_http, httpx.Response(200, text=""))
    assert donki.events("CME", date(2024, 1, 1), date(2024, 1, 2)).records == []


@pytest.mark.parametrize("body", ["<html>oops", '{"error": "x"}'])
def test_bad_payloads(mock_http: MockHttp, body: str) -> None:
    donki, _ = client_for(mock_http, httpx.Response(200, text=body))
    with pytest.raises(FetchError):
        donki.events("GST", date(2024, 1, 1), date(2024, 1, 2))


def test_validation() -> None:
    donki = DonkiClient(client=httpx.Client())
    with pytest.raises(ValueError):
        donki.events("XYZ", date(2024, 1, 1), date(2024, 1, 2))  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        donki.events("GST", date(2024, 1, 2), date(2024, 1, 1))


def test_parse_storms_round_trip() -> None:
    assert [s.gst_id for s in parse_storms(GST)] == [g["gstID"] for g in GST]
