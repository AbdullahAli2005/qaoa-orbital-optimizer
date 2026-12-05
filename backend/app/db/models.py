"""SQLAlchemy 2.0 ORM models (B-02; ARCHITECTURE §10).

The database indexes what the API creates and runs. File stores remain authoritative for
raw data: snapshot payloads live in the snapshot store (``data/snapshots``) and benchmark
artefacts (records, figures) in ``results/`` — rows here point to them.

JSON columns hold structured payloads (problem graph, solver config, extras, distributions);
scalar columns hold what lists/filters/sorts need.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, ClassVar

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


class Base(DeclarativeBase):
    type_annotation_map: ClassVar[dict[Any, Any]] = {dict[str, Any]: JSON, list[Any]: JSON}


class Snapshot(Base):
    __tablename__ = "snapshots"

    id: Mapped[str] = mapped_column(String(200), primary_key=True)
    source: Mapped[str] = mapped_column(String(40))
    group: Mapped[str] = mapped_column(String(160))
    date: Mapped[str] = mapped_column(String(10))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    format: Mapped[str] = mapped_column(String(40))
    n_objects: Mapped[int | None] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    path: Mapped[str] = mapped_column(Text)
    manifest: Mapped[dict[str, Any]] = mapped_column(JSON)

    __table_args__ = (Index("ix_snapshots_source_group", "source", "group"),)


class Instance(Base):
    __tablename__ = "instances"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)  # content hash
    kind: Mapped[str] = mapped_column(String(40))
    name: Mapped[str] = mapped_column(String(200))
    source: Mapped[str] = mapped_column(String(40))  # p1 | p2 | synthetic | upload
    snapshot_id: Mapped[str | None] = mapped_column(String(200))
    n_qubits: Mapped[int] = mapped_column(Integer)
    n_edges: Mapped[int] = mapped_column(Integer)
    penalty: Mapped[float] = mapped_column(Float)
    seed: Mapped[int | None] = mapped_column(Integer)
    params: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict)
    problem: Mapped[dict[str, Any]] = mapped_column(JSON)  # GraphProblem.to_dict()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    runs: Mapped[list[Run]] = relationship(back_populates="instance", cascade="all, delete-orphan")
    optimum: Mapped[Optimum | None] = relationship(
        back_populates="instance", cascade="all, delete-orphan"
    )

    __table_args__ = (Index("ix_instances_kind_qubits", "kind", "n_qubits"),)


class SolverConfig(Base):
    __tablename__ = "solver_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    solver: Mapped[str] = mapped_column(String(60))
    config: Mapped[dict[str, Any]] = mapped_column(JSON)
    config_hash: Mapped[str] = mapped_column(String(32))

    __table_args__ = (UniqueConstraint("solver", "config_hash", name="uq_solver_config"),)


class Run(Base):
    __tablename__ = "runs"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    instance_id: Mapped[str] = mapped_column(ForeignKey("instances.id", ondelete="CASCADE"))
    solver_config_id: Mapped[int] = mapped_column(ForeignKey("solver_configs.id"))
    benchmark_id: Mapped[str | None] = mapped_column(
        ForeignKey("benchmarks.id", ondelete="CASCADE"), nullable=True
    )
    seed: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(
        String(20)
    )  # queued|running|succeeded|failed|cancelled|timeout
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    wall_time_s: Mapped[float | None] = mapped_column(Float)
    bitstring: Mapped[str | None] = mapped_column(Text)
    objective: Mapped[float | None] = mapped_column(Float)
    feasible: Mapped[bool | None] = mapped_column(Boolean)
    approx_ratio: Mapped[float | None] = mapped_column(Float)
    success_prob: Mapped[float | None] = mapped_column(Float)
    depth: Mapped[int | None] = mapped_column(Integer)
    two_qubit_gates: Mapped[int | None] = mapped_column(Integer)
    n_evals: Mapped[int | None] = mapped_column(Integer)
    result_status: Mapped[str | None] = mapped_column(String(20))  # solver's own status
    extras: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    distribution: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    metrics: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    error: Mapped[str | None] = mapped_column(Text)

    instance: Mapped[Instance] = relationship(back_populates="runs")
    solver_config: Mapped[SolverConfig] = relationship()
    trace: Mapped[list[RunTrace]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="RunTrace.iteration"
    )

    __table_args__ = (
        Index("ix_runs_instance", "instance_id"),
        Index("ix_runs_solver_config", "solver_config_id"),
        Index("ix_runs_benchmark", "benchmark_id"),
        Index("ix_runs_status", "status"),
    )


class RunTrace(Base):
    __tablename__ = "run_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    run_id: Mapped[str] = mapped_column(ForeignKey("runs.id", ondelete="CASCADE"))
    iteration: Mapped[int] = mapped_column(Integer)
    value: Mapped[float] = mapped_column(Float)
    elapsed_s: Mapped[float] = mapped_column(Float)

    run: Mapped[Run] = relationship(back_populates="trace")

    __table_args__ = (Index("ix_run_traces_run", "run_id", "iteration"),)


class Benchmark(Base):
    __tablename__ = "benchmarks"

    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    name: Mapped[str] = mapped_column(String(120))
    config_yaml: Mapped[str] = mapped_column(Text)
    config_hash: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(20))  # queued|running|completed|failed|cancelled
    results_dir: Mapped[str | None] = mapped_column(Text)
    n_tasks: Mapped[int | None] = mapped_column(Integer)
    n_completed: Mapped[int] = mapped_column(Integer, default=0)
    n_failed: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    __table_args__ = (Index("ix_benchmarks_config_hash", "config_hash"),)


class Optimum(Base):
    __tablename__ = "optima"

    instance_id: Mapped[str] = mapped_column(
        ForeignKey("instances.id", ondelete="CASCADE"), primary_key=True
    )
    solver: Mapped[str] = mapped_column(String(60))
    objective: Mapped[float] = mapped_column(Float)
    bitstring: Mapped[str | None] = mapped_column(Text)
    proven_optimal: Mapped[bool] = mapped_column(Boolean)
    optimal_bitstrings: Mapped[list[Any] | None] = mapped_column(JSON)
    n_optimal: Mapped[int | None] = mapped_column(Integer)
    ground_energy: Mapped[float | None] = mapped_column(Float)
    mean_energy: Mapped[float | None] = mapped_column(Float)
    penalty_valid: Mapped[bool | None] = mapped_column(Boolean)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    instance: Mapped[Instance] = relationship(back_populates="optimum")
