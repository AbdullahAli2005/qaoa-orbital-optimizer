"""Fetch → snapshot orchestration with caching and fail-soft behavior.

Rules (ARCHITECTURE §9):
- A snapshot from today (or younger than ``max_age_hours``) is reused instead of refetched.
- A successful fetch becomes a new immutable snapshot.
- If a fetch fails, the newest existing snapshot is returned with ``status="stale"`` and the
  error attached, so the API can report staleness instead of crashing. Only when no
  snapshot exists at all does the error propagate.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime
from typing import Any, Literal, TypeVar

import httpx

from core.ingestion.cache import (
    Manifest,
    RequestInfo,
    SnapshotFormat,
    SnapshotStore,
    slugify,
)
from core.ingestion.celestrak import CelestrakClient, CelestrakFormat, GPResult
from core.ingestion.errors import IngestionError, SnapshotError
from core.ingestion.horizons import HorizonsClient, StateVector, vectors_from_csv
from core.ingestion.nasa_open import DonkiClient, DonkiEvent
from core.ingestion.spacetrack import (
    SpaceTrackClient,
    SpaceTrackFormat,
    SpaceTrackObjectType,
    SpaceTrackResult,
)
from core.utils.hashing import config_hash

logger = logging.getLogger(__name__)

IngestStatus = Literal["fetched", "cached", "stale"]

_C = TypeVar("_C", CelestrakClient, HorizonsClient, DonkiClient)


@contextmanager
def _client_scope(client: _C | None, factory: Callable[[], _C]) -> Iterator[_C]:
    """Use the caller's client as-is, or create (and close) a default one."""
    if client is not None:
        yield client
        return
    with factory() as owned:
        yield owned


@dataclass(frozen=True)
class SnapshotPayload:
    """Everything needed to write one snapshot."""

    files: Mapping[str, bytes]
    fmt: SnapshotFormat
    request: RequestInfo
    primary_file: str
    n_objects: int | None = None
    extras: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class IngestOutcome:
    manifest: Manifest
    status: IngestStatus
    error: str | None = None

    @property
    def is_stale(self) -> bool:
        return self.status == "stale"


def ingest(
    store: SnapshotStore,
    source: str,
    group: str,
    fetch: Callable[[], SnapshotPayload],
    *,
    max_age_hours: float | None = None,
    now: datetime | None = None,
) -> IngestOutcome:
    """Generic cache-first, fail-soft ingestion for one ``(source, group)``."""
    now = now or datetime.now(UTC)
    existing = store.latest(source, group)
    if existing is not None:
        fresh_by_age = max_age_hours is not None and existing.age_hours(now) <= max_age_hours
        if existing.date == now.date() or fresh_by_age:
            return IngestOutcome(existing, "cached")

    try:
        payload = fetch()
    except (IngestionError, httpx.HTTPError) as exc:
        if existing is None:
            raise
        logger.warning(
            "fetch failed, serving stale snapshot",
            extra={"source": source, "group": group, "snapshot_id": existing.id, "error": str(exc)},
        )
        return IngestOutcome(existing, "stale", error=str(exc))

    manifest = store.save(
        source,
        group,
        payload.files,
        fmt=payload.fmt,
        request=payload.request,
        primary_file=payload.primary_file,
        n_objects=payload.n_objects,
        extras=payload.extras,
        fetched_at=now,
        exist_ok=True,
    )
    return IngestOutcome(manifest, "fetched")


# --------------------------------------------------------------------------- CelesTrak


def _group_name(base: str, fmt: str) -> str:
    """OMM/JSON is the default format; TLE snapshots get a ``-tle`` suffix.

    JSON is preferred because TLE output cannot carry NORAD ids above 99999, which
    CelesTrak and Space-Track therefore omit from TLE responses.
    """
    return slugify(base) if fmt == "json" else f"{slugify(base)}-tle"


def ingest_celestrak_group(
    store: SnapshotStore,
    group: str,
    *,
    fmt: CelestrakFormat = "json",
    client: CelestrakClient | None = None,
    max_age_hours: float | None = None,
) -> IngestOutcome:
    """Snapshot one CelesTrak GP group (``stations``, ``cosmos-1408-debris``, ...)."""

    def fetch() -> SnapshotPayload:
        with _client_scope(client, CelestrakClient) as c:
            result = c.group(group, fmt)
        return _celestrak_payload(result)

    return ingest(store, "celestrak", _group_name(group, fmt), fetch, max_age_hours=max_age_hours)


def ingest_celestrak_objects(
    store: SnapshotStore,
    norad_ids: Iterable[int],
    *,
    label: str | None = None,
    fmt: CelestrakFormat = "json",
    client: CelestrakClient | None = None,
    max_age_hours: float | None = None,
) -> IngestOutcome:
    """Snapshot specific objects by NORAD id (group name derives from ``label`` or the ids)."""
    ids = sorted(set(norad_ids))
    base = label or f"catnr-{config_hash(ids, length=8)}"

    def fetch() -> SnapshotPayload:
        with _client_scope(client, CelestrakClient) as c:
            result = c.catalog_numbers(ids, fmt)
        payload = _celestrak_payload(result)
        return replace(payload, extras={**payload.extras, "norad_ids": ids})

    return ingest(store, "celestrak", _group_name(base, fmt), fetch, max_age_hours=max_age_hours)


def _celestrak_payload(result: GPResult) -> SnapshotPayload:
    name = "gp.tle" if result.fmt == "tle" else "gp.json"
    return SnapshotPayload(
        files={name: result.content},
        fmt="tle" if result.fmt == "tle" else "omm_json",
        request=RequestInfo(url=result.url, params=result.params),
        primary_file=name,
        n_objects=result.n_objects,
        extras={"n_invalid": result.n_invalid, "warnings": result.warnings},
    )


# --------------------------------------------------------------------------- Space-Track


def _spacetrack_payload(result: SpaceTrackResult) -> SnapshotPayload:
    name = "gp.tle" if result.fmt == "3le" else "gp.json"
    return SnapshotPayload(
        files={name: result.content},
        fmt="tle" if result.fmt == "3le" else "omm_json",
        request=RequestInfo(url="https://www.space-track.org", params={"query": result.query_path}),
        primary_file=name,
        n_objects=result.n_objects,
        extras={"n_invalid": result.n_invalid},
    )


def ingest_spacetrack_objects(
    store: SnapshotStore,
    client: SpaceTrackClient,
    norad_ids: Iterable[int],
    *,
    label: str | None = None,
    fmt: SpaceTrackFormat = "json",
    max_age_hours: float | None = None,
) -> IngestOutcome:
    ids = sorted(set(norad_ids))
    group = _group_name(label or f"catnr-{config_hash(ids, length=8)}", fmt)
    return ingest(
        store,
        "spacetrack",
        group,
        lambda: _spacetrack_payload(client.latest_gp(ids, fmt)),
        max_age_hours=max_age_hours,
    )


def ingest_spacetrack_on_orbit(
    store: SnapshotStore,
    client: SpaceTrackClient,
    object_type: SpaceTrackObjectType | None = None,
    *,
    max_epoch_age_days: int = 30,
    max_age_hours: float | None = None,
) -> IngestOutcome:
    group = slugify(f"on-orbit-{object_type or 'all'}")
    return ingest(
        store,
        "spacetrack",
        group,
        lambda: _spacetrack_payload(
            client.on_orbit(object_type, max_epoch_age_days=max_epoch_age_days)
        ),
        max_age_hours=max_age_hours,
    )


# --------------------------------------------------------------------------- Horizons


def ingest_horizons_vectors(
    store: SnapshotStore,
    target: str,
    start: datetime,
    stop: datetime,
    step: str = "10m",
    *,
    client: HorizonsClient | None = None,
    max_age_hours: float | None = None,
) -> IngestOutcome:
    """Snapshot geocentric ICRF state vectors for ``target`` on a regular UT grid."""
    group = slugify(f"{target}-{start:%Y%m%dt%H%M}-{stop:%Y%m%dt%H%M}-{step}")

    def fetch() -> SnapshotPayload:
        with _client_scope(client, HorizonsClient) as c:
            result = c.vectors(target, start, stop, step)
        return SnapshotPayload(
            files={
                "vectors.csv": result.to_csv().encode(),
                "horizons.txt": result.raw_text.encode(),
            },
            fmt="horizons_vectors",
            request=RequestInfo(
                url="https://ssd.jpl.nasa.gov/api/horizons.api", params=result.request_params
            ),
            primary_file="vectors.csv",
            n_objects=1,
            extras={
                "target_id": result.target_id,
                "target_name": result.target_name,
                "center": result.center,
                "frame": result.frame,
                "time_scale": "UT",
                "n_epochs": len(result.vectors),
            },
        )

    return ingest(store, "horizons", group, fetch, max_age_hours=max_age_hours)


def load_horizons_vectors(store: SnapshotStore, snapshot_id: str) -> list[StateVector]:
    manifest = store.get(snapshot_id)
    if manifest.format != "horizons_vectors":
        raise SnapshotError(f"{snapshot_id} is not a Horizons vectors snapshot")
    return vectors_from_csv(store.read_file(snapshot_id).decode("utf-8"))


# --------------------------------------------------------------------------- DONKI


def ingest_donki(
    store: SnapshotStore,
    event: DonkiEvent,
    start: date,
    end: date,
    *,
    client: DonkiClient | None = None,
    max_age_hours: float | None = None,
) -> IngestOutcome:
    group = slugify(f"{event}-{start.isoformat()}-{end.isoformat()}")

    def fetch() -> SnapshotPayload:
        with _client_scope(client, DonkiClient) as c:
            result = c.events(event, start, end)
        return SnapshotPayload(
            files={"events.json": result.content},
            fmt="donki_json",
            request=RequestInfo(url=result.url, params=result.params),
            primary_file="events.json",
            n_objects=len(result.records),
            extras={"event": event},
        )

    return ingest(store, "donki", group, fetch, max_age_hours=max_age_hours)


def load_donki_records(store: SnapshotStore, snapshot_id: str) -> list[dict[str, Any]]:
    manifest = store.get(snapshot_id)
    if manifest.format != "donki_json":
        raise SnapshotError(f"{snapshot_id} is not a DONKI snapshot")
    records: list[dict[str, Any]] = json.loads(store.read_file(snapshot_id))
    return records
