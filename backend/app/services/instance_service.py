"""Problem instances: generate, store, export, delete (B-07)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import numpy as np
from sqlalchemy.orm import Session, sessionmaker

from app.config import REPO_ROOT, Settings
from app.db.models import Instance, Optimum
from app.db.repositories import InstanceRepo, OptimumRepo
from app.db.session import session_scope
from app.errors import NotFoundError, UnprocessableError
from app.schemas.instances import (
    CreateInstanceRequest,
    P1Source,
    P2Source,
    SyntheticSource,
    UploadSource,
)
from app.services.data_service import DataService
from core.problems.base import GraphProblem, problem_from_dict
from core.problems.penalty import with_penalty

OPTIMUM_AUTO_MAX_QUBITS = 60


class InstanceService:
    def __init__(
        self, settings: Settings, session_factory: sessionmaker[Session], data: DataService
    ):
        self.settings = settings
        self.sf = session_factory
        self.data = data

    # ------------------------------------------------------------------ build

    def _build(
        self, req: CreateInstanceRequest
    ) -> tuple[GraphProblem, str, dict[str, Any], str | None, int | None]:
        spec = req.spec
        if isinstance(spec, SyntheticSource):
            from core.problems.synthetic import synthetic_problem  # noqa: PLC0415

            problem = synthetic_problem(
                spec.kind, spec.family, spec.n, seed=spec.seed, weights=spec.weights, **spec.params
            )
            return problem, "synthetic", spec.model_dump(), None, spec.seed
        if isinstance(spec, P1Source):
            return self._build_p1(spec)
        if isinstance(spec, P2Source):
            return self._build_p2(spec)
        assert isinstance(spec, UploadSource)
        try:
            problem = problem_from_dict(spec.instance)
        except (KeyError, TypeError, ValueError) as exc:
            raise UnprocessableError(f"invalid instance document: {exc}") from exc
        return problem, "upload", {}, None, None

    def _build_p1(
        self, spec: P1Source
    ) -> tuple[GraphProblem, str, dict[str, Any], str | None, int | None]:
        from core.orbital import ScreeningConfig, screen  # noqa: PLC0415
        from core.problems.collision_avoidance import (  # noqa: PLC0415
            P1Config,
            build_collision_avoidance,
        )
        from core.problems.cost_model import CostModel  # noqa: PLC0415

        catalog = self.data.catalog(spec.snapshot_id)
        ref = catalog.reference_epoch
        assert ref is not None
        screening = screen(
            catalog,
            ScreeningConfig(
                start=ref.replace(microsecond=0),
                duration_hours=spec.window_hours,
                threshold_km=spec.screening_km,
                step_s=spec.step_s,
            ),
        )
        problem = build_collision_avoidance(
            screening,
            catalog,
            P1Config(
                cost_model=CostModel(fuel_jitter=spec.fuel_jitter, seed=spec.cost_seed),
                target_qubits=spec.target_qubits,
                extraction=spec.extraction,
                extraction_seed=spec.seed,
            ),
            snapshot_id=spec.snapshot_id,
        )
        return problem, "real", spec.model_dump(), spec.snapshot_id, spec.seed

    def _build_p2(
        self, spec: P2Source
    ) -> tuple[GraphProblem, str, dict[str, Any], str | None, int | None]:
        from core.orbital import load_ground_stations  # noqa: PLC0415
        from core.problems.docking import (  # noqa: PLC0415
            P2Config,
            SlotAvailability,
            build_docking_schedule,
        )
        from core.problems.scenarios import generate_vehicles, load_docking_config  # noqa: PLC0415

        config = load_docking_config(REPO_ROOT / "configs" / "docking_ports.yaml")
        if spec.require_ground_contact:
            config = config.model_copy(
                update={
                    "arrival_constraints": config.arrival_constraints.model_copy(
                        update={"require_ground_contact": True}
                    )
                }
            )
        if spec.snapshot_id:
            station = self.data.catalog(spec.snapshot_id).get(config.station.norad_id)
            if station is None:
                raise UnprocessableError(
                    f"station {config.station.norad_id} not in {spec.snapshot_id}"
                )
            availability = SlotAvailability.from_orbit(
                config,
                station.tle,
                station.tle.epoch.replace(second=0, microsecond=0),
                load_ground_stations(REPO_ROOT / "configs" / "ground_stations.yaml"),
            )
        else:
            availability = SlotAvailability.unconstrained(config, datetime(2026, 1, 1, tzinfo=UTC))
        problem = build_docking_schedule(
            config,
            generate_vehicles(config, spec.vehicles, spec.seed),
            availability,
            P2Config(target_qubits=spec.target_qubits),
            provenance={"vehicle_seed": spec.seed},
        )
        return problem, "docking", spec.model_dump(), spec.snapshot_id, spec.seed

    # ------------------------------------------------------------------ CRUD

    def create(self, req: CreateInstanceRequest) -> tuple[Instance, bool]:
        problem, source, params, snapshot_id, seed = self._build(req)
        if req.penalty_multiplier is not None:
            problem = with_penalty(problem, req.penalty_multiplier * problem.penalty_lower_bound())
        with session_scope(self.sf) as s:
            row, created = InstanceRepo(s).add_or_get(
                problem, source=source, params=params, snapshot_id=snapshot_id, seed=seed
            )
        if req.compute_optimum and problem.n_qubits <= OPTIMUM_AUTO_MAX_QUBITS:
            self.ensure_optimum(row.id)
        return self.get(row.id), created

    def get(self, instance_id: str) -> Instance:
        with session_scope(self.sf) as s:
            row = InstanceRepo(s).get(instance_id)
            if row is None:
                raise NotFoundError(f"instance {instance_id} not found")
            _ = row.optimum  # load before the session closes
            return row

    def problem(self, instance_id: str) -> GraphProblem:
        return problem_from_dict(self.get(instance_id).problem)

    def list(self, **filters: Any) -> tuple[list[Instance], int]:
        with session_scope(self.sf) as s:
            return InstanceRepo(s).list(**filters)

    def delete(self, instance_id: str) -> None:
        with session_scope(self.sf) as s:
            repo = InstanceRepo(s)
            row = repo.get(instance_id)
            if row is None:
                raise NotFoundError(f"instance {instance_id} not found")
            active = [r.id for r in row.runs if r.status in ("queued", "running")]
            if active:
                from app.errors import ConflictError  # noqa: PLC0415

                raise ConflictError(f"instance has active runs: {active[:5]}")
            repo.delete(row)

    # ------------------------------------------------------------------ derived

    def ensure_optimum(self, instance_id: str, *, force: bool = False) -> Optimum:
        from core.benchmark.optima import compute_optimum  # noqa: PLC0415

        with session_scope(self.sf) as s:
            existing = OptimumRepo(s).get(instance_id)
            if existing is not None and not force:
                return existing
        entry = compute_optimum(self.problem(instance_id), time_limit_s=120.0)
        row = Optimum(
            instance_id=instance_id,
            solver=entry.solver,
            objective=entry.objective,
            bitstring=entry.bitstring,
            proven_optimal=entry.proven_optimal,
            optimal_bitstrings=entry.optimal_bitstrings,
            n_optimal=entry.n_optimal,
            ground_energy=entry.ground_energy,
            mean_energy=entry.mean_energy,
            penalty_valid=entry.penalty_valid,
            computed_at=entry.computed_at,
        )
        with session_scope(self.sf) as s:
            return OptimumRepo(s).upsert(row)

    def optimum_entry(self, instance_id: str) -> Any:
        """The optimum as a ``core.benchmark.optima.OptimumEntry`` (for run metrics)."""
        from core.benchmark.optima import OptimumEntry  # noqa: PLC0415

        row = self.ensure_optimum(instance_id)
        problem = self.problem(instance_id)
        return OptimumEntry(
            instance_id=instance_id,
            sense=problem.sense,
            n_qubits=problem.n_qubits,
            objective=row.objective,
            solver=row.solver,
            proven_optimal=row.proven_optimal,
            bitstring=row.bitstring,
            optimal_bitstrings=row.optimal_bitstrings,
            n_optimal=row.n_optimal,
            ground_energy=row.ground_energy,
            mean_energy=row.mean_energy,
            penalty_valid=row.penalty_valid,
            wall_time_s=0.0,
            computed_at=row.computed_at,
        )

    def qubo(self, instance_id: str) -> dict[str, Any]:
        problem = self.problem(instance_id)
        q, ising = problem.qubo, problem.ising
        rows, cols = np.nonzero(q.quadratic)
        return {
            "instance_id": instance_id,
            "n_qubits": problem.n_qubits,
            "labels": problem.labels(),
            "offset": q.offset,
            "linear": q.linear.tolist(),
            "quadratic": [
                (int(a), int(b), float(q.quadratic[a, b])) for a, b in zip(rows, cols, strict=True)
            ],
            "ising_offset": ising.offset,
            "ising_terms": [(list(t), c) for t, c in ising.terms()],
            "penalty": problem.penalty,
        }
