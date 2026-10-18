"""The committed sample snapshots are intact and load end-to-end without network (D-03)."""

import numpy as np
import pytest

from core.ingestion import Catalog, ObjectType, OrbitRegime, SnapshotStore, load_horizons_vectors
from tests import fixtures as fx


@pytest.mark.parametrize("snapshot_id", fx.ALL_SNAPSHOTS)
def test_fixture_snapshot_integrity(fixture_store: SnapshotStore, snapshot_id: str) -> None:
    assert fixture_store.verify(snapshot_id) == []


def test_fixture_listing_matches_index(fixture_store: SnapshotStore) -> None:
    assert {m.id for m in fixture_store.list()} == set(fx.ALL_SNAPSHOTS)


def test_omm_snapshot_includes_ids_tle_cannot_carry(fixture_store: SnapshotStore) -> None:
    omm = Catalog.from_snapshot(fixture_store, fx.STATIONS)
    tle = Catalog.from_snapshot(fixture_store, fx.STATIONS_TLE)
    omm_ids = {o.norad_id for o in omm}
    tle_ids = {o.norad_id for o in tle}
    assert tle_ids < omm_ids
    assert all(i > 99_999 for i in omm_ids - tle_ids)
    assert 25544 in tle_ids


def test_omm_and_tle_give_identical_propagation(fixture_store: SnapshotStore) -> None:
    omm = Catalog.from_snapshot(fixture_store, fx.STATIONS).get(25544)
    tle = Catalog.from_snapshot(fixture_store, fx.STATIONS_TLE).get(25544)
    assert omm is not None and tle is not None
    a, b = omm.tle.to_satrec(), tle.tle.to_satrec()
    for minutes in (0, 90, 720):
        fr = a.jdsatepochF + minutes / 1440
        _, ra, _ = a.sgp4(a.jdsatepoch, fr)
        _, rb, _ = b.sgp4(b.jdsatepoch, fr)
        assert np.linalg.norm(np.subtract(ra, rb)) < 1e-3  # km


def test_visual_catalog_has_payloads_and_rocket_bodies(fixture_store: SnapshotStore) -> None:
    catalog = Catalog.from_snapshot(fixture_store, fx.VISUAL)
    types = {o.object_type for o in catalog}
    assert {ObjectType.PAYLOAD, ObjectType.ROCKET_BODY} <= types
    bodies = catalog.filter(object_types=[ObjectType.ROCKET_BODY])
    assert 0 < len(bodies) < len(catalog)
    assert all("R/B" in o.name for o in bodies)


def test_debris_catalog(fixture_store: SnapshotStore) -> None:
    catalog = Catalog.from_snapshot(fixture_store, fx.COSMOS_1408)
    assert len(catalog) > 0
    assert {o.object_type for o in catalog} == {ObjectType.DEBRIS}


def test_starlink_sample_is_one_dense_leo_shell(fixture_store: SnapshotStore) -> None:
    catalog = Catalog.from_snapshot(fixture_store, fx.STARLINK_SAMPLE)
    assert len(catalog) == 120
    incs = [o.tle.inclination_deg for o in catalog]
    perigees = [o.tle.perigee_alt_km for o in catalog]
    assert max(incs) - min(incs) < 1.0
    assert max(perigees) - min(perigees) <= 10.0
    assert {o.regime for o in catalog} == {OrbitRegime.LEO}
    assert all(o.name.startswith("STARLINK") for o in catalog)


def test_every_fixture_object_propagates(fixture_store: SnapshotStore) -> None:
    for snapshot_id in (fx.STATIONS, fx.VISUAL, fx.COSMOS_1408, fx.STARLINK_SAMPLE):
        for obj in Catalog.from_snapshot(fixture_store, snapshot_id):
            sat = obj.tle.to_satrec()
            err, _, _ = sat.sgp4(sat.jdsatepoch, sat.jdsatepochF)
            assert err == 0, (snapshot_id, obj.name)


def test_horizons_iss_brackets_iss_tle_epoch(fixture_store: SnapshotStore) -> None:
    vectors = load_horizons_vectors(fixture_store, fx.HORIZONS_ISS)
    iss = Catalog.from_snapshot(fixture_store, fx.STATIONS).get(25544)
    assert iss is not None
    assert vectors[0].epoch < iss.tle.epoch < vectors[-1].epoch
    manifest = fixture_store.get(fx.HORIZONS_ISS)
    assert manifest.extras["frame"] == "ICRF"
    assert manifest.extras["time_scale"] == "UT"
