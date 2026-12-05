"""Application settings loaded from environment variables and ``.env``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """All runtime configuration. Secrets are ``SecretStr`` so they never leak into logs."""

    model_config = SettingsConfigDict(
        env_file=(REPO_ROOT / ".env", ".env"),
        env_file_encoding="utf-8",
        env_ignore_empty=True,
        extra="ignore",
    )

    # --- App ---
    env: Literal["dev", "test", "prod"] = "dev"
    log_level: str = "INFO"
    log_json: bool = True
    api_prefix: str = "/api/v1"
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])

    # --- Storage ---
    database_url: str = f"sqlite:///{(REPO_ROOT / 'data' / 'app.db').as_posix()}"
    db_auto_migrate: bool = Field(default=True, description="run Alembic migrations at startup")
    data_dir: Path = REPO_ROOT / "data"
    results_dir: Path = REPO_ROOT / "results"

    # --- External services (all optional) ---
    ibm_quantum_token: SecretStr | None = None
    nasa_api_key: SecretStr = SecretStr("DEMO_KEY")
    spacetrack_user: str | None = None
    spacetrack_pass: SecretStr | None = None

    # --- Feature flags ---
    gurobi_enabled: bool = False

    # --- Execution limits ---
    max_concurrent_runs: int = Field(default=2, ge=1)
    run_timeout_s: int = Field(default=3600, ge=1)
    job_executor: Literal["process", "thread"] = Field(
        default="process",
        description="process: isolated workers, hard timeouts, real cancellation; "
        "thread: in-process (fast start, used by tests)",
    )
    max_trace_points: int = Field(default=5000, ge=10, description="trace rows stored per run")

    # --- API protection (optional) ---
    api_key: SecretStr | None = Field(
        default=None, description="if set, write endpoints require the X-API-Key header"
    )
    max_request_bytes: int = Field(default=10_000_000, ge=1024)

    # --- Demo deployment (R-04) ---
    read_only: bool = Field(
        default=False, description="demo mode: every write endpoint answers 403"
    )
    static_dir: Path | None = Field(
        default=None, description="serve a built frontend (frontend/dist) from the API"
    )

    @property
    def snapshots_dir(self) -> Path:
        return self.data_dir / "snapshots"

    @property
    def kernels_dir(self) -> Path:
        return self.data_dir / "kernels"

    @property
    def instances_dir(self) -> Path:
        return self.data_dir / "instances"


@lru_cache
def get_settings() -> Settings:
    return Settings()
