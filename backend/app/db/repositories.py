"""Repositories: the only place that builds SQL queries (B-03)."""

from __future__ import annotations

import builtins
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session, selectinload

from app.db.models import Benchmark, Instance, Optimum, Run, RunTrace, Snapshot, SolverConfig
from core.ingestion.cache import Manifest
from core.problems.base import GraphProblem
from core.utils.hashing import config_hash


def _page(session: Session, stmt: Select[Any], offset: int, limit: int) -> tuple[list[Any], int]:
    total = session.scalar(select(func.count()).select_from(stmt.order_by(None).subquery())) or 0
    items = list(session.scalars(stmt.offset(offset).limit(limit)))
    return items, int(total)


class SnapshotRepo:
    def __init__(self, session: Session):
        self.s = session

    def upsert(self, manifest: Manifest, path: str) -> Snapshot:
        primary = manifest.file(manifest.primary_file)
        row = self.s.get(Snapshot, manifest.id) or Snapshot(id=manifest.id)
        row.source, row.group, row.date = manifest.source, manifest.group, manifest.date.isoformat()
        row.fetched_at, row.format, row.n_objects = (
            manifest.fetched_at,
            manifest.format,
            manifest.n_objects,
        )
        row.sha256, row.path = primary.sha256, path
        row.manifest = manifest.model_dump(mode="json")
        self.s.merge(row)
        return row

    def list(self, source: str | None, group: str | None) -> list[Snapshot]:
        stmt = select(Snapshot).order_by(Snapshot.date.desc(), Snapshot.fetched_at.desc())
        if source:
            stmt = stmt.where(Snapshot.source == source)
        if group:
            stmt = stmt.where(Snapshot.group == group)
        return list(self.s.scalars(stmt))

    def get(self, snapshot_id: str) -> Snapshot | None:
        return self.s.get(Snapshot, snapshot_id)


class InstanceRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, instance_id: str) -> Instance | None:
        return self.s.get(Instance, instance_id, options=[selectinload(Instance.optimum)])

    def add_or_get(
        self,
        problem: GraphProblem,
        *,
        source: str,
        params: dict[str, Any],
        snapshot_id: str | None = None,
        seed: int | None = None,
    ) -> tuple[Instance, bool]:
        """Content-addressed insert: an identical problem returns the existing row."""
        existing = self.get(problem.id)
        if existing is not None:
            return existing, False
        row = Instance(
            id=problem.id,
            kind=problem.kind,
            name=problem.name,
            source=source,
            snapshot_id=snapshot_id,
            n_qubits=problem.n_qubits,
            n_edges=problem.n_edges,
            penalty=problem.penalty,
            seed=seed,
            params=params,
            problem=problem.to_dict(),
        )
        self.s.add(row)
        self.s.flush()
        return row, True

    def list(
        self,
        *,
        kind: str | None,
        source: str | None,
        min_qubits: int | None,
        max_qubits: int | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Instance], int]:
        stmt = select(Instance).order_by(Instance.created_at.desc())
        if kind:
            stmt = stmt.where(Instance.kind == kind)
        if source:
            stmt = stmt.where(Instance.source == source)
        if min_qubits is not None:
            stmt = stmt.where(Instance.n_qubits >= min_qubits)
        if max_qubits is not None:
            stmt = stmt.where(Instance.n_qubits <= max_qubits)
        return _page(self.s, stmt, offset, limit)

    def delete(self, row: Instance) -> None:
        self.s.delete(row)


class SolverConfigRepo:
    def __init__(self, session: Session):
        self.s = session

    def get_or_create(self, solver: str, config: dict[str, Any]) -> SolverConfig:
        digest = config_hash({"solver": solver, "config": config}, length=32)
        row = self.s.scalar(
            select(SolverConfig).where(
                SolverConfig.solver == solver, SolverConfig.config_hash == digest
            )
        )
        if row is None:
            row = SolverConfig(solver=solver, config=config, config_hash=digest)
            self.s.add(row)
            self.s.flush()
        return row


class RunRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, run_id: str) -> Run | None:
        return self.s.get(Run, run_id, options=[selectinload(Run.solver_config)])

    def list(
        self,
        *,
        instance_id: str | None,
        solver: str | None,
        status: str | None,
        benchmark_id: str | None,
        offset: int,
        limit: int,
    ) -> tuple[list[Run], int]:
        stmt = select(Run).options(selectinload(Run.solver_config)).order_by(Run.created_at.desc())
        if instance_id:
            stmt = stmt.where(Run.instance_id == instance_id)
        if status:
            stmt = stmt.where(Run.status == status)
        if benchmark_id:
            stmt = stmt.where(Run.benchmark_id == benchmark_id)
        if solver:
            stmt = stmt.join(SolverConfig).where(SolverConfig.solver == solver)
        return _page(self.s, stmt, offset, limit)

    def trace(self, run_id: str) -> Sequence[RunTrace]:
        return list(
            self.s.scalars(
                select(RunTrace).where(RunTrace.run_id == run_id).order_by(RunTrace.iteration)
            )
        )

    def add_trace(self, run_id: str, points: Sequence[dict[str, Any]]) -> None:
        self.s.add_all(
            RunTrace(
                run_id=run_id,
                iteration=int(p["iteration"]),
                value=float(p["value"]),
                elapsed_s=float(p["elapsed_s"]),
            )
            for p in points
        )

    def unfinished(self) -> builtins.list[Run]:
        return list(
            self.s.scalars(
                select(Run).where(Run.status.in_(("queued", "running")), Run.benchmark_id.is_(None))
            )
        )


class BenchmarkRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, benchmark_id: str) -> Benchmark | None:
        return self.s.get(Benchmark, benchmark_id)

    def list(self, *, status: str | None, offset: int, limit: int) -> tuple[list[Benchmark], int]:
        stmt = select(Benchmark).order_by(Benchmark.created_at.desc())
        if status:
            stmt = stmt.where(Benchmark.status == status)
        return _page(self.s, stmt, offset, limit)

    def unfinished(self) -> builtins.list[Benchmark]:
        return list(
            self.s.scalars(select(Benchmark).where(Benchmark.status.in_(("queued", "running"))))
        )


class OptimumRepo:
    def __init__(self, session: Session):
        self.s = session

    def get(self, instance_id: str) -> Optimum | None:
        return self.s.get(Optimum, instance_id)

    def upsert(self, row: Optimum) -> Optimum:
        merged = self.s.merge(row)
        return merged
