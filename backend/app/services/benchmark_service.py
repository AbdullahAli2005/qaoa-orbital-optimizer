"""Benchmark experiments over the API (B-10).

A benchmark is a Phase 6 experiment executed by :func:`core.benchmark.run_benchmark` in a
job-runner thread. Results live in the experiment's results directory (as with the CLI);
in addition, every finished run is ingested into the ``runs`` table (``benchmark_id`` set)
and every instance into ``instances``, so they are browsable through ``/runs`` and
``/instances``. Progress is published on topic ``benchmark:<id>``.
"""

from __future__ import annotations

import builtins
import logging
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from sqlalchemy.orm import Session, sessionmaker

from app.config import REPO_ROOT, Settings
from app.db.models import Benchmark, Instance, Optimum, Run
from app.db.repositories import BenchmarkRepo, SolverConfigRepo
from app.db.session import session_scope
from app.errors import ConflictError, NotFoundError, UnprocessableError
from app.schemas.benchmarks import CreateBenchmarkRequest
from app.services.job_runner import JobRunner
from app.services.progress import ProgressHub
from core.benchmark import BenchmarkStore, ExperimentConfig, RunRecord, run_benchmark
from core.problems.io import load_instance

logger = logging.getLogger(__name__)
TERMINAL = ("completed", "failed", "cancelled")
STATUS_MAP = {"ok": "succeeded", "error": "failed", "timeout": "timeout"}


class BenchmarkService:
    def __init__(
        self, settings: Settings, session_factory: sessionmaker[Session], hub: ProgressHub
    ):
        self.settings = settings
        self.sf = session_factory
        self.hub = hub
        self.runner: JobRunner | None = None

    # ------------------------------------------------------------------ create / run

    def create(self, req: CreateBenchmarkRequest) -> Benchmark:
        if req.config_yaml is not None:
            data = yaml.safe_load(req.config_yaml)
            text = req.config_yaml
        else:
            data = req.config
            text = yaml.safe_dump(req.config, sort_keys=False)
        config = ExperimentConfig.model_validate(data)  # 422 on invalid configs
        if req.workers is not None:
            config = config.model_copy(
                update={"options": config.options.model_copy(update={"workers": req.workers})}
            )
        active = [
            b
            for b in self.list(status=None, offset=0, limit=1000)[0]
            if b.config_hash == config.config_hash() and b.status not in TERMINAL
        ]
        if active:
            raise ConflictError(f"benchmark {active[0].id} is already running this config")

        bench_id = "bench_" + uuid.uuid4().hex[:12]
        store = BenchmarkStore.for_config(config, self.settings.results_dir)
        with session_scope(self.sf) as s:
            s.add(
                Benchmark(
                    id=bench_id,
                    name=config.name,
                    config_yaml=text,
                    config_hash=config.config_hash(),
                    status="queued",
                    results_dir=str(store.dir),
                )
            )
        self.hub.publish(f"benchmark:{bench_id}", {"type": "status", "status": "queued"})
        assert self.runner is not None
        self.runner.submit_benchmark(
            bench_id, lambda cancel: self._execute(bench_id, config, text, cancel)
        )
        return self.get(bench_id)

    def _execute(
        self, bench_id: str, config: ExperimentConfig, text: str, cancel: threading.Event
    ) -> None:
        topic = f"benchmark:{bench_id}"
        self._update(bench_id, status="running", started_at=datetime.now(UTC))
        self.hub.publish(topic, {"type": "status", "status": "running"})
        seen_instances: set[str] = set()

        def progress(done: int, total: int, record: RunRecord) -> None:
            store = BenchmarkStore.for_config(config, self.settings.results_dir)
            self._ingest(bench_id, store, record, seen_instances)
            with session_scope(self.sf) as s:
                row = s.get(Benchmark, bench_id)
                if row is not None:
                    row.n_tasks = row.n_tasks or total
                    row.n_completed += 1
                    row.n_failed += record.status != "ok"
            self.hub.publish(
                topic,
                {
                    "type": "progress",
                    "completed": done,
                    "total": total,
                    "last": {
                        "solver_label": record.solver_label,
                        "status": record.status,
                        "approx_ratio": record.metrics.get("approx_ratio"),
                    },
                },
            )

        status: Literal["completed", "failed", "cancelled"] = "completed"
        error = None
        try:
            result = run_benchmark(
                config,
                text,
                results_root=self.settings.results_dir,
                base_dir=REPO_ROOT,
                default_snapshots=self.settings.snapshots_dir,
                progress=progress,
                cancel=cancel,
            )
            self._update(bench_id, n_tasks=result.n_tasks)
            if result.cancelled or result.interrupted:
                status = "cancelled"
        except Exception as exc:
            logger.exception("benchmark %s failed", bench_id)
            status, error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
        self._update(bench_id, status=status, error=error, finished_at=datetime.now(UTC))
        self.hub.publish(topic, {"type": "done", "status": status, "error": error})

    def _ingest(
        self, bench_id: str, store: BenchmarkStore, record: RunRecord, seen: set[str]
    ) -> None:
        """Mirror one benchmark record into the runs/instances tables."""
        with session_scope(self.sf) as s:
            if record.instance_id not in seen and s.get(Instance, record.instance_id) is None:
                path = store.instances_dir / f"{record.instance_id}.json"
                if path.is_file():
                    problem = load_instance(path)
                    s.add(
                        Instance(
                            id=problem.id,
                            kind=problem.kind,
                            name=problem.name,
                            source=str(record.instance.get("source", "benchmark")),
                            snapshot_id=record.instance.get("inst.snapshot"),
                            n_qubits=problem.n_qubits,
                            n_edges=problem.n_edges,
                            penalty=problem.penalty,
                            seed=None,
                            params={k: v for k, v in record.instance.items()},
                            problem=problem.to_dict(),
                        )
                    )
                    s.flush()
            seen.add(record.instance_id)
            if s.get(Instance, record.instance_id) is None:
                return
            sc = SolverConfigRepo(s).get_or_create(record.solver, record.config)
            run_id = f"{bench_id}_{record.run_id}"[:40]
            m = record.metrics
            result = record.result or {}
            row = s.get(Run, run_id) or Run(id=run_id)
            row.instance_id, row.solver_config_id, row.benchmark_id = (
                record.instance_id,
                sc.id,
                bench_id,
            )
            row.seed, row.status = record.seed, STATUS_MAP.get(record.status, "failed")
            row.created_at, row.started_at, row.finished_at = (
                record.started_at,
                record.started_at,
                record.finished_at,
            )
            row.wall_time_s = m.get("wall_time_s")
            row.bitstring, row.objective, row.feasible = (
                result.get("bitstring"),
                m.get("objective"),
                m.get("feasible"),
            )
            row.approx_ratio, row.success_prob = m.get("approx_ratio"), m.get("success_probability")
            row.depth, row.two_qubit_gates, row.n_evals = (
                m.get("depth"),
                m.get("two_qubit_gates"),
                m.get("n_evals"),
            )
            row.result_status, row.error = result.get("status"), record.error
            row.extras, row.distribution, row.metrics = (
                result.get("extras"),
                result.get("distribution"),
                m,
            )
            s.merge(row)

    def import_store(self, directory: Path) -> Benchmark:
        """Register an existing results directory (e.g. from the CLI suite) and ingest its runs.

        Idempotent: the benchmark id derives from the config hash, runs are merged by id.
        Used to seed the read-only demo with precomputed results.
        """
        from core.benchmark.optima import OptimumRegistry  # noqa: PLC0415

        store = BenchmarkStore(directory)
        text = (directory / "config.yaml").read_text(encoding="utf-8")
        config = ExperimentConfig.model_validate(yaml.safe_load(text))
        records = store.records()
        manifest = store.manifest() or {}
        bench_id = f"bench_{config.config_hash()[:12]}"
        with session_scope(self.sf) as s:
            row = s.get(Benchmark, bench_id) or Benchmark(id=bench_id)
            row.name, row.config_yaml, row.config_hash = config.name, text, config.config_hash()
            row.status, row.results_dir = "completed", str(directory)
            row.n_tasks = int(manifest.get("n_tasks") or len(records))
            row.n_completed = sum(r.status == "ok" for r in records)
            row.n_failed = sum(r.status != "ok" for r in records)
            started = min((r.started_at for r in records), default=None)
            finished = max((r.finished_at for r in records), default=None)
            row.created_at = started or datetime.now(UTC)
            row.started_at, row.finished_at = started, finished
            s.merge(row)
        seen: set[str] = set()
        for record in records:
            self._ingest(bench_id, store, record, seen)
        if store.optima_path.is_file():
            registry = OptimumRegistry(store.optima_path)
            with session_scope(self.sf) as s:
                for instance_id in seen:
                    if instance_id not in registry or s.get(Instance, instance_id) is None:
                        continue
                    e = registry.get(instance_id)
                    s.merge(
                        Optimum(
                            instance_id=instance_id,
                            solver=e.solver,
                            objective=e.objective,
                            bitstring=e.bitstring,
                            proven_optimal=e.proven_optimal,
                            optimal_bitstrings=e.optimal_bitstrings,
                            n_optimal=e.n_optimal,
                            ground_energy=e.ground_energy,
                            mean_energy=e.mean_energy,
                            penalty_valid=e.penalty_valid,
                            computed_at=e.computed_at,
                        )
                    )
        return self.get(bench_id)

    def _update(self, bench_id: str, **fields: Any) -> None:
        with session_scope(self.sf) as s:
            row = s.get(Benchmark, bench_id)
            if row is not None:
                for key, value in fields.items():
                    setattr(row, key, value)

    # ------------------------------------------------------------------ queries

    def get(self, bench_id: str) -> Benchmark:
        with session_scope(self.sf) as s:
            row = BenchmarkRepo(s).get(bench_id)
        if row is None:
            raise NotFoundError(f"benchmark {bench_id} not found")
        return row

    def list(self, **filters: Any) -> tuple[list[Benchmark], int]:
        with session_scope(self.sf) as s:
            return BenchmarkRepo(s).list(**filters)

    def store(self, bench_id: str) -> BenchmarkStore:
        row = self.get(bench_id)
        if not row.results_dir:
            raise NotFoundError(f"benchmark {bench_id} has no results yet")
        return BenchmarkStore(Path(row.results_dir))

    def manifest(self, bench_id: str) -> dict[str, Any] | None:
        try:
            return self.store(bench_id).manifest()
        except NotFoundError:
            return None

    def results(self, bench_id: str, group_by: builtins.list[str] | None) -> dict[str, Any]:
        from core.benchmark.aggregate import records_frame, summarize  # noqa: PLC0415

        row = self.get(bench_id)
        config = ExperimentConfig.model_validate(yaml.safe_load(row.config_yaml))
        records = self.store(bench_id).records()
        groups = group_by or config.report.group_by
        if not records:
            return {"benchmark_id": bench_id, "group_by": groups, "n_runs": 0, "groups": []}
        frame = records_frame(records)
        unknown = [g for g in groups if g not in frame.columns]
        if unknown:
            raise UnprocessableError(
                f"unknown group_by column(s) {unknown}; available: {sorted(map(str, frame.columns))}"
            )
        summary = summarize(
            frame,
            groups,
            config.report.metrics,
            n_boot=config.report.bootstrap_samples,
        )
        rows = summary.astype(object).where(summary.notna(), None).to_dict(orient="records")
        return {
            "benchmark_id": bench_id,
            "group_by": groups,
            "n_runs": len(records),
            "groups": rows,
        }

    def export(self, bench_id: str, fmt: Literal["csv", "json"]) -> str:
        from core.benchmark.aggregate import records_frame  # noqa: PLC0415

        df = records_frame(self.store(bench_id).records())
        if fmt == "csv":
            return str(df.to_csv(index=False))
        return str(df.to_json(orient="records", indent=1, default_handler=str))

    def cancel(self, bench_id: str) -> Benchmark:
        row = self.get(bench_id)
        if row.status in TERMINAL:
            raise ConflictError(f"benchmark {bench_id} already {row.status}")
        assert self.runner is not None
        if not self.runner.cancel_benchmark(bench_id):
            raise ConflictError(f"benchmark {bench_id} is not active")
        return self.get(bench_id)

    def recover_orphans(self) -> int:
        with session_scope(self.sf) as s:
            rows = BenchmarkRepo(s).unfinished()
            for row in rows:
                row.status, row.error = (
                    "failed",
                    "interrupted by server restart (resume by re-submitting)",
                )
                row.finished_at = datetime.now(UTC)
            return len(rows)
