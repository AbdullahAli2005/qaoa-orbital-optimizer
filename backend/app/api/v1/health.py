"""/health and /meta (B-04)."""

from __future__ import annotations

from fastapi import APIRouter
from sqlalchemy import text

from app import __version__
from app.deps import Ctx
from app.schemas.meta import Health, SolverMeta
from app.services.solver_factory import enabled_optional
from core.utils import library_versions

router = APIRouter(tags=["meta"])

VERSION_KEYS = (
    "python",
    "qiskit",
    "qiskit-aer",
    "qiskit-optimization",
    "ortools",
    "pulp",
    "networkx",
    "numpy",
    "sgp4",
)


@router.get("/health", response_model=Health, summary="Liveness, database and library versions")
def health(ctx: Ctx) -> Health:
    try:
        with ctx.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        db = "ok"
    except Exception:
        db = "error"
    versions = library_versions()
    return Health(
        status="ok" if db == "ok" else "degraded",
        version=__version__,
        database=db,
        job_executor=ctx.settings.job_executor,
        active_runs=len(ctx.runner.active_runs()),
        active_benchmarks=len(ctx.runner.active_benchmarks()),
        read_only=ctx.settings.read_only,
        versions={k: versions.get(k) for k in VERSION_KEYS},
    )


@router.get(
    "/meta/solvers",
    response_model=list[SolverMeta],
    summary="Solvers, availability and config JSON schemas (for parameter forms)",
)
def solvers(ctx: Ctx) -> list[SolverMeta]:
    from core.solvers import solver_catalog  # noqa: PLC0415

    return [
        SolverMeta.model_validate(s.model_dump())
        for s in solver_catalog(enabled_optional=enabled_optional(ctx.settings))
    ]
