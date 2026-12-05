"""Schemas for /orbits (propagation, conjunctions, windows)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import Field

from app.schemas.common import ApiModel


class PropagateRequest(ApiModel):
    snapshot_id: str
    norad_ids: list[int] = Field(min_length=1, max_length=200)
    start: datetime | None = Field(default=None, description="default: snapshot reference epoch")
    hours: float = Field(default=1.5, gt=0, le=72)
    step_s: float = Field(default=60.0, ge=1, le=3600)
    frame: Literal["teme", "gcrs", "itrs", "geodetic"] = "gcrs"


class ObjectTrack(ApiModel):
    norad_id: int
    name: str
    line1: str
    line2: str
    positions: list[list[float | None]]  # [x, y, z] km, or [lat, lon, alt_km] for geodetic


class PropagateResponse(ApiModel):
    frame: str
    times: list[datetime]
    objects: list[ObjectTrack]
    errors: dict[str, str]


class ConjunctionRequest(ApiModel):
    snapshot_id: str
    start: datetime | None = None
    hours: float = Field(default=24.0, gt=0, le=24 * 7)
    step_s: float = Field(default=30.0, gt=0, le=600)
    threshold_km: float = Field(default=10.0, gt=0, le=200)
    primaries: list[int] | None = None
    object_types: list[Literal["payload", "rocket_body", "debris", "unknown"]] | None = None
    max_objects: int = Field(default=2000, ge=2, le=20000)


class ConjunctionResponse(ApiModel):
    snapshot_id: str
    config: dict[str, Any]
    events: list[dict[str, Any]]
    co_orbiting: list[dict[str, Any]]
    stats: dict[str, Any]


class WindowsRequest(ApiModel):
    snapshot_id: str
    norad_id: int = 25544
    start: datetime | None = None
    hours: float = Field(default=24.0, gt=0, le=24 * 7)
    step_s: float = Field(default=30.0, ge=1, le=600)
    stations: list[str] | None = Field(default=None, description="names from ground_stations.yaml")


class WindowsResponse(ApiModel):
    norad_id: int
    name: str
    start: datetime
    stop: datetime
    sunlit_fraction: float
    lighting: list[dict[str, Any]]
    passes: dict[str, list[dict[str, Any]]]
