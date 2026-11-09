from datetime import UTC, datetime
from itertools import combinations

import pytest

from app.config import REPO_ROOT
from core.ingestion import Catalog, SnapshotStore
from core.orbital import load_ground_stations
from core.problems import (
    DockingConfig,
    P2Config,
    SlotAvailability,
    build_docking_schedule,
    generate_candidates,
    generate_vehicles,
    load_docking_config,
    schedule,
    validate_penalty,
)
from core.problems.docking import Candidate, conflict_graph, conflict_reason
from core.problems.scenarios import Vehicle
from tests import fixtures as fx

START = datetime(2026, 10, 18, tzinfo=UTC)


@pytest.fixture(scope="module")
def config() -> DockingConfig:
    return load_docking_config(REPO_ROOT / "configs" / "docking_ports.yaml")


def cand(vehicle: str, port: str, corridor: str, start: int, end: int) -> Candidate:
    return Candidate(
        vehicle=vehicle,
        kind="cargo",
        port=port,
        corridor=corridor,
        start_slot=start,
        end_slot=end,
        priority=5,
        weight=5.0,
    )


def test_config(config: DockingConfig) -> None:
    assert config.n_slots == 32
    assert {p.name for p in config.ports} == {"fwd", "zenith", "nadir", "aft"}
    assert config.arrival_constraints.arrival_window_minutes == 15
    with pytest.raises(ValueError, match="unique"):
        DockingConfig.model_validate(config.model_dump() | {"ports": [config.ports[0]] * 2})


def test_vehicle_generator_is_seeded_and_fits_horizon(config: DockingConfig) -> None:
    vs = generate_vehicles(config, 8, seed=3)
    assert vs == generate_vehicles(config, 8, seed=3) != generate_vehicles(config, 8, seed=4)
    assert len({v.id for v in vs}) == 8
    for v in vs:
        spec = config.vehicle_classes[v.kind]
        assert spec.priority[0] <= v.priority <= spec.priority[1]
        assert spec.dwell_slots[0] <= v.dwell_slots <= spec.dwell_slots[1]
        assert spec.window_slots[0] <= v.latest_slot - v.earliest_slot + 1 <= spec.window_slots[1]
        assert v.latest_slot + v.dwell_slots <= config.n_slots
        assert v.synthetic
    with pytest.raises(ValueError):
        generate_vehicles(config, 0, seed=1)


def test_candidates_compatibility_and_weights(config: DockingConfig) -> None:
    crew = Vehicle(
        id="CR1", kind="crew", priority=10, dwell_slots=4, earliest_slot=2, latest_slot=4
    )
    cargo = Vehicle(
        id="CA1", kind="cargo", priority=4, dwell_slots=3, earliest_slot=0, latest_slot=1
    )
    cands, rejected = generate_candidates(
        config, [crew, cargo], SlotAvailability.unconstrained(config, START)
    )
    crew_ports = {c.port for c in cands if c.vehicle == "CR1"}
    assert crew_ports == {"fwd", "zenith"}  # crew can't use nadir/aft
    assert len([c for c in cands if c.vehicle == "CR1"]) == 2 * 3
    assert len([c for c in cands if c.vehicle == "CA1"]) == 4 * 2
    assert rejected == {"port_incompatible": 2 * 3}
    first = next(c for c in cands if c.vehicle == "CR1" and c.start_slot == 2)
    last = next(c for c in cands if c.vehicle == "CR1" and c.start_slot == 4)
    assert first.weight == pytest.approx(10 * 1.1) and last.weight == pytest.approx(10.0)
    assert first.end_slot == 6


def test_lighting_and_ground_rules(config: DockingConfig) -> None:
    v = Vehicle(id="CA1", kind="cargo", priority=4, dwell_slots=2, earliest_slot=0, latest_slot=3)
    n = config.n_slots
    avail = SlotAvailability(
        start=START,
        slot_minutes=90,
        sunlit_fraction=tuple([0.0, 1.0, 0.4, 1.0] + [1.0] * (n - 4)),
        ground_contact_fraction=tuple([1.0, 0.0, 1.0, 0.0] + [0.0] * (n - 4)),
    )
    cands, rejected = generate_candidates(config, [v], avail)
    assert {c.start_slot for c in cands} == {1, 3}
    assert rejected["lighting"] == 4 * 2
    strict = config.model_copy(
        update={
            "arrival_constraints": config.arrival_constraints.model_copy(
                update={"require_ground_contact": True}
            )
        }
    )
    cands, rejected = generate_candidates(strict, [v], avail)
    assert cands == [] and rejected["no_ground_contact"] == 4 * 2


def test_conflict_rules(config: DockingConfig) -> None:
    assert config.port_turnaround_slots == 1 and config.corridor_separation_slots == 2
    a = cand("A", "fwd", "v-bar", 2, 5)
    assert conflict_reason(a, cand("A", "aft", "v-bar-aft", 20, 22), config) == "same_vehicle"
    assert (
        conflict_reason(a, cand("B", "fwd", "v-bar", 5, 8), config) == "port_overlap"
    )  # turnaround
    assert conflict_reason(a, cand("B", "fwd", "v-bar", 6, 8), config) is None
    assert (
        conflict_reason(
            cand("A", "zenith", "r-bar", 3, 9), cand("B", "nadir", "r-bar", 4, 6), config
        )
        == "corridor"
    )
    assert (
        conflict_reason(
            cand("A", "zenith", "r-bar", 3, 9), cand("B", "nadir", "r-bar", 5, 7), config
        )
        is None
    )
    g = conflict_graph([a, cand("B", "fwd", "v-bar", 5, 8)], config)
    assert g.edges[0, 1]["reason"] == "port_overlap" and g.nodes[0]["label"] == "A@fwd:t2"


def test_optimal_schedule_respects_every_rule(config: DockingConfig) -> None:
    vehicles = generate_vehicles(config, 3, seed=1)
    problem = build_docking_schedule(
        config, vehicles, SlotAvailability.unconstrained(config, START), P2Config(target_qubits=18)
    )
    assert problem.n_qubits <= 18 and problem.metadata["source"] == "synthetic"
    report = validate_penalty(problem)
    assert report.valid
    rows = schedule(problem, report.optimal_bitstrings[0])  # type: ignore[index]
    assert rows == sorted(rows, key=lambda r: (r["start_slot"], r["port"]))
    assert len({r["vehicle"] for r in rows}) == len(rows)
    chosen = [
        cand(
            r["vehicle"],
            r["port"],
            next(p.corridor for p in config.ports if p.name == r["port"]),
            r["start_slot"],
            r["end_slot"],
        )
        for r in rows
    ]
    for x, y in combinations(chosen, 2):
        assert conflict_reason(x, y, config) is None
    assert sum(r["weight"] for r in rows) == pytest.approx(report.constrained_optimum)


def test_availability_from_real_iss_orbit(config: DockingConfig) -> None:
    iss = Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.STATIONS).get(25544)
    assert iss is not None
    stations = load_ground_stations(REPO_ROOT / "configs" / "ground_stations.yaml")
    start = iss.tle.epoch.replace(second=0, microsecond=0)
    avail = SlotAvailability.from_orbit(config, iss.tle, start, stations)
    assert avail.source == "orbit" and avail.n_slots == config.n_slots
    sun = avail.sunlit_fraction
    assert all(0 <= s <= 1 for s in sun) and all(0 <= g <= 1 for g in avail.ground_contact_fraction)
    # The 15-min arrival window drifts across the ~93-min orbit: some slots pass, some fail.
    assert 0 < sum(s >= 0.5 for s in sun) < len(sun)
    assert any(g > 0 for g in avail.ground_contact_fraction)
    problem = build_docking_schedule(config, generate_vehicles(config, 3, seed=1), avail)
    assert problem.metadata["source"] == "real+synthetic"
    assert problem.metadata["rejected_candidates"].get("lighting", 0) > 0
