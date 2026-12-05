"""Schemas for /data (snapshots and catalog objects)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import Field, model_validator

from app.schemas.common import ApiModel


class SnapshotOut(ApiModel):
    id: str
    source: str
    group: str
    date: str
    fetched_at: datetime
    format: str
    n_objects: int | None
    sha256: str


class SnapshotDetail(SnapshotOut):
    manifest: dict[str, Any]
    object_types: dict[str, int] | None = None


class FetchSnapshotRequest(ApiModel):
    """Fetch new data into an immutable dated snapshot (cached per day)."""

    source: Literal["celestrak", "spacetrack", "horizons", "donki"]
    group: str | None = Field(default=None, description="CelesTrak group, e.g. 'stations'")
    norad_ids: list[int] | None = Field(default=None, max_length=200)
    label: str | None = None
    format: Literal["json", "tle"] = "json"
    target: str = Field(default="iss", description="Horizons target")
    start: datetime | None = None
    stop: datetime | None = None
    step: str = "10m"
    event: Literal["GST", "FLR", "CME", "SEP", "IPS", "MPC", "RBE", "HSS"] = "GST"
    start_date: date | None = None
    end_date: date | None = None
    object_type: Literal["PAYLOAD", "ROCKET BODY", "DEBRIS", "UNKNOWN"] | None = None

    @model_validator(mode="after")
    def _check(self) -> FetchSnapshotRequest:
        if self.source == "celestrak" and not (self.group or self.norad_ids):
            raise ValueError("celestrak needs 'group' or 'norad_ids'")
        if self.source == "spacetrack" and not (self.norad_ids or self.object_type):
            raise ValueError("spacetrack needs 'norad_ids' or 'object_type'")
        if self.source == "horizons" and not (self.start and self.stop):
            raise ValueError("horizons needs 'start' and 'stop'")
        if self.source == "donki" and not (self.start_date and self.end_date):
            raise ValueError("donki needs 'start_date' and 'end_date'")
        return self


class FetchSnapshotResponse(ApiModel):
    status: Literal["fetched", "cached", "stale"]
    error: str | None
    snapshot: SnapshotOut


class CatalogObjectOut(ApiModel):
    norad_id: int
    name: str
    object_type: str
    regime: str
    intl_designator: str | None
    epoch: str
    inclination_deg: float
    eccentricity: float
    period_min: float
    perigee_alt_km: float
    apogee_alt_km: float
