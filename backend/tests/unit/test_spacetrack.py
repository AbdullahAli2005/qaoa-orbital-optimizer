from collections.abc import Callable
from datetime import date

import httpx
import pytest

from core.ingestion.errors import NotConfiguredError
from core.ingestion.http import RetryPolicy
from core.ingestion.spacetrack import SpaceTrackClient
from tests.conftest import Recorder
from tests.unit.test_tle import ISS_L1, ISS_L2, OMM_SOYUZ

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]
THREE_LE = f"0 ISS (ZARYA)\n{ISS_L1}\n{ISS_L2}\n"


def make(client: httpx.Client, **kw: object) -> SpaceTrackClient:
    return SpaceTrackClient(
        "user@example.test", "pw", client, retry=RetryPolicy(max_retries=0), min_interval_s=0, **kw
    )  # type: ignore[arg-type]


@pytest.mark.parametrize(("user", "pw"), [(None, "x"), ("u", None), ("", "")])
def test_requires_credentials(user: str | None, pw: str | None) -> None:
    with pytest.raises(NotConfiguredError):
        SpaceTrackClient(user, pw)


def test_login_query_logout(mock_http: MockHttp) -> None:
    client, rec = mock_http(
        httpx.Response(200, text='""'), httpx.Response(200, text=THREE_LE), httpx.Response(200)
    )
    with make(client) as st:
        result = st.latest_gp([25544, 25544, 48274])
    assert result.n_objects == 1
    login, query, logout = rec.requests
    assert login.method == "POST" and login.url.path == "/ajaxauth/login"
    assert b"identity=user%40example.test" in login.content
    assert (
        query.url.path
        == "/basicspacedata/query/class/gp/NORAD_CAT_ID/25544,48274/orderby/NORAD_CAT_ID/format/3le"
    )
    assert logout.url.path == "/ajaxauth/logout"


def test_failed_login(mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200, json={"Login": "Failed"}))
    with pytest.raises(NotConfiguredError, match="login failed"):
        make(client).latest_gp([25544])


def test_json_and_history_and_on_orbit_paths(mock_http: MockHttp) -> None:
    client, rec = mock_http(
        httpx.Response(200),
        httpx.Response(200, json=[OMM_SOYUZ | {"OBJECT_TYPE": "PAYLOAD"}]),
        httpx.Response(200, text=THREE_LE),
        httpx.Response(200, json=[]),
    )
    st = make(client)
    assert st.latest_gp([100057], "json").n_objects == 1
    st.gp_history(25544, date(2024, 1, 1), date(2024, 2, 1))
    st.on_orbit("DEBRIS", max_epoch_age_days=7)
    paths = [r.url.raw_path.decode() for r in rec.requests[1:]]
    assert (
        paths[1]
        == "/basicspacedata/query/class/gp_history/NORAD_CAT_ID/25544/EPOCH/2024-01-01--2024-02-01/orderby/EPOCH%20asc/format/3le"
    )
    assert (
        paths[2]
        == "/basicspacedata/query/class/gp/DECAY_DATE/null-val/EPOCH/%3Enow-7/OBJECT_TYPE/DEBRIS/orderby/NORAD_CAT_ID/format/json"
    )


def test_throttles_between_requests(mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(200), httpx.Response(200, text=THREE_LE))
    now = [100.0]
    sleeps: list[float] = []
    st = SpaceTrackClient(
        "u",
        "p",
        client,
        retry=RetryPolicy(max_retries=0),
        min_interval_s=2.0,
        clock=lambda: now[0],
        sleep=sleeps.append,
    )
    st.latest_gp([25544])
    assert sleeps == [2.0]
