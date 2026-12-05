"""Process-pool execution, migration drift and the OpenAPI contract (B-08, B-02, B-12)."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from tests.api.conftest import make_settings, wait_for

API = "/api/v1"
SNAPSHOT = Path(__file__).resolve().parents[1] / "snapshots" / "openapi.json"


@pytest.mark.slow
def test_process_mode_runs_and_kills_on_cancel(api_root: Path) -> None:
    settings = make_settings(api_root / "proc", job_executor="process", max_concurrent_runs=2)
    with TestClient(create_app(settings)) as c:
        inst = c.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 12}}).json()
        ok = c.post(
            f"{API}/runs",
            json={"instance_id": inst["id"], "solver": "qaoa", "config": {"p": 1, "maxiter": 20}},
        ).json()
        slow = c.post(
            f"{API}/runs",
            json={
                "instance_id": inst["id"],
                "solver": "qaoa",
                "config": {"p": 4, "maxiter": 100000},
            },
        ).json()
        done = wait_for(c, f"{API}/runs/{ok['id']}", timeout_s=180)
        assert done["status"] == "succeeded", done["error"]
        assert len(c.get(f"{API}/runs/{ok['id']}/trace").json()["points"]) > 0
        wait_for(c, f"{API}/runs/{slow['id']}", done=lambda b: b["status"] == "running")
        t0 = time.monotonic()
        assert c.post(f"{API}/runs/{slow['id']}/cancel").status_code == 200
        cancelled = wait_for(c, f"{API}/runs/{slow['id']}", timeout_s=30)
        assert cancelled["status"] == "cancelled"
        assert time.monotonic() - t0 < 30  # the worker was killed, not waited for
        assert c.get(f"{API}/health").json()["active_runs"] == 0


@pytest.mark.slow
def test_process_mode_timeout(api_root: Path) -> None:
    settings = make_settings(api_root / "proc-timeout", job_executor="process", run_timeout_s=3)
    with TestClient(create_app(settings)) as c:
        inst = c.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 12}}).json()
        run = c.post(
            f"{API}/runs",
            json={
                "instance_id": inst["id"],
                "solver": "qaoa",
                "config": {"p": 4, "maxiter": 100000},
            },
        ).json()
        body = wait_for(c, f"{API}/runs/{run['id']}", timeout_s=120)
        assert body["status"] == "timeout" and "3 s" in body["error"]


def test_migrations_match_models(tmp_path: Path) -> None:
    from alembic.autogenerate import compare_metadata
    from alembic.migration import MigrationContext

    from app.db.models import Base
    from app.db.session import make_engine, migrate

    url = f"sqlite:///{(tmp_path / 'm.db').as_posix()}"
    migrate(url)
    engine = make_engine(url)
    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)
    engine.dispose()
    assert (
        diff == []
    ), f"models and migrations disagree; run `alembic revision --autogenerate`: {diff}"


def test_openapi_snapshot(api_root: Path) -> None:
    """The committed OpenAPI document is the frontend's contract (regenerate with
    ``UPDATE_SNAPSHOTS=1 pytest tests/api/test_process_and_schema.py``)."""
    spec = create_app(make_settings(api_root / "openapi")).openapi()
    text = json.dumps(spec, indent=2, sort_keys=True) + "\n"
    if os.environ.get("UPDATE_SNAPSHOTS") == "1" or not SNAPSHOT.exists():
        SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
        SNAPSHOT.write_text(text, encoding="utf-8")
    assert (
        json.loads(SNAPSHOT.read_text(encoding="utf-8")) == spec
    ), "OpenAPI changed; review and regenerate with UPDATE_SNAPSHOTS=1"
    paths = set(spec["paths"])
    assert {
        "/api/v1/runs",
        "/api/v1/runs/{run_id}/distribution",
        "/api/v1/benchmarks/{benchmark_id}/export",
        "/api/v1/instances/{instance_id}/qubo",
        "/api/v1/orbits/windows",
        "/api/v1/data/objects/{snapshot_id}",
    } <= paths
