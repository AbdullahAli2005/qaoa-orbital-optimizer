"""Background job execution with progress and cancellation (B-08).

Two job kinds:

- **Runs** (one solver on one instance). ``process`` mode executes them in a ``pebble``
  process pool: real isolation, a hard per-run timeout, and *real* cancellation (the
  worker process is killed). Live optimizer progress travels back over a
  ``multiprocessing.Manager`` queue and is drained by a small thread per run.
  ``thread`` mode runs them in a thread pool (instant start; used by tests); a run that is
  already executing cannot be interrupted there, so its result is discarded on completion.
- **Benchmarks** run the Phase 6 engine in a dedicated thread with a cancel event (the
  engine has its own process pool).

The runner knows nothing about the database: it reports through :class:`RunHooks`, which
the run service implements. Hooks are called from worker/drainer threads.
"""

from __future__ import annotations

import concurrent.futures as cf
import logging
import queue as queue_mod
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

logger = logging.getLogger(__name__)

PROGRESS_INTERVAL_S = 0.05
Mode = Literal["process", "thread"]
RunOutcome = Literal["succeeded", "failed", "timeout", "cancelled"]


class RunHooks(Protocol):
    def started(self, run_id: str) -> None: ...

    def progress(self, run_id: str, message: dict[str, Any]) -> None: ...

    def finished(
        self, run_id: str, status: RunOutcome, result: dict[str, Any] | None, error: str | None
    ) -> None: ...


# --------------------------------------------------------------------------- worker side


def _worker_init() -> None:
    import core.solvers  # noqa: F401, PLC0415 - pay the import cost once per worker


def execute_run(
    problem_data: dict[str, Any], solver: str, config: dict[str, Any], seed: int, sink: Any
) -> dict[str, Any]:
    """Runs in a worker (process or thread). ``sink`` is a queue or a callable."""
    from app.services.solver_factory import make_solver  # noqa: PLC0415
    from core.problems.base import problem_from_dict  # noqa: PLC0415

    put: Callable[[dict[str, Any]], None] = sink if callable(sink) else sink.put
    put({"type": "started"})
    solver_obj = make_solver(solver, config)
    last = [0.0]

    def on_point(point: Any) -> None:
        now = time.monotonic()
        if now - last[0] >= PROGRESS_INTERVAL_S:
            last[0] = now
            put(
                {
                    "type": "progress",
                    "iteration": point.iteration,
                    "value": point.value,
                    "elapsed_s": point.elapsed_s,
                }
            )

    solver_obj.progress_callback = on_point
    result = solver_obj.solve(problem_from_dict(problem_data), seed=seed)
    data: dict[str, Any] = result.model_dump(mode="json")
    return data


# --------------------------------------------------------------------------- runner


@dataclass
class _RunJob:
    future: cf.Future[Any]
    cancel_requested: bool = False
    drainer: threading.Thread | None = None


@dataclass
class _BenchmarkJob:
    thread: threading.Thread
    cancel: threading.Event = field(default_factory=threading.Event)


class JobRunner:
    def __init__(self, *, mode: Mode, max_workers: int, timeout_s: float, hooks: RunHooks):
        self.mode = mode
        self.max_workers = max_workers
        self.timeout_s = timeout_s
        self.hooks = hooks
        self._pool: Any = None
        self._manager: Any = None
        self._runs: dict[str, _RunJob] = {}
        self._benchmarks: dict[str, _BenchmarkJob] = {}
        self._lock = threading.Lock()
        self._closed = False

    # ------------------------------------------------------------------ lifecycle

    def _ensure_pool(self) -> Any:
        with self._lock:
            if self._pool is None:
                if self.mode == "process":
                    import multiprocessing  # noqa: PLC0415

                    from pebble import ProcessPool  # noqa: PLC0415

                    self._manager = multiprocessing.Manager()
                    self._pool = ProcessPool(max_workers=self.max_workers, initializer=_worker_init)
                else:
                    self._pool = cf.ThreadPoolExecutor(
                        max_workers=self.max_workers, thread_name_prefix="run"
                    )
            return self._pool

    def shutdown(self, *, wait: bool = False) -> None:
        self._closed = True
        for job in list(self._benchmarks.values()):
            job.cancel.set()
        with self._lock:
            pool, manager = self._pool, self._manager
            self._pool = self._manager = None
        if pool is not None:
            if self.mode == "process":
                pool.stop()
                if wait:
                    pool.join()
            else:
                pool.shutdown(wait=wait, cancel_futures=True)
        if manager is not None:
            manager.shutdown()
        if wait:
            for job in list(self._benchmarks.values()):
                job.thread.join(timeout=30)

    # ------------------------------------------------------------------ runs

    def submit_run(
        self,
        run_id: str,
        problem_data: dict[str, Any],
        solver: str,
        config: dict[str, Any],
        seed: int,
    ) -> None:
        if self._closed:
            raise RuntimeError("job runner is shut down")
        pool = self._ensure_pool()
        if self.mode == "process":
            progress_queue = self._manager.Queue()
            future = pool.schedule(
                execute_run,
                args=(problem_data, solver, config, seed, progress_queue),
                timeout=self.timeout_s,
            )
            job = _RunJob(future=future)
            job.drainer = threading.Thread(
                target=self._drain,
                args=(run_id, progress_queue, future),
                name=f"drain-{run_id}",
                daemon=True,
            )
            job.drainer.start()
        else:

            def sink(message: dict[str, Any]) -> None:
                self._dispatch(run_id, message)

            future = pool.submit(execute_run, problem_data, solver, config, seed, sink)
            job = _RunJob(future=future)
        with self._lock:
            self._runs[run_id] = job
        future.add_done_callback(lambda f: self._on_done(run_id, f))

    def _dispatch(self, run_id: str, message: dict[str, Any]) -> None:
        if message.get("type") == "started":
            self.hooks.started(run_id)
        else:
            self.hooks.progress(run_id, message)

    def _drain(self, run_id: str, progress_queue: Any, future: cf.Future[Any]) -> None:
        while True:
            try:
                message = progress_queue.get(timeout=0.2)
            except queue_mod.Empty:
                if future.done():
                    return
                continue
            except (EOFError, OSError, BrokenPipeError):  # manager went away
                return
            self._dispatch(run_id, message)

    def _on_done(self, run_id: str, future: cf.Future[Any]) -> None:
        with self._lock:
            job = self._runs.pop(run_id, None)
        if job and job.drainer is not None:
            job.drainer.join(timeout=2)  # deliver remaining progress before the final state
        cancelled = future.cancelled() or bool(job and job.cancel_requested)
        status: RunOutcome
        result: dict[str, Any] | None = None
        error: str | None = None
        if cancelled:
            status, error = "cancelled", "cancelled by request"
        else:
            try:
                result = future.result()
                status = "succeeded"
            except cf.TimeoutError:
                status, error = "timeout", f"exceeded {self.timeout_s:g} s"
            except Exception as exc:
                status, error = "failed", f"{type(exc).__name__}: {exc}"[:2000]
        try:
            self.hooks.finished(run_id, status, result, error)
        except Exception:  # pragma: no cover - never lose the pool thread
            logger.exception("finishing run %s failed", run_id)

    def cancel_run(self, run_id: str) -> bool:
        """Request cancellation; True if the run was still pending or running."""
        with self._lock:
            job = self._runs.get(run_id)
        if job is None:
            return False
        job.cancel_requested = True
        # pebble kills a running worker on cancel(); a thread future only cancels if queued.
        job.future.cancel()
        return True

    def active_runs(self) -> list[str]:
        with self._lock:
            return list(self._runs)

    # ------------------------------------------------------------------ benchmarks

    def submit_benchmark(
        self, benchmark_id: str, target: Callable[[threading.Event], None]
    ) -> None:
        if self._closed:
            raise RuntimeError("job runner is shut down")
        cancel = threading.Event()

        def body() -> None:
            try:
                target(cancel)
            finally:
                with self._lock:
                    self._benchmarks.pop(benchmark_id, None)

        thread = threading.Thread(target=body, name=f"bench-{benchmark_id}", daemon=True)
        with self._lock:
            self._benchmarks[benchmark_id] = _BenchmarkJob(thread=thread, cancel=cancel)
        thread.start()

    def cancel_benchmark(self, benchmark_id: str) -> bool:
        with self._lock:
            job = self._benchmarks.get(benchmark_id)
        if job is None:
            return False
        job.cancel.set()
        return True

    def active_benchmarks(self) -> list[str]:
        with self._lock:
            return list(self._benchmarks)
