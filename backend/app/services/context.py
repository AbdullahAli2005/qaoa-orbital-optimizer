"""Application context: one instance of every service, created at startup."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.session import make_engine, make_session_factory, migrate
from app.services.benchmark_service import BenchmarkService
from app.services.data_service import DataService
from app.services.instance_service import InstanceService
from app.services.job_runner import JobRunner
from app.services.orbit_service import OrbitService
from app.services.progress import ProgressHub
from app.services.run_service import RunService


@dataclass
class AppContext:
    settings: Settings
    engine: Engine
    session_factory: sessionmaker[Session]
    hub: ProgressHub
    runner: JobRunner
    data: DataService
    orbits: OrbitService
    instances: InstanceService
    runs: RunService
    benchmarks: BenchmarkService

    def close(self) -> None:
        self.runner.shutdown(wait=False)
        self.engine.dispose()


def build_context(settings: Settings) -> AppContext:
    if settings.db_auto_migrate:
        migrate(settings.database_url)
    engine = make_engine(settings.database_url)
    sf = make_session_factory(engine)
    hub = ProgressHub()
    data = DataService(settings, sf)
    instances = InstanceService(settings, sf, data)
    runs = RunService(settings, sf, instances, hub)
    benchmarks = BenchmarkService(settings, sf, hub)
    runner = JobRunner(
        mode=settings.job_executor,
        max_workers=settings.max_concurrent_runs,
        timeout_s=settings.run_timeout_s,
        hooks=runs,
    )
    runs.runner = runner
    benchmarks.runner = runner
    runs.recover_orphans()
    benchmarks.recover_orphans()
    return AppContext(
        settings=settings,
        engine=engine,
        session_factory=sf,
        hub=hub,
        runner=runner,
        data=data,
        orbits=OrbitService(data),
        instances=instances,
        runs=runs,
        benchmarks=benchmarks,
    )
