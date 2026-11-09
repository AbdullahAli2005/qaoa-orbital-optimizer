from datetime import UTC, datetime, timedelta

import pytest

from core.ingestion import Catalog, ObjectType, SnapshotStore
from core.ingestion.catalog import CatalogObject
from core.orbital.conjunction import (
    ConjunctionEvent,
    ScreeningConfig,
    ScreeningResult,
    ScreeningStats,
    screen,
)
from core.problems import CostModel, P1Config, build_collision_avoidance, full_assignment
from core.problems.base import ProblemBuildError
from core.problems.penalty import validate_penalty
from tests import fixtures as fx

T0 = datetime(2026, 10, 18, 12, tzinfo=UTC)


@pytest.fixture(scope="module")
def objects() -> dict[str, list[CatalogObject]]:
    store = SnapshotStore(fx.SNAPSHOTS_DIR)
    visual = Catalog.from_snapshot(store, fx.VISUAL)
    return {
        "payload": [o for o in visual if o.object_type is ObjectType.PAYLOAD][:6],
        "rocket": [o for o in visual if o.object_type is ObjectType.ROCKET_BODY][:2],
        "debris": list(Catalog.from_snapshot(store, fx.COSMOS_1408))[:1],
        "stations": list(Catalog.from_snapshot(store, fx.STATIONS)),
        "starlink": list(Catalog.from_snapshot(store, fx.STARLINK_SAMPLE))[:2],
    }


def event(
    a: CatalogObject, b: CatalogObject, miss: float = 1.0, pc: float = 1e-5, hours: float = 1.0
) -> ConjunctionEvent:
    lo, hi = sorted((a, b), key=lambda o: o.norad_id)
    return ConjunctionEvent(
        primary_norad=lo.norad_id,
        secondary_norad=hi.norad_id,
        primary_name=lo.name,
        secondary_name=hi.name,
        tca=T0 + timedelta(hours=hours),
        miss_distance_km=miss,
        relative_speed_km_s=10.0,
        radial_km=0.0,
        in_track_km=miss,
        cross_track_km=0.0,
        primary_age_days=0.1,
        secondary_age_days=0.1,
        sigma_km=1.4,
        pc=pc,
        risk_score=0.5,
        risk_level="medium",
    )


def result(events: list[ConjunctionEvent]) -> ScreeningResult:
    zeros = dict.fromkeys(
        (
            "n_objects",
            "n_objects_after_altitude_filter",
            "n_pairs_total",
            "n_pairs_altitude_overlap",
            "n_candidate_pairs",
            "n_encounters",
            "n_events",
            "n_co_orbiting",
            "n_propagation_failures",
        ),
        0,
    )
    return ScreeningResult(
        config=ScreeningConfig(start=T0),
        events=events,
        co_orbiting=[],
        propagation_errors={},
        stats=ScreeningStats(**zeros, screening_radius_km=0.0, runtime_s=0.0),
    )


def catalog_of(*groups: list[CatalogObject]) -> Catalog:
    return Catalog([o for g in groups for o in g])


# --------------------------------------------------------------------------- cost model


def test_cost_model_classes(objects: dict[str, list[CatalogObject]]) -> None:
    model = CostModel(fuel_jitter=0.0)
    by_name = {o.name: o for o in objects["stations"]}
    assert model.mass_class(by_name["ISS (ZARYA)"]) == "station"
    assert model.mass_class(by_name["SOYUZ-MS 29"]) == "visiting_vehicle"
    assert model.mass_class(objects["starlink"][0]) == "constellation"
    assert model.mass_class(objects["rocket"][0]) == "inert"
    assert model.mass_class(objects["debris"][0]) == "inert"
    iss = model.evaluate(by_name["ISS (ZARYA)"])
    assert iss.maneuverable and iss.cost == pytest.approx(20.0 * iss.altitude_factor)
    assert iss.altitude_factor == pytest.approx(
        by_name["ISS (ZARYA)"].tle.mean_motion_rev_per_day / 15.2
    )
    inert = model.evaluate(objects["rocket"][0])
    assert not inert.maneuverable and inert.cost == float("inf")
    override = CostModel(non_maneuverable_ids=frozenset({objects["starlink"][0].norad_id}))
    assert not override.evaluate(objects["starlink"][0]).maneuverable


def test_fuel_jitter_is_seeded_and_bounded(objects: dict[str, list[CatalogObject]]) -> None:
    sat = objects["starlink"][0]
    a = CostModel(fuel_jitter=0.2, seed=1).evaluate(sat)
    assert a == CostModel(fuel_jitter=0.2, seed=1).evaluate(sat)
    assert a != CostModel(fuel_jitter=0.2, seed=2).evaluate(sat)
    assert 0.8 <= a.fuel_factor <= 1.2


# --------------------------------------------------------------------------- builder


def test_forced_variables_and_reduction(objects: dict[str, list[CatalogObject]]) -> None:
    a, b, c, e, f = objects["payload"][:5]
    rb, (debris,) = objects["rocket"][0], objects["debris"]
    events = [
        event(a, rb),
        event(rb, debris),
        event(a, e),
        event(b, c),
        event(c, f),
        event(b, c, miss=0.5, hours=3),
    ]  # repeated encounter of the same pair
    catalog = catalog_of(objects["payload"], objects["rocket"], objects["debris"])
    model = CostModel(fuel_jitter=0.0)
    p = build_collision_avoidance(result(events), catalog, P1Config(cost_model=model))

    meta = p.metadata
    assert meta["forced_maneuvers"] == [a.norad_id]
    assert meta["forced_idle"] == [e.norad_id]
    assert meta["non_maneuverable"] == sorted([rb.norad_id, debris.norad_id])
    assert meta["unresolvable_pairs"] == [sorted([rb.norad_id, debris.norad_id])]
    assert meta["variables"] == sorted([b.norad_id, c.norad_id, f.norad_id])
    assert p.n_qubits == 3 and p.n_edges == 2
    assert p.constant == pytest.approx(model.evaluate(a).cost)
    i_b, i_c = meta["variables"].index(b.norad_id), meta["variables"].index(c.norad_id)
    edge = p.graph.edges[i_b, i_c]
    assert edge["n_events"] == 2 and edge["min_miss_km"] == 0.5
    assert p.graph.nodes[i_c]["norad_id"] == c.norad_id and p.graph.nodes[i_c]["label"] == c.name

    report = validate_penalty(p)
    assert report.valid
    plan = full_assignment(p, report.optimal_bitstrings[0])  # type: ignore[index]
    assert plan[a.norad_id] == 1 and plan[e.norad_id] == 0
    assert plan[rb.norad_id] == 0 and plan[debris.norad_id] == 0
    # every resolvable event has at least one maneuvering object
    for ev in events:
        if {ev.primary_norad, ev.secondary_norad} != {rb.norad_id, debris.norad_id}:
            assert plan[ev.primary_norad] or plan[ev.secondary_norad]


def test_event_filters(objects: dict[str, list[CatalogObject]]) -> None:
    a, b, c = objects["payload"][:3]
    catalog = catalog_of(objects["payload"])
    events = [event(a, b, miss=2.0, pc=1e-3), event(b, c, miss=8.0, pc=1e-9)]
    assert build_collision_avoidance(result(events), catalog).n_edges == 2
    assert build_collision_avoidance(result(events), catalog, P1Config(max_miss_km=5)).n_edges == 1
    assert build_collision_avoidance(result(events), catalog, P1Config(min_pc=1e-6)).n_edges == 1


def test_build_errors(objects: dict[str, list[CatalogObject]]) -> None:
    a = objects["payload"][0]
    rb = objects["rocket"][0]
    catalog = catalog_of(objects["payload"], objects["rocket"])
    with pytest.raises(ProblemBuildError, match="no conjunction events"):
        build_collision_avoidance(result([]), catalog)
    with pytest.raises(ProblemBuildError, match="no decision variables"):
        build_collision_avoidance(result([event(a, rb)]), catalog)
    stranger = objects["starlink"][0]
    with pytest.raises(ProblemBuildError, match="not in the catalog"):
        build_collision_avoidance(result([event(a, stranger)]), catalog)


def test_real_starlink_instance_with_extraction() -> None:
    store = SnapshotStore(fx.SNAPSHOTS_DIR)
    catalog = Catalog.from_snapshot(store, fx.STARLINK_SAMPLE)
    assert catalog.reference_epoch is not None
    screening = screen(
        catalog,
        ScreeningConfig(start=catalog.reference_epoch.replace(microsecond=0), duration_hours=12),
    )
    full = build_collision_avoidance(screening, catalog)
    assert full.n_qubits > 12 and full.metadata["extraction"] is None
    assert full.metadata["source"] == "real" and full.metadata["snapshot_id"] == fx.STARLINK_SAMPLE
    for strategy in ("bfs", "dense"):
        small = build_collision_avoidance(
            screening, catalog, P1Config(target_qubits=10, extraction=strategy)
        )
        assert small.n_qubits <= 10 and small.metadata["extraction"]["strategy"] == strategy
        assert all(small.graph.degree[i] > 0 for i in small.graph.nodes)
        assert validate_penalty(small).valid
