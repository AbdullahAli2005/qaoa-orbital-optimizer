"""Snapshots and catalog objects (B-05).

The snapshot store (``data/snapshots``) is authoritative; the ``snapshots`` table is an index
refreshed from it, so snapshots fetched with the CLI appear in the API too.
"""

from __future__ import annotations

import builtins
from collections import Counter
from typing import Any

from sqlalchemy.orm import Session, sessionmaker

from app.config import Settings
from app.db.models import Snapshot
from app.db.repositories import SnapshotRepo
from app.db.session import session_scope
from app.errors import NotFoundError, UnprocessableError
from app.schemas.data import FetchSnapshotRequest
from core.ingestion import Catalog, IngestOutcome, SnapshotStore


class DataService:
    def __init__(self, settings: Settings, session_factory: sessionmaker[Session]):
        self.settings = settings
        self.sf = session_factory

    @property
    def store(self) -> SnapshotStore:
        return SnapshotStore(self.settings.snapshots_dir)

    def sync(self) -> int:
        store = self.store
        manifests = store.list()
        with session_scope(self.sf) as s:
            repo = SnapshotRepo(s)
            for m in manifests:
                repo.upsert(m, str(store.path(m.id)))
        return len(manifests)

    def list(self, source: str | None = None, group: str | None = None) -> list[Snapshot]:
        self.sync()
        with session_scope(self.sf) as s:
            return SnapshotRepo(s).list(source, group)

    def get(self, snapshot_id: str) -> tuple[Snapshot, dict[str, int] | None]:
        self.sync()
        with session_scope(self.sf) as s:
            row = SnapshotRepo(s).get(snapshot_id)
        if row is None:
            raise NotFoundError(f"snapshot {snapshot_id} not found")
        types = None
        if row.format in ("tle", "omm_json"):
            catalog = Catalog.from_snapshot(self.store, snapshot_id)
            types = dict(Counter(o.object_type.value for o in catalog))
        return row, types

    def catalog(self, snapshot_id: str) -> Catalog:
        manifest = self.get(snapshot_id)[0]
        if manifest.format not in ("tle", "omm_json"):
            raise UnprocessableError(
                f"snapshot {snapshot_id} holds {manifest.format}, not elements"
            )
        return Catalog.from_snapshot(self.store, snapshot_id)

    def objects(
        self,
        snapshot_id: str,
        *,
        object_type: str | None,
        regime: str | None,
        name: str | None,
        offset: int,
        limit: int,
    ) -> tuple[builtins.list[dict[str, Any]], int]:
        from core.ingestion import ObjectType, OrbitRegime  # noqa: PLC0415

        catalog = self.catalog(snapshot_id).filter(
            object_types=[ObjectType(object_type)] if object_type else None,
            regimes=[OrbitRegime(regime)] if regime else None,
            name_contains=name,
        )
        rows = catalog.to_records()
        return rows[offset : offset + limit], len(rows)

    def fetch(self, req: FetchSnapshotRequest) -> tuple[IngestOutcome, Snapshot]:
        """Fetch from a provider into a dated snapshot (network; cached per day)."""
        from core.ingestion import pipeline  # noqa: PLC0415

        store = self.store
        if req.source == "celestrak":
            fmt = req.format
            outcome = (
                pipeline.ingest_celestrak_objects(store, req.norad_ids, label=req.label, fmt=fmt)
                if req.norad_ids
                else pipeline.ingest_celestrak_group(store, req.group or "", fmt=fmt)
            )
        elif req.source == "spacetrack":
            from core.ingestion.spacetrack import SpaceTrackClient  # noqa: PLC0415

            with SpaceTrackClient(
                self.settings.spacetrack_user, self.settings.spacetrack_pass
            ) as c:
                outcome = (
                    pipeline.ingest_spacetrack_objects(
                        store,
                        c,
                        req.norad_ids,
                        label=req.label,
                        fmt="json" if req.format == "json" else "3le",
                    )
                    if req.norad_ids
                    else pipeline.ingest_spacetrack_on_orbit(store, c, req.object_type)
                )
        elif req.source == "horizons":
            assert req.start and req.stop
            outcome = pipeline.ingest_horizons_vectors(
                store, req.target, req.start, req.stop, req.step
            )
        else:
            from core.ingestion.nasa_open import DonkiClient  # noqa: PLC0415

            assert req.start_date and req.end_date
            with DonkiClient(self.settings.nasa_api_key) as client:
                outcome = pipeline.ingest_donki(
                    store, req.event, req.start_date, req.end_date, client=client
                )
        with session_scope(self.sf) as s:
            row = SnapshotRepo(s).upsert(outcome.manifest, str(store.path(outcome.manifest.id)))
        return outcome, row
