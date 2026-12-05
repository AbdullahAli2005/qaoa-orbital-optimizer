from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_ok(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url=f"sqlite:///{(tmp_path / 'app.db').as_posix()}",
        data_dir=tmp_path / "data",
        results_dir=tmp_path / "results",
        job_executor="thread",
    )
    with TestClient(create_app(settings)) as client:
        resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["versions"]["qiskit"]


def test_settings_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUROBI_ENABLED", "true")
    monkeypatch.setenv("IBM_QUANTUM_TOKEN", "secret-token")
    monkeypatch.setenv("API_KEY", "k3y")
    s = Settings(_env_file=None)  # type: ignore[call-arg]
    assert s.gurobi_enabled is True
    assert s.ibm_quantum_token is not None
    assert "secret-token" not in repr(s) and "k3y" not in repr(s)
