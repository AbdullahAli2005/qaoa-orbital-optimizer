"""Solver runs: create, execute through the job runner, persist, inspect (B-09).

Lifecycle: ``queued`` → ``running`` → ``succeeded`` | ``failed`` | ``timeout`` | ``cancelled``.
Each transition is published on topic ``run:<id>`` for the WebSocket stream; optimizer
progress is published live but persisted only at the end (the final, authoritative trace,
downsampled to ``max_trace_points``).
"""

from __future__ import annotations

import builtins
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Run
from app.db.repositories import RunRepo, SolverConfigRepo
from app.db.session import session_scope
from app.errors import ConflictError, NotFoundError, UnavailableError, UnprocessableError
from app.schemas.runs import CreateRunRequest
from app.services.instance_service import InstanceService
from app.services.job_runner import JobRunner, RunOutcome
from app.services.progress import ProgressHub
from app.services.solver_factory import enabled_optional

logger = logging.getLogger(__name__)
TERMINAL = ("succeeded", "failed", "timeout", "cancelled")


def _downsample(points: list[dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    if len(points) <= limit:
        return points
    idx = np.unique(np.linspace(0, len(points) - 1, limit).round().astype(int))
    return [points[i] for i in idx]


class RunService:
    def __init__(
        self,
        settings: Settings,
        session_factory: sessionmaker[Session],
        instances: InstanceService,
        hub: ProgressHub,
    ):
        self.settings = settings
        self.sf = session_factory
        self.instances = instances
        self.hub = hub
        self.runner: JobRunner | None = None  # set by the app after construction

    # ------------------------------------------------------------------ create

    def create(self, req: CreateRunRequest) -> Run:
        from core.solvers import get_solver, solver_catalog  # noqa: PLC0415

        instance = self.instances.get(req.instance_id)
        catalog = {
            s.name: s for s in solver_catalog(enabled_optional=enabled_optional(self.settings))
        }
        info = catalog.get(req.solver)
        if info is None:
            raise UnprocessableError(f"unknown solver {req.solver!r}; known: {sorted(catalog)}")
        if not info.available:
            raise UnavailableError(f"solver {req.solver} is unavailable: {info.reason}")
        solver = get_solver(req.solver, req.config)  # validates the config (422 on error)
        limit = solver.qubit_limit()
        if limit is not None and instance.n_qubits > limit:
            raise UnprocessableError(
                f"{req.solver} supports at most {limit} qubits; "
                f"instance has {instance.n_qubits}"
            )
        config = solver.config.model_dump(mode="json")
        if solver.family == "quantum":  # exact optimal-solution probability (see benchmarks)
            entry = self.instances.optimum_entry(instance.id) if instance.n_qubits <= 60 else None
            if entry is not None and entry.optimal_bitstrings:
                config["track_bitstrings"] = entry.optimal_bitstrings

        run_id = "run_" + uuid.uuid4().hex[:16]
        with session_scope(self.sf) as s:
            sc = SolverConfigRepo(s).get_or_create(
                req.solver, {k: v for k, v in config.items() if k != "track_bitstrings"}
            )
            run = Run(
                id=run_id,
                instance_id=instance.id,
                solver_config_id=sc.id,
                seed=req.seed,
                status="queued",
            )
            s.add(run)
        self.hub.publish(f"run:{run_id}", {"type": "status", "status": "queued"})
        assert self.runner is not None
        self.runner.submit_run(run_id, instance.problem, req.solver, config, req.seed)
        return self.get(run_id)

    # ------------------------------------------------------------------ hooks (worker threads)

    def started(self, run_id: str) -> None:
        with session_scope(self.sf) as s:
            run = s.get(Run, run_id)
            if run is None or run.status != "queued":
                return
            run.status, run.started_at = "running", datetime.now(UTC)
        self.hub.publish(f"run:{run_id}", {"type": "status", "status": "running"})

    def progress(self, run_id: str, message: dict[str, Any]) -> None:
        self.hub.publish(f"run:{run_id}", message)

    def finished(
        self, run_id: str, status: RunOutcome, result: dict[str, Any] | None, error: str | None
    ) -> None:
        summary: dict[str, Any] = {}
        with session_scope(self.sf) as s:
            run = s.get(Run, run_id)
            if run is None:
                return
            run.status, run.finished_at, run.error = status, datetime.now(UTC), error
            run.started_at = run.started_at or run.finished_at
            if result is not None and status == "succeeded":
                summary = self._store_result(s, run, result)
        self.hub.publish(
            f"run:{run_id}", {"type": "done", "status": status, "error": error, "result": summary}
        )

    def _store_result(self, s: Session, run: Run, result: dict[str, Any]) -> dict[str, Any]:
        from core.benchmark.metrics import run_metrics  # noqa: PLC0415
        from core.solvers.base import SolveResult  # noqa: PLC0415

        solved = SolveResult.model_validate(result)
        metrics: dict[str, Any] = {}
        try:
            metrics = run_metrics(
                solved,
                self.instances.problem(run.instance_id),
                self.instances.optimum_entry(run.instance_id),
            )
        except Exception:  # optimum unavailable (e.g. too large): keep the raw result
            logger.warning("metrics unavailable for %s", run.id, exc_info=True)
        run.wall_time_s = solved.wall_time_s
        run.bitstring, run.objective, run.feasible = (
            solved.bitstring,
            solved.objective,
            solved.feasible,
        )
        run.result_status = solved.status
        run.approx_ratio = metrics.get("approx_ratio")
        run.success_prob = metrics.get("success_probability")
        run.depth = metrics.get("depth")
        run.two_qubit_gates = metrics.get("two_qubit_gates")
        run.n_evals = metrics.get("n_evals")
        extras = dict(solved.extras)
        extras.pop("optimal_bitstrings", None)
        run.extras = extras | {
            "trace_kind": solved.trace_kind,
            "bound": solved.bound,
            "proven_optimal": solved.proven_optimal,
        }
        run.distribution = solved.distribution
        run.metrics = metrics
        points = _downsample([p.model_dump() for p in solved.trace], self.settings.max_trace_points)
        RunRepo(s).add_trace(run.id, points)
        return {
            "objective": run.objective,
            "feasible": run.feasible,
            "bitstring": run.bitstring,
            "approx_ratio": run.approx_ratio,
            "success_probability": run.success_prob,
            "wall_time_s": run.wall_time_s,
        }

    # ------------------------------------------------------------------ queries

    def get(self, run_id: str) -> Run:
        with session_scope(self.sf) as s:
            run = RunRepo(s).get(run_id)
            if run is None:
                raise NotFoundError(f"run {run_id} not found")
            return run

    def list(self, **filters: Any) -> tuple[list[Run], int]:
        with session_scope(self.sf) as s:
            return RunRepo(s).list(**filters)

    def trace(self, run_id: str) -> tuple[Run, builtins.list[dict[str, Any]]]:
        run = self.get(run_id)
        with session_scope(self.sf) as s:
            points = [
                {"iteration": p.iteration, "value": p.value, "elapsed_s": p.elapsed_s}
                for p in RunRepo(s).trace(run_id)
            ]
        return run, points

    def distribution(self, run_id: str, top_k: int) -> builtins.list[dict[str, Any]]:
        run = self.get(run_id)
        if run.status != "succeeded":
            raise ConflictError(f"run {run_id} is {run.status}")
        problem = self.instances.problem(run.instance_id)
        dist = run.distribution or ({run.bitstring: 1.0} if run.bitstring else {})
        optimum = None
        try:
            optimum = self.instances.optimum_entry(run.instance_id)
        except Exception:
            optimum = None
        entries = []
        for bits, prob in sorted(dist.items(), key=lambda kv: -kv[1])[:top_k]:
            ev = problem.evaluate(bits)
            entries.append(
                {
                    "bitstring": bits,
                    "probability": prob,
                    "objective": ev.objective,
                    "feasible": ev.feasible,
                    "optimal": optimum.is_optimal(ev.objective, ev.feasible) if optimum else None,
                }
            )
        return entries

    def cancel(self, run_id: str) -> Run:
        run = self.get(run_id)
        if run.status in TERMINAL:
            raise ConflictError(f"run {run_id} already {run.status}")
        assert self.runner is not None
        if not self.runner.cancel_run(run_id):
            raise ConflictError(f"run {run_id} is not active")
        return self.get(run_id)

    def recover_orphans(self) -> int:
        """Runs left queued/running by a previous process can never finish: mark them failed."""
        with session_scope(self.sf) as s:
            rows = RunRepo(s).unfinished()
            for run in rows:
                run.status, run.error = "failed", "interrupted by server restart"
                run.finished_at = datetime.now(UTC)
            return len(rows)
