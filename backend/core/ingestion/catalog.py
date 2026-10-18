"""Object catalog built from TLE/OMM snapshots (D-08)."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Iterator
from datetime import datetime
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, computed_field

from core.ingestion.errors import SnapshotError
from core.ingestion.tle import TLE, parse_omm_records, parse_tle_text

if TYPE_CHECKING:
    from core.ingestion.cache import SnapshotStore

GEO_PERIOD_MIN = (1400.0, 1480.0)
LEO_MAX_APOGEE_KM = 2000.0
HEO_MIN_ECCENTRICITY = 0.25


class ObjectType(StrEnum):
    PAYLOAD = "payload"
    ROCKET_BODY = "rocket_body"
    DEBRIS = "debris"
    UNKNOWN = "unknown"


class OrbitRegime(StrEnum):
    LEO = "leo"
    MEO = "meo"
    GEO = "geo"
    HEO = "heo"


_DEBRIS_RE = re.compile(r"\bDEB\b|\bDEBRIS\b|\bCOOLANT\b|\bFRAG\b")
_ROCKET_RE = re.compile(r"\bR/B\b|\bAKM\b|\bPKM\b|\bPAM\b")
_OMM_TYPES = {
    "PAYLOAD": ObjectType.PAYLOAD,
    "ROCKET BODY": ObjectType.ROCKET_BODY,
    "DEBRIS": ObjectType.DEBRIS,
}


def classify(tle: TLE) -> ObjectType:
    """Object type from the OMM/SATCAT hint when present, else from naming conventions."""
    if tle.object_type_hint:
        return _OMM_TYPES.get(tle.object_type_hint.upper(), ObjectType.UNKNOWN)
    name = tle.name.upper()
    if _DEBRIS_RE.search(name):
        return ObjectType.DEBRIS
    if _ROCKET_RE.search(name):
        return ObjectType.ROCKET_BODY
    if name.isdigit():  # unnamed 2LE record
        return ObjectType.UNKNOWN
    return ObjectType.PAYLOAD


def regime(tle: TLE) -> OrbitRegime:
    if tle.eccentricity >= HEO_MIN_ECCENTRICITY:
        return OrbitRegime.HEO
    if GEO_PERIOD_MIN[0] <= tle.period_min <= GEO_PERIOD_MIN[1]:
        return OrbitRegime.GEO
    if tle.apogee_alt_km <= LEO_MAX_APOGEE_KM:
        return OrbitRegime.LEO
    return OrbitRegime.MEO


class CatalogObject(BaseModel):
    model_config = ConfigDict(frozen=True)

    tle: TLE
    object_type: ObjectType

    @computed_field  # type: ignore[prop-decorator]
    @property
    def norad_id(self) -> int:
        return self.tle.norad_id

    @computed_field  # type: ignore[prop-decorator]
    @property
    def name(self) -> str:
        return self.tle.name

    @computed_field  # type: ignore[prop-decorator]
    @property
    def regime(self) -> OrbitRegime:
        return regime(self.tle)

    @classmethod
    def from_tle(cls, tle: TLE) -> CatalogObject:
        return cls(tle=tle, object_type=classify(tle))


class Catalog:
    """An immutable, NORAD-id-indexed collection of catalog objects."""

    def __init__(self, objects: Iterable[CatalogObject], snapshot_id: str | None = None):
        self._objects: dict[int, CatalogObject] = {}
        for obj in objects:
            current = self._objects.get(obj.norad_id)
            # Keep the newest element set when the same object appears twice.
            if current is None or obj.tle.epoch > current.tle.epoch:
                self._objects[obj.norad_id] = obj
        self.snapshot_id = snapshot_id

    @classmethod
    def from_tles(cls, tles: Iterable[TLE], snapshot_id: str | None = None) -> Catalog:
        return cls((CatalogObject.from_tle(t) for t in tles), snapshot_id)

    @classmethod
    def from_snapshot(cls, store: SnapshotStore, snapshot_id: str) -> Catalog:
        """Load a ``tle`` or ``omm_json`` snapshot (files are SHA-verified on read)."""
        manifest = store.get(snapshot_id)
        data = store.read_file(snapshot_id)
        if manifest.format == "tle":
            tles, _ = parse_tle_text(data.decode("utf-8"), strict=False)
        elif manifest.format == "omm_json":
            tles, _ = parse_omm_records(json.loads(data), strict=False)
        else:
            raise SnapshotError(f"snapshot {snapshot_id} has format {manifest.format!r}, not TLE")
        return cls.from_tles(tles, snapshot_id)

    def __len__(self) -> int:
        return len(self._objects)

    def __iter__(self) -> Iterator[CatalogObject]:
        return iter(sorted(self._objects.values(), key=lambda o: o.norad_id))

    def __contains__(self, norad_id: object) -> bool:
        return norad_id in self._objects

    def get(self, norad_id: int) -> CatalogObject | None:
        return self._objects.get(norad_id)

    @property
    def reference_epoch(self) -> datetime | None:
        """Newest element-set epoch in the catalog (a stable "now" for this snapshot)."""
        return max((o.tle.epoch for o in self._objects.values()), default=None)

    def filter(
        self,
        *,
        object_types: Iterable[ObjectType] | None = None,
        regimes: Iterable[OrbitRegime] | None = None,
        norad_ids: Iterable[int] | None = None,
        name_contains: str | None = None,
        min_perigee_km: float | None = None,
        max_apogee_km: float | None = None,
        max_age_days: float | None = None,
    ) -> Catalog:
        """Return a new catalog with the objects matching every given criterion.

        ``max_age_days`` is measured against :attr:`reference_epoch`, not wall-clock time,
        so filtering an old snapshot stays reproducible.
        """
        types = set(object_types) if object_types is not None else None
        regs = set(regimes) if regimes is not None else None
        ids = set(norad_ids) if norad_ids is not None else None
        needle = name_contains.upper() if name_contains else None
        ref = self.reference_epoch

        def keep(o: CatalogObject) -> bool:
            t = o.tle
            return (
                (types is None or o.object_type in types)
                and (regs is None or o.regime in regs)
                and (ids is None or o.norad_id in ids)
                and (needle is None or needle in o.name.upper())
                and (min_perigee_km is None or t.perigee_alt_km >= min_perigee_km)
                and (max_apogee_km is None or t.apogee_alt_km <= max_apogee_km)
                and (max_age_days is None or ref is None or t.age_days(ref) <= max_age_days)
            )

        return Catalog(filter(keep, self._objects.values()), self.snapshot_id)

    def tles(self) -> list[TLE]:
        return [o.tle for o in self]

    def to_records(self) -> list[dict[str, Any]]:
        """Flat rows (one per object) for tables, pandas or JSON APIs."""
        return [
            {
                "norad_id": o.norad_id,
                "name": o.name,
                "object_type": o.object_type.value,
                "regime": o.regime.value,
                "intl_designator": o.tle.intl_designator,
                "epoch": o.tle.epoch.isoformat(),
                "inclination_deg": o.tle.inclination_deg,
                "eccentricity": o.tle.eccentricity,
                "period_min": round(o.tle.period_min, 4),
                "perigee_alt_km": round(o.tle.perigee_alt_km, 3),
                "apogee_alt_km": round(o.tle.apogee_alt_km, 3),
            }
            for o in self
        ]
