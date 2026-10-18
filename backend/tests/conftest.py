from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

import httpx
import pytest

from core.ingestion.cache import SnapshotStore
from core.ingestion.http import RetryPolicy
from tests.fixtures import SNAPSHOTS_DIR

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture
def fixture_store() -> SnapshotStore:
    """The committed offline snapshots. Treat as read-only."""
    return SnapshotStore(SNAPSHOTS_DIR)


@pytest.fixture
def store(tmp_path_factory: pytest.TempPathFactory) -> SnapshotStore:
    return SnapshotStore(tmp_path_factory.mktemp("snapshots"))


@pytest.fixture
def no_retry() -> RetryPolicy:
    return RetryPolicy(max_retries=0)


@pytest.fixture
def fast_retry() -> RetryPolicy:
    return RetryPolicy(max_retries=3, backoff_base_s=0.0, backoff_cap_s=0.0)


class Recorder:
    """An httpx.MockTransport that replays responses in order and records requests."""

    def __init__(self, responses: Sequence[httpx.Response | Exception | Handler]):
        self._responses = list(responses)
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if not self._responses:
            raise AssertionError(f"unexpected request: {request.method} {request.url}")
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        if callable(item) and not isinstance(item, httpx.Response):
            return item(request)
        return item

    def client(self) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(self))


@pytest.fixture
def mock_http() -> Iterator[Callable[..., tuple[httpx.Client, Recorder]]]:
    clients: list[httpx.Client] = []

    def make(*responses: httpx.Response | Exception | Handler) -> tuple[httpx.Client, Recorder]:
        recorder = Recorder(responses)
        client = recorder.client()
        clients.append(client)
        return client, recorder

    yield make
    for c in clients:
        c.close()
