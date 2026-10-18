from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from itertools import pairwise

import httpx
import pytest

from core.ingestion.errors import FetchError
from core.ingestion.horizons import (
    HorizonsClient,
    datetime_to_jd,
    jd_to_datetime,
    parse_vectors_result,
    resolve_target,
    vectors_from_csv,
)
from core.ingestion.http import RetryPolicy
from tests.conftest import Recorder
from tests.fixtures import HORIZONS_ISS, SNAPSHOTS_DIR

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]

RESULT = """
Target body name: International Space Station (spacecraft) (-125544) {source: iss}
Reference frame : ICRF
            JDUT ,            Calendar Date (UT ),                      X,                      Y,                      Z,                     VX,                     VY,                     VZ,
$$SOE
2461330.500000000, A.D. 2026-Oct-17 00:00:00.0000, -3.732610112981325E+03,  1.966574075217278E+03,  5.327295017356473E+03, -3.939027060764217E+00, -6.557450807844447E+00, -3.384525454195657E-01,
2461330.750000000, A.D. 2026-Oct-17 06:00:00.0000, -4.206699761938174E+01,  5.512681221260737E+03,  3.975103222059714E+03, -5.822952702237078E+00, -2.941383570643360E+00,  4.012521842955184E+00,
$$EOE
"""


def payload(result: str = RESULT, **extra: object) -> httpx.Response:
    return httpx.Response(200, json={"signature": {"version": "1.2"}, "result": result, **extra})


def test_julian_date_round_trip() -> None:
    assert datetime_to_jd(datetime(2000, 1, 1, 12, tzinfo=UTC)) == 2451545.0
    dt = datetime(2026, 10, 17, 6, 0, tzinfo=UTC)
    assert abs((jd_to_datetime(datetime_to_jd(dt)) - dt).total_seconds()) < 1e-3
    with pytest.raises(ValueError):
        datetime_to_jd(datetime(2026, 1, 1))


def test_parse_result() -> None:
    name, frame, vectors = parse_vectors_result(RESULT)
    assert name == "International Space Station (spacecraft) (-125544)"
    assert frame == "ICRF"
    assert len(vectors) == 2
    v = vectors[1]
    assert v.epoch == datetime(2026, 10, 17, 6, 0, tzinfo=UTC)
    assert v.x_km == pytest.approx(-42.06699761938174)
    assert v.vz_km_s == pytest.approx(4.012521842955184)


def test_parse_error_text() -> None:
    text = 'No ephemeris for target "International Space Station" prior to A.D. 1998-NOV-19'
    with pytest.raises(FetchError, match="prior to"):
        parse_vectors_result(text)


def test_resolve_target() -> None:
    assert resolve_target("ISS") == "-125544"
    assert resolve_target("-48") == "-48"


def test_vectors_request(mock_http: MockHttp) -> None:
    client, rec = mock_http(payload())
    start = datetime(2026, 10, 17, tzinfo=UTC)
    result = HorizonsClient(client, retry=RetryPolicy(max_retries=0)).vectors(
        "iss", start, start + timedelta(hours=6), "6h"
    )
    params = rec.requests[0].url.params
    assert params["COMMAND"] == "'-125544'"
    assert params["CENTER"] == "'500@399'"
    assert params["TIME_TYPE"] == "UT"
    assert params["START_TIME"] == "'2026-10-17 00:00:00'"
    assert params["STEP_SIZE"] == "'6h'"
    assert len(result.vectors) == 2
    assert result.frame == "ICRF"


def test_vectors_at_batches_epochs(mock_http: MockHttp) -> None:
    client, rec = mock_http(payload(), payload())
    epochs = [datetime(2026, 10, 17, tzinfo=UTC) + timedelta(minutes=i) for i in range(150)]
    result = HorizonsClient(client, retry=RetryPolicy(max_retries=0)).vectors_at("iss", epochs)
    assert len(rec.requests) == 2
    assert rec.requests[0].url.params["TLIST"].count("'") == 200  # 100 quoted epochs
    assert rec.requests[0].url.params["TLIST_TYPE"] == "JD"
    assert len(result.vectors) == 4


def test_api_error_field(mock_http: MockHttp) -> None:
    client, _ = mock_http(payload("No such record", error="No such record, positive values only"))
    with pytest.raises(FetchError, match="No such record"):
        HorizonsClient(client, retry=RetryPolicy(max_retries=0)).vectors(
            "-999", datetime(2026, 1, 1, tzinfo=UTC), datetime(2026, 1, 2, tzinfo=UTC)
        )


def test_validation() -> None:
    client = HorizonsClient(httpx.Client())
    t = datetime(2026, 1, 1, tzinfo=UTC)
    with pytest.raises(ValueError):
        client.vectors("iss", t, t)
    with pytest.raises(ValueError):
        client.vectors_at("iss", [])


def test_csv_round_trip_with_real_fixture() -> None:
    (csv_path,) = SNAPSHOTS_DIR.glob(f"horizons/*/{HORIZONS_ISS.split('_', 3)[3]}/vectors.csv")
    vectors = vectors_from_csv(csv_path.read_text())
    assert len(vectors) == 73
    for v in vectors:
        r = (v.x_km**2 + v.y_km**2 + v.z_km**2) ** 0.5
        speed = (v.vx_km_s**2 + v.vy_km_s**2 + v.vz_km_s**2) ** 0.5
        assert 6600 < r < 6900  # ISS geocentric radius
        assert 7.5 < speed < 7.8  # ISS orbital speed
    steps = {(b.epoch - a.epoch).total_seconds() for a, b in pairwise(vectors)}
    assert all(abs(s - 600) < 1e-3 for s in steps)
