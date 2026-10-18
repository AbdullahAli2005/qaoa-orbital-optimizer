"""Data ingestion: remote clients, TLE/OMM parsing, catalog model and the snapshot store."""

from core.ingestion.cache import Manifest, SnapshotStore
from core.ingestion.catalog import Catalog, CatalogObject, ObjectType, OrbitRegime
from core.ingestion.errors import (
    FetchError,
    IngestionError,
    NotConfiguredError,
    RateLimitedError,
    SnapshotError,
    SnapshotIntegrityError,
    SnapshotNotFoundError,
    TLEParseError,
)
from core.ingestion.pipeline import (
    IngestOutcome,
    ingest_celestrak_group,
    ingest_celestrak_objects,
    ingest_donki,
    ingest_horizons_vectors,
    ingest_spacetrack_objects,
    ingest_spacetrack_on_orbit,
    load_donki_records,
    load_horizons_vectors,
)
from core.ingestion.tle import TLE, parse_omm_records, parse_tle, parse_tle_text

__all__ = [
    "TLE",
    "Catalog",
    "CatalogObject",
    "FetchError",
    "IngestOutcome",
    "IngestionError",
    "Manifest",
    "NotConfiguredError",
    "ObjectType",
    "OrbitRegime",
    "RateLimitedError",
    "SnapshotError",
    "SnapshotIntegrityError",
    "SnapshotNotFoundError",
    "SnapshotStore",
    "TLEParseError",
    "ingest_celestrak_group",
    "ingest_celestrak_objects",
    "ingest_donki",
    "ingest_horizons_vectors",
    "ingest_spacetrack_objects",
    "ingest_spacetrack_on_orbit",
    "load_donki_records",
    "load_horizons_vectors",
    "parse_omm_records",
    "parse_tle",
    "parse_tle_text",
]
