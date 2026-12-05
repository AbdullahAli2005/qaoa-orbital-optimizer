"""API test fixtures: an app on a temporary SQLite DB with the offline snapshots (B-12)."""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.fixtures import KERNELS_DIR, SNAPSHOTS_DIR

TERMINAL = {"succeeded", "failed", "timeout", "cancelled", "completed"}


def make_settings(root: Path, **overrides: Any) -> Settings:
    data = root / "data"
    if not (data / "snapshots").exists():
        shutil.copytree(SNAPSHOTS_DIR, data / "snapshots")
        shutil.copytree(KERNELS_DIR, data / "kernels")
    values: dict[str, Any] = {
        "database_url": f"sqlite:///{(root / 'app.db').as_posix()}",
        "data_dir": data,
        "results_dir": root / "results",
        "job_executor": "thread",
        "max_concurrent_runs": 2,
        "log_level": "WARNING",
        "gurobi_enabled": False,
        "api_key": None,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)  # type: ignore[call-arg]


@pytest.fixture(scope="module")
def api_root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("api")


@pytest.fixture(scope="module")
def client(api_root: Path) -> Iterator[TestClient]:
    with TestClient(create_app(make_settings(api_root))) as c:
        yield c


def wait_for(
    client: TestClient,
    url: str,
    timeout_s: float = 120.0,
    done: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """Poll ``url`` until its ``status`` is terminal (or ``done(body)``)."""
    deadline = time.monotonic() + timeout_s
    while True:
        body: dict[str, Any] = client.get(url).json()
        if (done or (lambda b: b.get("status") in TERMINAL))(body):
            return body
        if time.monotonic() > deadline:
            raise AssertionError(f"timed out waiting for {url}: {body}")
        time.sleep(0.05)


@pytest.fixture(scope="module")
def synthetic_instance(client: TestClient) -> dict[str, Any]:
    resp = client.post(
        "/api/v1/instances",
        json={
            "spec": {
                "source": "synthetic",
                "kind": "vertex_cover",
                "n": 6,
                "seed": 1,
                "params": {"p": 0.5},
            }
        },
    )
    assert resp.status_code in (200, 201), resp.text
    body: dict[str, Any] = resp.json()
    return body
