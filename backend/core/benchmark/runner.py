"""Benchmark runner (K-02): plan → optima → execute in a process pool → record.

- **Planning.** ``instances × solver variants × seeds`` (a variant may override seeds).
  Combinations a solver cannot handle (instance larger than its qubit limit) are skipped
  up front and listed, not recorded as failures.
- **Resumability.** Every task has a deterministic ``run_id`` (hash of instance, solver,
  config, seed). Finished ids in ``runs.jsonl`` are skipped on the next invocation;
  ``retry_failed`` re-runs errors and timeouts.
- **Isolation and hard timeouts.** Runs execute in a ``pebble`` process pool. A run that
  exceeds ``timeout_s`` has its worker process killed and replaced, so a hung solver can't
  stall the benchmark. ``workers = 0`` runs in-process (debugging; no hard timeout).
- **Cancellation.** An optional ``threading.Event``: inline runs stop between tasks; pool runs
  stop the pool (killing in-flight workers). Finished runs stay saved, so it can resume.
- **Scoring.** Metrics are computed in the parent against the optimum registry, then the
  record is appended and flushed immediately.
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.benchmark.config import ExperimentConfig, SolverVariant
from core.benchmark.instances import BenchInstance, build_instances
from core.benchmark.metrics import run_metrics
from core.benchmark.optima import OptimumRegistry
from core.benchmark.storage import BenchmarkStore, RunRecord, RunStatus, run_id
from core.problems.io import save_instance

logger = logging.getLogger(__name__)
ProgressFn = Callable[[int, int, RunRecord], None]


@dataclass(frozen=True)
class Task:
    run_id: str
    instance_id: str
    variant: SolverVariant
    seed: int


@dataclass
class BenchmarkResult:
    store: BenchmarkStore
    n_instances: int
    n_tasks: int
    n_skipped_existing: int
    n_executed: int = 0
    n_ok: int = 0
    n_failed: int = 0
    skipped: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    interrupted: bool = False
    cancelled: bool = False


class BenchmarkCancelledError(Exception):
    """Raised inside the runner when the caller's cancel event is set."""


def plan(config: ExperimentConfig, instances: list[BenchInstance]) -> tuple[list[Task], list[str]]:
    from core.solvers import get_solver  # noqa: PLC0415

    tasks, skipped = [], []
    for variant in config.variants():
        limit = get_solver(variant.solver, variant.config).qubit_limit()
        for inst in instances:
            if limit is not None and inst.problem.n_qubits > limit:
                skipped.append(
                    f"{variant.label} on {inst.id} (n={inst.problem.n_qubits} > {limit})"
                )
                continue
            for seed in variant.seeds or config.seeds:
                tasks.append(
                    Task(
                        run_id(inst.id, variant.solver, variant.config, seed),
                        inst.id,
                        variant,
                        seed,
                    )
                )
    return tasks, skipped


# --------------------------------------------------------------------------- workers


def _worker_init() -> None:
    import core.solvers  # noqa: F401, PLC0415 - pay the import cost once per worker


def _execute(
    problem_data: dict[str, Any], solver: str, config: dict[str, Any], seed: int
) -> dict[str, Any]:
    """Runs in a worker process: rebuild the problem, solve, return a JSON-able result."""
    from core.problems.base import problem_from_dict  # noqa: PLC0415
    from core.solvers import get_solver  # noqa: PLC0415

    problem = problem_from_dict(problem_data)
    result = get_solver(solver, config).solve(problem, seed=seed)
    data: dict[str, Any] = result.model_dump(mode="json")
    return data


def _solver_config(task: Task, config: ExperimentConfig, optima: OptimumRegistry) -> dict[str, Any]:
    """The variant's config plus per-instance injections that do not change the run id."""
    from core.solvers import get_solver  # noqa: PLC0415

    cfg = dict(task.variant.config)
    if (
        config.options.track_optimal_bitstrings
        and get_solver(task.variant.solver).family == "quantum"
    ):
        bits = optima.get(task.instance_id).optimal_bitstrings
        if bits:
            cfg["track_bitstrings"] = bits
    return cfg


# --------------------------------------------------------------------------- main entry


def run_benchmark(
    config: ExperimentConfig,
    config_text: str,
    *,
    results_root: Path,
    base_dir: Path,
    default_snapshots: Path,
    workers: int | None = None,
    retry_failed: bool = False,
    limit: int | None = None,
    only_labels: list[str] | None = None,
    cancel: threading.Event | None = None,
    progress: ProgressFn | None = None,
) -> BenchmarkResult:
    store = BenchmarkStore.for_config(config, results_root)
    store.initialize(config, config_text, base_dir)

    instances, warnings = build_instances(
        config, base_dir=base_dir, default_snapshots=default_snapshots
    )
    if not instances:
        raise ValueError(f"experiment {config.name!r} produced no instances: {warnings}")
    by_id = {inst.id: inst for inst in instances}
    for inst in instances:
        save_instance(inst.problem, store.instances_dir)

    optima = OptimumRegistry(store.optima_path)
    for inst in instances:
        entry = optima.ensure(
            inst.problem,
            solver=config.options.optimum_solver,
            time_limit_s=config.options.optimum_time_limit_s,
            cross_check_max_qubits=config.options.cross_check_max_qubits,
        )
        if entry.cross_check_agrees is False:
            warnings.append(f"optimum solver disagreed with brute force on {inst.id}")

    tasks, skipped = plan(config, instances)
    done = store.completed(include_failed=not retry_failed)
    if only_labels:
        unknown = set(only_labels) - {v.label for v in config.variants()}
        if unknown:
            raise ValueError(f"unknown solver labels {sorted(unknown)}")
        tasks = [t for t in tasks if t.variant.label in only_labels]
    pending = [t for t in tasks if t.run_id not in done]
    if limit is not None:
        pending = pending[:limit]
    outcome = BenchmarkResult(
        store=store,
        n_instances=len(instances),
        n_tasks=len(tasks),
        n_skipped_existing=sum(t.run_id in done for t in tasks),
        skipped=skipped,
        warnings=warnings,
    )
    store.update_manifest(
        n_instances=len(instances),
        n_tasks=len(tasks),
        n_skipped_solver_limits=len(skipped),
        warnings=warnings,
        status="running",
    )

    def record(
        task: Task,
        cfg: dict[str, Any],
        started: datetime,
        t0: float,
        status: RunStatus,
        result: dict[str, Any] | None,
        error: str | None,
    ) -> None:
        inst = by_id[task.instance_id]
        metrics: dict[str, Any] = {}
        if result is not None:
            from core.solvers.base import SolveResult  # noqa: PLC0415

            solved = SolveResult.model_validate(result)
            metrics = run_metrics(solved, inst.problem, optima.get(inst.id))
            result = _trim(result, config)
        rec = RunRecord(
            run_id=task.run_id,
            instance_id=inst.id,
            solver=task.variant.solver,
            solver_label=task.variant.label,
            seed=task.seed,
            params=task.variant.params,
            config=task.variant.config,
            instance=inst.describe(),
            status=status,
            error=error,
            started_at=started,
            finished_at=datetime.now(UTC),
            elapsed_s=time.perf_counter() - t0,
            metrics=metrics,
            result=result,
        )
        store.append(rec)
        outcome.n_executed += 1
        outcome.n_ok += status == "ok"
        outcome.n_failed += status != "ok"
        if progress:
            progress(outcome.n_executed, len(pending), rec)

    workers = config.options.workers if workers is None else workers
    try:
        if workers == 0:
            _run_inline(pending, by_id, config, optima, record, cancel)
        else:
            _run_pool(pending, by_id, config, optima, record, workers, cancel)
    except BenchmarkCancelledError:
        outcome.cancelled = True
    except KeyboardInterrupt:
        outcome.interrupted = True
        logger.warning(
            "benchmark interrupted; finished runs are saved and will be skipped on resume"
        )
    finally:
        records = store.records()
        store.update_manifest(
            status=(
                "cancelled"
                if outcome.cancelled
                else "interrupted" if outcome.interrupted else "complete"
            ),
            n_records=len(records),
            n_ok=sum(r.status == "ok" for r in records),
            n_failed=sum(r.status != "ok" for r in records),
        )
    return outcome


def _trim(result: dict[str, Any], config: ExperimentConfig) -> dict[str, Any]:
    out = dict(result)
    if not config.options.store_traces:
        out["trace"] = []
    dist = out.get("distribution")
    if dist and len(dist) > config.options.distribution_top_k:
        top = sorted(dist.items(), key=lambda kv: -kv[1])[: config.options.distribution_top_k]
        out["distribution"] = dict(top)
    extras = dict(out.get("extras") or {})
    extras.pop("optimal_bitstrings", None)  # stored once in optima.json
    out["extras"] = extras
    out["config"] = {k: v for k, v in (out.get("config") or {}).items() if k != "track_bitstrings"}
    return out


def _run_inline(
    pending: list[Task],
    by_id: dict[str, BenchInstance],
    config: ExperimentConfig,
    optima: OptimumRegistry,
    record: Any,
    cancel: threading.Event | None = None,
) -> None:
    for task in pending:
        if cancel is not None and cancel.is_set():
            raise BenchmarkCancelledError
        cfg = _solver_config(task, config, optima)
        started, t0 = datetime.now(UTC), time.perf_counter()
        try:
            result = _execute(
                by_id[task.instance_id].problem.to_dict(), task.variant.solver, cfg, task.seed
            )
        except Exception as exc:  # recorded, not raised: one bad run must not stop the rest
            record(task, cfg, started, t0, "error", None, _format(exc))
        else:
            record(task, cfg, started, t0, "ok", result, None)


def _run_pool(
    pending: list[Task],
    by_id: dict[str, BenchInstance],
    config: ExperimentConfig,
    optima: OptimumRegistry,
    record: Any,
    workers: int,
    cancel: threading.Event | None = None,
) -> None:
    from pebble import ProcessExpired, ProcessPool  # noqa: PLC0415

    with ProcessPool(max_workers=workers, initializer=_worker_init) as pool:
        futures: dict[Any, tuple[Task, dict[str, Any], datetime, float]] = {}
        try:
            for task in pending:
                cfg = _solver_config(task, config, optima)
                fut = pool.schedule(
                    _execute,
                    args=(
                        by_id[task.instance_id].problem.to_dict(),
                        task.variant.solver,
                        cfg,
                        task.seed,
                    ),
                    timeout=config.options.timeout_s,
                )
                futures[fut] = (task, cfg, datetime.now(UTC), time.perf_counter())
            remaining = set(futures)
            while remaining:
                if cancel is not None and cancel.is_set():
                    raise BenchmarkCancelledError
                done, remaining = cf.wait(remaining, timeout=0.5, return_when=cf.FIRST_COMPLETED)
                for finished in done:
                    task, cfg, started, t0 = futures[finished]
                    try:
                        result = finished.result()
                    except cf.TimeoutError:
                        record(
                            task,
                            cfg,
                            started,
                            t0,
                            "timeout",
                            None,
                            f"exceeded {config.options.timeout_s:g} s",
                        )
                    except ProcessExpired as exc:
                        record(
                            task,
                            cfg,
                            started,
                            t0,
                            "error",
                            None,
                            f"worker died (exit code {exc.exitcode})",
                        )
                    except Exception as exc:
                        record(task, cfg, started, t0, "error", None, _format(exc))
                    else:
                        record(task, cfg, started, t0, "ok", result, None)
        except (KeyboardInterrupt, BenchmarkCancelledError):
            pool.stop()  # type: ignore[no-untyped-call]
            raise


def _format(exc: BaseException) -> str:
    detail = "".join(traceback.format_exception_only(type(exc), exc)).strip()
    return detail[-2000:]
