"""Shared HTTP plumbing: one client factory and a retry-with-backoff request helper.

Every remote client in ``core.ingestion`` accepts an optional ``httpx.Client`` so tests can
inject ``httpx.MockTransport`` and never touch the network.
"""

from __future__ import annotations

import logging
import random
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from core.ingestion.errors import FetchError, RateLimitedError

logger = logging.getLogger(__name__)

USER_AGENT = "qaoa-orbital-optimizer/0.1 (research)"
RETRYABLE_STATUS = frozenset({408, 425, 429, 500, 502, 503, 504})


def build_client(timeout_s: float = 30.0, **kwargs: Any) -> httpx.Client:
    """An ``httpx.Client`` with project defaults (HTTP/1.1, UA header, redirects on).

    HTTP/2 is deliberately not enabled: some providers (CelesTrak) stall on h2 from
    certain networks while HTTP/1.1 works.
    """
    headers = {"User-Agent": USER_AGENT, **kwargs.pop("headers", {})}
    return httpx.Client(
        timeout=httpx.Timeout(timeout_s, connect=min(timeout_s, 15.0)),
        headers=headers,
        follow_redirects=True,
        **kwargs,
    )


@dataclass(frozen=True)
class RetryPolicy:
    """Exponential backoff with full jitter: ``sleep = U(0, min(cap, base * 2**attempt))``."""

    max_retries: int = 4
    backoff_base_s: float = 1.0
    backoff_cap_s: float = 30.0
    retry_on_status: frozenset[int] = RETRYABLE_STATUS

    def delay(self, attempt: int, retry_after: float | None = None) -> float:
        if retry_after is not None:
            return min(retry_after, self.backoff_cap_s)
        return random.uniform(0, min(self.backoff_cap_s, self.backoff_base_s * 2**attempt))


def _retry_after_seconds(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        try:
            dt = parsedate_to_datetime(value)
        except (TypeError, ValueError):
            return None
        return max(0.0, dt.timestamp() - time.time())


def request_with_retry(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    params: Mapping[str, Any] | None = None,
    data: Mapping[str, Any] | None = None,
    policy: RetryPolicy | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> httpx.Response:
    """Send a request, retrying transport errors and retryable status codes.

    Returns the first non-retryable response (which may be a 4xx; callers decide what a
    4xx means for their provider). Raises :class:`FetchError` once retries are exhausted,
    or :class:`RateLimitedError` if the final failure was HTTP 429.
    """
    policy = policy or RetryPolicy()
    last_error: str = "no attempt made"
    last_status: int | None = None
    for attempt in range(policy.max_retries + 1):
        retry_after: float | None = None
        try:
            response = client.request(method, url, params=params, data=data)
        except httpx.TransportError as exc:
            last_error, last_status = f"{type(exc).__name__}: {exc}", None
        else:
            if response.status_code not in policy.retry_on_status:
                return response
            last_error = f"HTTP {response.status_code}"
            last_status = response.status_code
            retry_after = _retry_after_seconds(response)

        if attempt == policy.max_retries:
            break
        delay = policy.delay(attempt, retry_after)
        logger.warning(
            "request to %s failed (%s); retry %d/%d in %.1fs",
            url,
            last_error,
            attempt + 1,
            policy.max_retries,
            delay,
            extra={"url": url, "attempt": attempt + 1, "error": last_error, "delay_s": delay},
        )
        sleep(delay)

    message = f"{method} {url} failed after {policy.max_retries + 1} attempts: {last_error}"
    if last_status == 429:
        raise RateLimitedError(message, url=url, status=last_status)
    raise FetchError(message, url=url, status=last_status)


def raise_for_status(response: httpx.Response, provider: str) -> None:
    """Convert a 4xx/5xx response into :class:`FetchError` with a short body excerpt."""
    if response.is_success:
        return
    excerpt = response.text[:300].strip()
    raise FetchError(
        f"{provider} returned HTTP {response.status_code}: {excerpt}",
        url=str(response.request.url),
        status=response.status_code,
    )
