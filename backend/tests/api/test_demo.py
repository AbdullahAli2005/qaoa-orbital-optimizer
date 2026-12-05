"""Read-only demo deployment (R-04): write lock, SPA serving, seeding from stored results."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import REPO_ROOT
from app.main import create_app
from tests.api.conftest import make_settings
from tests.fixtures import SNAPSHOTS_DIR

API = "/api/v1"


def test_read_only_refuses_writes(api_root: Path) -> None:
    settings = make_settings(api_root / "ro", read_only=True)
    with TestClient(create_app(settings)) as c:
        health = c.get(f"{API}/health").json()
        assert health["read_only"] is True
        assert c.get(f"{API}/instances").status_code == 200  # reads work
        resp = c.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 4}})
        assert resp.status_code == 403
        assert resp.headers["content-type"].startswith("application/problem+json")
        assert "read-only" in resp.json()["detail"]
        assert c.post(f"{API}/runs/x/cancel").status_code == 403


def test_spa_is_served_with_deep_link_fallback(api_root: Path, tmp_path: Path) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>spa</title>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    with TestClient(create_app(make_settings(api_root / "spa", static_dir=dist))) as c:
        assert "spa" in c.get("/").text
        deep = c.get("/instances/inst_abc")
        assert deep.status_code == 200 and "spa" in deep.text
        js = c.get("/assets/app.js")
        assert js.status_code == 200 and "javascript" in js.headers["content-type"]
        assert c.get(f"{API}/health").status_code == 200
        missing = c.get(f"{API}/nope")
        assert missing.status_code == 404
        assert missing.headers["content-type"].startswith("application/problem+json")


def test_spa_requires_built_frontend(api_root: Path, tmp_path: Path) -> None:
    with pytest.raises(RuntimeError, match=r"index.html"):
        create_app(make_settings(api_root / "nospa", static_dir=tmp_path))


def test_import_stored_results_for_demo(api_root: Path, tmp_path: Path) -> None:
    from core.benchmark import ExperimentConfig, run_benchmark

    config = ExperimentConfig.model_validate(
        {
            "name": "demo-import",
            "seeds": [0],
            "instances": [
                {
                    "kind": "synthetic",
                    "problem": "vertex_cover",
                    "family": "erdos_renyi",
                    "sizes": [5],
                    "seeds": [0, 1],
                    "params": {"p": 0.5},
                }
            ],
            "solvers": [{"name": "greedy"}, {"name": "qaoa", "config": {"p": 1, "maxiter": 10}}],
            "options": {"workers": 0},
        }
    )
    outcome = run_benchmark(
        config,
        "name: demo-import\n",
        results_root=tmp_path,
        base_dir=REPO_ROOT,
        default_snapshots=SNAPSHOTS_DIR,
    )
    (outcome.store.dir / "config.yaml").write_text(
        __import__("yaml").safe_dump(config.model_dump(mode="json")), encoding="utf-8"
    )
    with TestClient(create_app(make_settings(api_root / "seed"))) as c:
        ctx = c.app.state.ctx  # type: ignore[attr-defined]
        row = ctx.benchmarks.import_store(outcome.store.dir)
        again = ctx.benchmarks.import_store(outcome.store.dir)  # idempotent
        assert row.id == again.id and row.status == "completed" and row.n_completed == 4
        runs = c.get(f"{API}/runs", params={"benchmark_id": row.id}).json()
        assert runs["total"] == 4
        inst_id = runs["items"][0]["instance_id"]
        detail = c.get(f"{API}/instances/{inst_id}").json()
        assert detail["optimum"] is not None
        results = c.get(f"{API}/benchmarks/{row.id}/results").json()
        assert results["n_runs"] == 4
