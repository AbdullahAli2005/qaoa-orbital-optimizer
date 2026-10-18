from datetime import timedelta

import pytest

from core.ingestion.cache import RequestInfo, SnapshotStore
from core.ingestion.catalog import Catalog, ObjectType, OrbitRegime, classify, regime
from core.ingestion.errors import SnapshotError
from core.ingestion.tle import parse_tle
from tests.unit.test_tle import ISS_L1, ISS_L2, OLD_L1, OLD_L2

ISS = parse_tle(ISS_L1, ISS_L2, "ISS (ZARYA)")
OLD_ISS = parse_tle(OLD_L1, OLD_L2, "ISS (ZARYA)")


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("COSMOS 1408 DEB", ObjectType.DEBRIS),
        ("FENGYUN 1C DEB", ObjectType.DEBRIS),
        ("SL-16 R/B", ObjectType.ROCKET_BODY),
        ("CZ-4B R/B", ObjectType.ROCKET_BODY),
        ("ISS (ZARYA)", ObjectType.PAYLOAD),
        ("DEBUT", ObjectType.PAYLOAD),  # "DEB" only as a whole word
        ("25544", ObjectType.UNKNOWN),
    ],
)
def test_classify_by_name(name: str, expected: ObjectType) -> None:
    assert classify(ISS.model_copy(update={"name": name})) is expected


def test_classify_prefers_omm_hint() -> None:
    hinted = ISS.model_copy(update={"name": "SOMETHING DEB", "object_type_hint": "ROCKET BODY"})
    assert classify(hinted) is ObjectType.ROCKET_BODY


def test_regimes() -> None:
    assert regime(ISS) is OrbitRegime.LEO
    geo = ISS.model_copy(update={"mean_motion_rev_per_day": 1.0027})
    assert regime(geo) is OrbitRegime.GEO
    gps = ISS.model_copy(update={"mean_motion_rev_per_day": 2.0056})
    assert regime(gps) is OrbitRegime.MEO
    molniya = ISS.model_copy(update={"mean_motion_rev_per_day": 2.0, "eccentricity": 0.74})
    assert regime(molniya) is OrbitRegime.HEO


def test_catalog_keeps_newest_epoch_per_object() -> None:
    catalog = Catalog.from_tles([ISS, OLD_ISS])
    assert len(catalog) == 1
    obj = catalog.get(25544)
    assert obj is not None and obj.tle.epoch == ISS.epoch
    catalog = Catalog.from_tles([OLD_ISS, ISS])
    assert catalog.get(25544).tle.epoch == ISS.epoch  # type: ignore[union-attr]


def test_filter_by_age_uses_reference_epoch_not_wall_clock() -> None:
    stale = ISS.model_copy(update={"norad_id": 1, "epoch": ISS.epoch - timedelta(days=10)})
    catalog = Catalog.from_tles([ISS, stale])
    assert catalog.reference_epoch == ISS.epoch
    assert [o.norad_id for o in catalog.filter(max_age_days=3)] == [25544]


def test_catalog_from_snapshot_rejects_non_tle_formats(store: SnapshotStore) -> None:
    m = store.save(
        "horizons", "x", {"vectors.csv": b"a"}, fmt="horizons_vectors", request=RequestInfo(url="u")
    )
    with pytest.raises(SnapshotError, match="not TLE"):
        Catalog.from_snapshot(store, m.id)


def test_to_records_shape() -> None:
    (row,) = Catalog.from_tles([ISS]).to_records()
    assert row["norad_id"] == 25544
    assert row["object_type"] == "payload"
    assert row["regime"] == "leo"
    assert set(row) >= {"epoch", "perigee_alt_km", "apogee_alt_km", "inclination_deg"}
