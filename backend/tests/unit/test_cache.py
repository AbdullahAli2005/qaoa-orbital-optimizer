from datetime import UTC, date, datetime

import pytest

from core.ingestion.cache import (
    RequestInfo,
    SnapshotStore,
    make_snapshot_id,
    parse_snapshot_id,
    slugify,
)
from core.ingestion.errors import (
    SnapshotError,
    SnapshotExistsError,
    SnapshotIntegrityError,
    SnapshotNotFoundError,
)

REQ = RequestInfo(url="https://example.test/gp", params={"GROUP": "stations"})
T0 = datetime(2026, 10, 18, 12, 0, tzinfo=UTC)


def save(store: SnapshotStore, group: str = "stations", content: bytes = b"data", **kw):  # type: ignore[no-untyped-def]
    return store.save(
        "celestrak",
        group,
        {"gp.tle": content},
        fmt="tle",
        request=REQ,
        fetched_at=kw.pop("fetched_at", T0),
        **kw,
    )


def test_id_round_trip() -> None:
    snap_id = make_snapshot_id("celestrak", "cosmos-1408-debris", date(2026, 10, 18))
    assert snap_id == "snap_2026-10-18_celestrak_cosmos-1408-debris"
    assert parse_snapshot_id(snap_id) == ("celestrak", "cosmos-1408-debris", date(2026, 10, 18))


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "snap_2026-10-18_celestrak",
        "snapshot_2026-10-18_a_b",
        "snap_2026-13-01_a_b",
        "snap_2026-10-18_Cel_b",
        "snap_2026-10-18_a_../../etc",
    ],
)
def test_malformed_ids_rejected(bad: str) -> None:
    with pytest.raises(SnapshotNotFoundError):
        parse_snapshot_id(bad)


def test_slugify() -> None:
    assert slugify("Cosmos 1408 Debris") == "cosmos-1408-debris"
    assert slugify("ISS/20261017T0000") == "iss-20261017t0000"
    with pytest.raises(SnapshotError):
        slugify("!!!")


def test_save_then_read(store: SnapshotStore) -> None:
    m = save(store, content=b"hello", n_objects=3, extras={"k": "v"})
    assert m.id == "snap_2026-10-18_celestrak_stations"
    assert m.files[0].bytes == 5
    assert m.files[0].sha256 == "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824"
    assert store.read_file(m.id) == b"hello"
    assert store.get(m.id) == m
    assert store.verify(m.id) == []
    assert store.exists(m.id)
    assert (store.path(m.id) / "manifest.json").is_file()


def test_snapshots_are_immutable(store: SnapshotStore) -> None:
    first = save(store, content=b"one")
    with pytest.raises(SnapshotExistsError):
        save(store, content=b"two")
    again = save(store, content=b"two", exist_ok=True)
    assert again == first
    assert store.read_file(first.id) == b"one"


def test_tampering_is_detected(store: SnapshotStore) -> None:
    m = save(store)
    (store.path(m.id) / "gp.tle").write_bytes(b"tampered")
    assert store.verify(m.id) == ["gp.tle: SHA-256 mismatch"]
    with pytest.raises(SnapshotIntegrityError):
        store.read_file(m.id)
    (store.path(m.id) / "gp.tle").unlink()
    assert store.verify(m.id) == ["gp.tle: missing"]


def test_list_and_latest(store: SnapshotStore) -> None:
    assert store.list() == []
    save(store, fetched_at=datetime(2026, 10, 16, tzinfo=UTC))
    newest = save(store, fetched_at=datetime(2026, 10, 18, tzinfo=UTC))
    save(store, group="visual", fetched_at=datetime(2026, 10, 17, tzinfo=UTC))
    assert [m.date.day for m in store.list()] == [18, 17, 16]
    assert len(store.list(group="stations")) == 2
    assert store.list(source="horizons") == []
    assert store.latest("celestrak", "stations") == newest
    assert store.latest("celestrak", "nope") is None


def test_multiple_files_and_primary(store: SnapshotStore) -> None:
    m = store.save(
        "horizons",
        "iss",
        {"raw.txt": b"raw", "vectors.csv": b"csv"},
        fmt="horizons_vectors",
        request=REQ,
        primary_file="vectors.csv",
    )
    assert store.read_file(m.id) == b"csv"
    assert store.read_file(m.id, "raw.txt") == b"raw"
    with pytest.raises(SnapshotNotFoundError):
        store.read_file(m.id, "nope.txt")


@pytest.mark.parametrize(
    ("source", "group", "files", "primary"),
    [
        ("Cel", "g", {"a": b""}, None),
        ("celestrak", "Bad Group", {"a": b""}, None),
        ("celestrak", "g", {}, None),
        ("celestrak", "g", {"../escape": b""}, None),
        ("celestrak", "g", {"manifest.json": b""}, None),
        ("celestrak", "g", {"a": b""}, "b"),
    ],
)
def test_save_validation(
    store: SnapshotStore, source: str, group: str, files: dict[str, bytes], primary: str | None
) -> None:
    with pytest.raises(SnapshotError):
        store.save(source, group, files, fmt="tle", request=REQ, primary_file=primary)


def test_no_temp_dirs_left_behind(store: SnapshotStore) -> None:
    m = save(store)
    siblings = [p.name for p in store.path(m.id).parent.iterdir()]
    assert siblings == ["stations"]


def test_missing_snapshot(store: SnapshotStore) -> None:
    with pytest.raises(SnapshotNotFoundError):
        store.get("snap_2026-10-18_celestrak_missing")


def test_age_hours(store: SnapshotStore) -> None:
    m = save(store)
    assert m.age_hours(datetime(2026, 10, 18, 18, 0, tzinfo=UTC)) == pytest.approx(6.0)
