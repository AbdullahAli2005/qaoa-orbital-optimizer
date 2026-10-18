from collections.abc import Callable

import httpx
import pytest

from core.ingestion.errors import FetchError, RateLimitedError
from core.ingestion.http import (
    USER_AGENT,
    RetryPolicy,
    build_client,
    raise_for_status,
    request_with_retry,
)
from tests.conftest import Recorder

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]
URL = "https://example.test/x"


def test_retries_then_succeeds(mock_http: MockHttp, fast_retry: RetryPolicy) -> None:
    client, rec = mock_http(
        httpx.Response(503), httpx.ConnectError("boom"), httpx.Response(200, text="ok")
    )
    sleeps: list[float] = []
    resp = request_with_retry(client, "GET", URL, policy=fast_retry, sleep=sleeps.append)
    assert resp.text == "ok"
    assert len(rec.requests) == 3
    assert len(sleeps) == 2


def test_gives_up_after_max_retries(mock_http: MockHttp, fast_retry: RetryPolicy) -> None:
    client, rec = mock_http(*[httpx.Response(502)] * 4)
    with pytest.raises(FetchError, match="4 attempts: HTTP 502") as info:
        request_with_retry(client, "GET", URL, policy=fast_retry, sleep=lambda _: None)
    assert info.value.status == 502
    assert len(rec.requests) == 4


def test_final_429_is_rate_limited(mock_http: MockHttp, fast_retry: RetryPolicy) -> None:
    client, _ = mock_http(*[httpx.Response(429)] * 4)
    with pytest.raises(RateLimitedError):
        request_with_retry(client, "GET", URL, policy=fast_retry, sleep=lambda _: None)


def test_honors_retry_after(mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(429, headers={"Retry-After": "7"}), httpx.Response(200))
    sleeps: list[float] = []
    request_with_retry(client, "GET", URL, policy=RetryPolicy(max_retries=1), sleep=sleeps.append)
    assert sleeps == [7.0]


def test_retry_after_is_capped(mock_http: MockHttp) -> None:
    client, _ = mock_http(httpx.Response(503, headers={"Retry-After": "3600"}), httpx.Response(200))
    sleeps: list[float] = []
    policy = RetryPolicy(max_retries=1, backoff_cap_s=5)
    request_with_retry(client, "GET", URL, policy=policy, sleep=sleeps.append)
    assert sleeps == [5]


def test_client_errors_are_not_retried(mock_http: MockHttp, fast_retry: RetryPolicy) -> None:
    client, rec = mock_http(httpx.Response(404, text="nope"))
    resp = request_with_retry(client, "GET", URL, policy=fast_retry)
    assert resp.status_code == 404
    assert len(rec.requests) == 1
    with pytest.raises(FetchError, match="HTTP 404: nope"):
        raise_for_status(resp, "Example")


@pytest.mark.parametrize("attempt", range(6))
def test_backoff_delay_bounds(attempt: int) -> None:
    policy = RetryPolicy(backoff_base_s=1.0, backoff_cap_s=8.0)
    for _ in range(50):
        assert 0.0 <= policy.delay(attempt) <= min(8.0, 2**attempt)


def test_build_client_sets_user_agent() -> None:
    with build_client(5) as client:
        assert client.headers["User-Agent"] == USER_AGENT
        assert client.follow_redirects
