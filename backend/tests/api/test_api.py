"""End-to-end API tests through FastAPI's TestClient (B-12).

One module-scoped app (temp SQLite, offline snapshots, thread executor) serves every test,
so later tests may see rows created by earlier ones; assertions avoid depending on totals.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.main import create_app
from tests.api.conftest import make_settings, wait_for
from tests.fixtures import STARLINK_SAMPLE, STATIONS, STATIONS_TLE

API = "/api/v1"
PROBLEM_JSON = "application/problem+json"

TINY_BENCHMARK: dict[str, Any] = {
    "name": "api-tiny",
    "seeds": [0],
    "instances": [
        {
            "kind": "synthetic",
            "problem": "vertex_cover",
            "family": "erdos_renyi",
            "sizes": [5],
            "seeds": [0],
            "params": {"p": 0.5},
        }
    ],
    "solvers": [
        {"name": "greedy", "seeds": [0]},
        {"name": "qaoa", "config": {"p": 1, "maxiter": 10, "compute_metrics": False}},
    ],
    "options": {"workers": 0, "timeout_s": 60},
}


def run_and_wait(
    client: TestClient,
    instance_id: str,
    solver: str,
    config: dict[str, Any] | None = None,
    seed: int = 0,
) -> dict[str, Any]:
    resp = client.post(
        f"{API}/runs",
        json={"instance_id": instance_id, "solver": solver, "config": config or {}, "seed": seed},
    )
    assert resp.status_code == 202, resp.text
    return wait_for(client, f"{API}/runs/{resp.json()['id']}")


# --------------------------------------------------------------------------- meta


def test_health(client: TestClient) -> None:
    resp = client.get(f"{API}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["database"] == "ok"
    assert body["job_executor"] == "thread"
    assert body["versions"]["qiskit"]
    assert resp.headers["X-Request-ID"]


def test_request_id_is_echoed(client: TestClient) -> None:
    resp = client.get(f"{API}/health", headers={"X-Request-ID": "abc123"})
    assert resp.headers["X-Request-ID"] == "abc123"


def test_solver_catalog(client: TestClient) -> None:
    solvers = {s["name"]: s for s in client.get(f"{API}/meta/solvers").json()}
    assert {"qaoa", "cpsat", "greedy", "simulated_annealing"} <= set(solvers)
    assert solvers["qaoa"]["config_schema"]["properties"]["p"]
    assert solvers["gurobi"]["available"] is False


def test_cors_allows_configured_origin(client: TestClient) -> None:
    resp = client.options(
        f"{API}/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"


# --------------------------------------------------------------------------- errors


def test_not_found_is_problem_json(client: TestClient) -> None:
    resp = client.get(f"{API}/runs/nope")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith(PROBLEM_JSON)
    body = resp.json()
    assert body["status"] == 404 and body["type"].endswith("not-found") and "nope" in body["detail"]


def test_validation_error_lists_fields(client: TestClient) -> None:
    resp = client.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 1}})
    assert resp.status_code == 422
    assert resp.headers["content-type"].startswith(PROBLEM_JSON)
    assert resp.json()["errors"]


def test_unknown_route_is_problem_json(client: TestClient) -> None:
    resp = client.get(f"{API}/does-not-exist")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith(PROBLEM_JSON)


def test_payload_too_large(api_root: Path) -> None:
    settings = make_settings(api_root / "big", max_request_bytes=1024)
    with TestClient(create_app(settings)) as c:
        resp = c.post(
            f"{API}/instances", content=b"x" * 5000, headers={"content-type": "application/json"}
        )
    assert resp.status_code == 413
    assert resp.headers["content-type"].startswith(PROBLEM_JSON)


def test_api_key_guards_writes(api_root: Path) -> None:
    settings = make_settings(api_root / "keyed", api_key="s3cret")
    spec = {"spec": {"source": "synthetic", "n": 4}, "compute_optimum": False}
    with TestClient(create_app(settings)) as c:
        assert c.get(f"{API}/health").status_code == 200  # reads stay open
        assert c.post(f"{API}/instances", json=spec).status_code == 401
        bad = c.post(f"{API}/instances", json=spec, headers={"X-API-Key": "wrong"})
        assert bad.status_code == 401
        ok = c.post(f"{API}/instances", json=spec, headers={"X-API-Key": "s3cret"})
        assert ok.status_code == 201


# --------------------------------------------------------------------------- data


def test_snapshots_list_and_detail(client: TestClient) -> None:
    ids = {s["id"] for s in client.get(f"{API}/data/snapshots").json()}
    assert {STATIONS, STARLINK_SAMPLE} <= ids
    only = client.get(f"{API}/data/snapshots", params={"source": "horizons"}).json()
    assert only and all(s["source"] == "horizons" for s in only)
    detail = client.get(f"{API}/data/snapshots/{STATIONS}").json()
    assert detail["n_objects"] == 21 and detail["manifest"]["files"][0]["sha256"]
    assert sum(detail["object_types"].values()) == 21


def test_snapshot_objects_paginated(client: TestClient) -> None:
    page = client.get(f"{API}/data/objects/{STARLINK_SAMPLE}", params={"limit": 10}).json()
    assert page["total"] == 120 and len(page["items"]) == 10
    nxt = client.get(
        f"{API}/data/objects/{STARLINK_SAMPLE}", params={"limit": 10, "offset": 10}
    ).json()
    assert {o["norad_id"] for o in page["items"]}.isdisjoint(o["norad_id"] for o in nxt["items"])
    iss = client.get(f"{API}/data/objects/{STATIONS}", params={"name": "ISS"}).json()
    assert any(o["norad_id"] == 25544 for o in iss["items"])


def test_missing_snapshot_404(client: TestClient) -> None:
    assert client.get(f"{API}/data/snapshots/snap_nope").status_code == 404
    assert client.get(f"{API}/data/objects/snap_nope").status_code == 404


def test_fetch_rejects_bad_request(client: TestClient) -> None:
    resp = client.post(f"{API}/data/snapshots", json={"source": "celestrak"})
    assert resp.status_code == 422


# --------------------------------------------------------------------------- orbits


def test_propagate(client: TestClient) -> None:
    resp = client.post(
        f"{API}/orbits/propagate",
        json={
            "snapshot_id": STATIONS_TLE,
            "norad_ids": [25544],
            "hours": 1,
            "step_s": 600,
            "frame": "geodetic",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["times"]) == 7
    track = body["objects"][0]
    assert track["norad_id"] == 25544 and track["line1"].startswith("1 25544")
    lat, _lon, alt = track["positions"][0]
    assert abs(lat) <= 52 and 350 < alt < 450


def test_conjunctions(client: TestClient) -> None:
    resp = client.post(
        f"{API}/orbits/conjunctions",
        json={"snapshot_id": STARLINK_SAMPLE, "hours": 2, "threshold_km": 50},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["snapshot_id"] == STARLINK_SAMPLE and "n_objects" in str(body["stats"])


def test_windows(client: TestClient) -> None:
    resp = client.post(
        f"{API}/orbits/windows",
        json={"snapshot_id": STATIONS, "norad_id": 25544, "hours": 6, "step_s": 60},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert 0.3 < body["sunlit_fraction"] < 0.9
    assert body["lighting"] and body["passes"]


# --------------------------------------------------------------------------- instances


def test_instance_created_with_optimum(synthetic_instance: dict[str, Any]) -> None:
    inst = synthetic_instance
    assert inst["source"] == "synthetic" and inst["n_qubits"] == 6
    assert inst["optimum"]["proven_optimal"] is True
    assert inst["graph"]["nodes"] and inst["summary"]


def test_instance_dedupe(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    again = client.post(
        f"{API}/instances",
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
    assert again.status_code == 200 and again.json()["id"] == synthetic_instance["id"]


def test_instance_list_filters(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    page = client.get(f"{API}/instances", params={"kind": "vertex_cover", "max_qubits": 6}).json()
    assert synthetic_instance["id"] in {i["id"] for i in page["items"]}
    none = client.get(f"{API}/instances", params={"min_qubits": 150}).json()
    assert synthetic_instance["id"] not in {i["id"] for i in none["items"]}


def test_qubo_export(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    qubo = client.get(f"{API}/instances/{synthetic_instance['id']}/qubo").json()
    assert qubo["n_qubits"] == 6 and len(qubo["linear"]) == 6
    assert qubo["quadratic"] and qubo["ising_terms"]


def test_p1_and_p2_instances(client: TestClient) -> None:
    p1 = client.post(
        f"{API}/instances",
        json={
            "spec": {
                "source": "real",
                "snapshot_id": STARLINK_SAMPLE,
                "window_hours": 6,
                "screening_km": 50,
                "target_qubits": 8,
            }
        },
    )
    assert p1.status_code in (200, 201), p1.text
    assert p1.json()["source"] == "real" and p1.json()["snapshot_id"] == STARLINK_SAMPLE
    p2 = client.post(f"{API}/instances", json={"spec": {"source": "docking", "vehicles": 2}})
    assert p2.status_code in (200, 201), p2.text
    assert p2.json()["kind"] == "max_independent_set"


def test_upload_roundtrip_and_delete(client: TestClient) -> None:
    created = client.post(
        f"{API}/instances",
        json={"spec": {"source": "synthetic", "n": 5, "seed": 42}, "compute_optimum": False},
    ).json()
    doc = client.get(f"{API}/instances/{created['id']}").json()
    assert doc["optimum"] is None
    opt = client.post(f"{API}/instances/{created['id']}/optimum")
    assert opt.status_code == 200 and opt.json()["proven_optimal"]
    assert client.delete(f"{API}/instances/{created['id']}").status_code == 204
    assert client.get(f"{API}/instances/{created['id']}").status_code == 404
    bad = client.post(f"{API}/instances", json={"spec": {"source": "upload", "instance": {}}})
    assert bad.status_code == 422


def test_penalty_multiplier(client: TestClient) -> None:
    base = {"source": "synthetic", "n": 5, "seed": 3}
    a = client.post(f"{API}/instances", json={"spec": base, "compute_optimum": False}).json()
    b = client.post(
        f"{API}/instances", json={"spec": base, "penalty_multiplier": 5, "compute_optimum": False}
    ).json()
    assert b["id"] != a["id"] and b["penalty"] > a["penalty"]


# --------------------------------------------------------------------------- runs


@pytest.mark.parametrize("solver", ["greedy", "cpsat", "simulated_annealing"])
def test_classical_run(client: TestClient, synthetic_instance: dict[str, Any], solver: str) -> None:
    run = run_and_wait(client, synthetic_instance["id"], solver)
    assert run["status"] == "succeeded", run["error"]
    assert run["feasible"] is True and run["approx_ratio"] is not None
    assert run["solver"] == solver and run["finished_at"]


def test_qaoa_run_trace_distribution(
    client: TestClient, synthetic_instance: dict[str, Any]
) -> None:
    run = run_and_wait(client, synthetic_instance["id"], "qaoa", {"p": 1, "maxiter": 15})
    assert run["status"] == "succeeded", run["error"]
    assert run["success_prob"] is not None and 0 <= run["success_prob"] <= 1
    assert "track_bitstrings" not in run["config"]
    trace = client.get(f"{API}/runs/{run['id']}/trace").json()
    assert trace["kind"] == "energy" and len(trace["points"]) >= 5
    dist = client.get(f"{API}/runs/{run['id']}/distribution", params={"top_k": 5}).json()
    assert 1 <= len(dist["entries"]) <= 5
    probs = [e["probability"] for e in dist["entries"]]
    assert probs == sorted(probs, reverse=True) and dist["total_probability"] <= 1 + 1e-9
    assert any(e["optimal"] is not None for e in dist["entries"])


def test_run_listing(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    page = client.get(
        f"{API}/runs", params={"instance_id": synthetic_instance["id"], "status": "succeeded"}
    ).json()
    assert page["total"] >= 1
    assert all(r["status"] == "succeeded" for r in page["items"])
    greedy = client.get(f"{API}/runs", params={"solver": "greedy"}).json()
    assert all(r["solver"] == "greedy" for r in greedy["items"])


def test_run_validation(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    iid = synthetic_instance["id"]
    unknown = client.post(f"{API}/runs", json={"instance_id": iid, "solver": "nope"})
    assert unknown.status_code == 422
    bad_cfg = client.post(
        f"{API}/runs", json={"instance_id": iid, "solver": "qaoa", "config": {"p": -1}}
    )
    assert bad_cfg.status_code == 422
    gurobi = client.post(f"{API}/runs", json={"instance_id": iid, "solver": "gurobi"})
    assert gurobi.status_code == 503
    missing = client.post(f"{API}/runs", json={"instance_id": "inst_nope", "solver": "greedy"})
    assert missing.status_code == 404


def test_qubit_limit(client: TestClient) -> None:
    big = client.post(
        f"{API}/instances",
        json={"spec": {"source": "synthetic", "n": 40, "seed": 0}, "compute_optimum": False},
    ).json()
    resp = client.post(f"{API}/runs", json={"instance_id": big["id"], "solver": "qaoa"})
    assert resp.status_code == 422 and "qubits" in resp.json()["detail"]


def test_cancel_queued_run(api_root: Path, synthetic_instance: dict[str, Any]) -> None:
    settings = make_settings(api_root / "cancel", max_concurrent_runs=1)
    with TestClient(create_app(settings)) as c:
        inst = c.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 10}}).json()
        slow = {"p": 3, "maxiter": 400}
        first = c.post(
            f"{API}/runs", json={"instance_id": inst["id"], "solver": "qaoa", "config": slow}
        ).json()
        second = c.post(f"{API}/runs", json={"instance_id": inst["id"], "solver": "greedy"}).json()
        resp = c.post(f"{API}/runs/{second['id']}/cancel")
        assert resp.status_code == 200
        done = wait_for(c, f"{API}/runs/{second['id']}")
        assert done["status"] == "cancelled"
        c.post(f"{API}/runs/{first['id']}/cancel")
        wait_for(c, f"{API}/runs/{first['id']}")
        again = c.post(f"{API}/runs/{second['id']}/cancel")
        assert again.status_code == 409
        dist = c.get(f"{API}/runs/{second['id']}/distribution")
        assert dist.status_code == 409


def test_delete_instance_with_active_run_conflicts(api_root: Path) -> None:
    settings = make_settings(api_root / "busy", max_concurrent_runs=1)
    with TestClient(create_app(settings)) as c:
        inst = c.post(f"{API}/instances", json={"spec": {"source": "synthetic", "n": 10}}).json()
        run = c.post(
            f"{API}/runs",
            json={"instance_id": inst["id"], "solver": "qaoa", "config": {"p": 3, "maxiter": 400}},
        ).json()
        assert c.delete(f"{API}/instances/{inst['id']}").status_code == 409
        c.post(f"{API}/runs/{run['id']}/cancel")
        wait_for(c, f"{API}/runs/{run['id']}")
        assert c.delete(f"{API}/instances/{inst['id']}").status_code == 204
        assert c.get(f"{API}/runs/{run['id']}").status_code == 404


# --------------------------------------------------------------------------- websockets


def test_run_websocket_stream(client: TestClient, synthetic_instance: dict[str, Any]) -> None:
    run = client.post(
        f"{API}/runs",
        json={
            "instance_id": synthetic_instance["id"],
            "solver": "qaoa",
            "config": {"p": 2, "maxiter": 60},
            "seed": 7,
        },
    ).json()
    messages = []
    with client.websocket_connect(f"/ws/runs/{run['id']}") as ws:
        while True:
            msg = ws.receive_json()
            messages.append(msg)
            if msg["type"] == "done":
                break
    kinds = [m["type"] for m in messages]
    assert kinds[0] == "status" and kinds[-1] == "done"
    assert messages[-1]["status"] == "succeeded"
    assert messages[-1]["result"]["objective"] is not None
    # A finished run replays its final state to late subscribers.
    with client.websocket_connect(f"/ws/runs/{run['id']}") as ws:
        replay = []
        while True:
            msg = ws.receive_json()
            replay.append(msg)
            if msg["type"] == "done":
                break
    assert replay[-1]["status"] == "succeeded"


def test_websocket_unknown_id_closes(client: TestClient) -> None:
    with client.websocket_connect("/ws/runs/nope") as ws, pytest.raises(WebSocketDisconnect) as exc:
        ws.receive_json()
    assert exc.value.code == 4404


# --------------------------------------------------------------------------- benchmarks


def test_benchmark_lifecycle(client: TestClient) -> None:
    resp = client.post(f"{API}/benchmarks", json={"config": TINY_BENCHMARK})
    assert resp.status_code == 202, resp.text
    bench_id = resp.json()["id"]
    with client.websocket_connect(f"/ws/benchmarks/{bench_id}") as ws:
        while ws.receive_json()["type"] != "done":
            pass
    body = wait_for(client, f"{API}/benchmarks/{bench_id}")
    assert body["status"] == "completed", body["error"]
    assert body["n_tasks"] == 2 and body["n_completed"] == 2 and body["progress"] == 1.0
    assert body["manifest"]["status"] == "complete"

    results = client.get(f"{API}/benchmarks/{bench_id}/results").json()
    assert results["n_runs"] == 2 and results["groups"]
    by_solver = client.get(
        f"{API}/benchmarks/{bench_id}/results", params={"group_by": ["solver", "n_qubits"]}
    ).json()
    assert {g["solver"] for g in by_solver["groups"]} == {"greedy", "qaoa"}
    bad_group = client.get(f"{API}/benchmarks/{bench_id}/results", params={"group_by": ["nope"]})
    assert bad_group.status_code == 422
    csv = client.get(f"{API}/benchmarks/{bench_id}/export", params={"format": "csv"})
    assert csv.status_code == 200 and csv.headers["content-type"].startswith("text/csv")
    assert "attachment" in csv.headers["content-disposition"]
    assert len(csv.text.strip().splitlines()) == 3
    js = client.get(f"{API}/benchmarks/{bench_id}/export", params={"format": "json"}).json()
    assert len(js) == 2

    runs = client.get(f"{API}/runs", params={"benchmark_id": bench_id}).json()
    assert runs["total"] == 2 and {r["solver"] for r in runs["items"]} == {"greedy", "qaoa"}
    listed = client.get(f"{API}/benchmarks", params={"status": "completed"}).json()
    assert bench_id in {b["id"] for b in listed["items"]}
    assert client.post(f"{API}/benchmarks/{bench_id}/cancel").status_code == 409


def test_benchmark_yaml_and_invalid(client: TestClient) -> None:
    bad = client.post(f"{API}/benchmarks", json={"config_yaml": "name: x\nsolvers: []\n"})
    assert bad.status_code == 422
    both = client.post(f"{API}/benchmarks", json={"config_yaml": "a: 1", "config": {"a": 1}})
    assert both.status_code == 422


def test_benchmark_cancel(api_root: Path) -> None:
    config = {
        **TINY_BENCHMARK,
        "name": "api-cancel",
        "instances": [{**TINY_BENCHMARK["instances"][0], "sizes": [8, 9, 10], "seeds": [0, 1, 2]}],
        "solvers": [{"name": "qaoa", "config": {"p": 3, "maxiter": 300}}],
    }
    with TestClient(create_app(make_settings(api_root / "bcancel"))) as c:
        bench_id = c.post(f"{API}/benchmarks", json={"config": config}).json()["id"]
        wait_for(c, f"{API}/benchmarks/{bench_id}", done=lambda b: b["status"] == "running")
        assert c.post(f"{API}/benchmarks/{bench_id}/cancel").status_code == 200
        body = wait_for(c, f"{API}/benchmarks/{bench_id}")
        assert body["status"] == "cancelled"
        assert body["n_completed"] < body["n_tasks"]


def test_orphans_recovered_on_restart(api_root: Path) -> None:
    from app.db.models import Run
    from app.db.session import make_engine, make_session_factory, session_scope

    root = api_root / "restart"
    settings = make_settings(root)
    with TestClient(create_app(settings)) as c:
        inst = c.post(
            f"{API}/instances",
            json={"spec": {"source": "synthetic", "n": 4}, "compute_optimum": False},
        ).json()
        run = run_and_wait(c, inst["id"], "greedy")
    engine = make_engine(settings.database_url)
    with session_scope(make_session_factory(engine)) as s:
        row = s.get(Run, run["id"])
        assert row is not None
        row.status = "running"
    engine.dispose()
    with TestClient(create_app(settings)) as c:
        body = c.get(f"{API}/runs/{run['id']}").json()
    assert body["status"] == "failed" and "restart" in body["error"]
