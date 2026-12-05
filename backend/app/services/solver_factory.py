"""Build solvers with app-level context (shared by the API workers and the CLI)."""

from __future__ import annotations

from typing import Any

from app.config import Settings, get_settings
from core.solvers import Solver, get_solver


def make_solver(name: str, config: dict[str, Any], settings: Settings | None = None) -> Solver[Any]:
    """``get_solver`` plus an IBM Runtime service for real hardware runs.

    The token (``IBM_QUANTUM_TOKEN``) is attached to the solver object, never written into
    its config, so it cannot leak into stored results.
    """
    settings = settings or get_settings()
    solver = get_solver(name, config)
    cfg = solver.config.model_dump()
    target = str(cfg.get("ibm_backend") or "")
    if cfg.get("backend") == "ibm_runtime" and not target.lower().startswith("fake"):
        from core.solvers.quantum.backends import runtime_service  # noqa: PLC0415

        secret = settings.ibm_quantum_token
        solver.service = runtime_service(secret.get_secret_value() if secret else None)  # type: ignore[attr-defined]
    return solver


def enabled_optional(settings: Settings) -> dict[str, bool]:
    """Feature flags for optional solvers (see ``core.solvers.solver_catalog``)."""
    return {"gurobi": settings.gurobi_enabled}
