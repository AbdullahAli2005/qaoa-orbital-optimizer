import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app


def test_health_ok() -> None:
    client = TestClient(create_app())
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["versions"]["qiskit"]


def test_settings_read_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GUROBI_ENABLED", "true")
    monkeypatch.setenv("IBM_QUANTUM_TOKEN", "secret-token")
    s = Settings(_env_file=None)
    assert s.gurobi_enabled is True
    assert s.ibm_quantum_token is not None
    assert "secret-token" not in repr(s)
