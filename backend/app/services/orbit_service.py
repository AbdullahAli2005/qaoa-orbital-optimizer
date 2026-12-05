"""Propagation, conjunction screening and windows for the API (B-06)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import numpy as np

from app.config import REPO_ROOT
from app.errors import NotFoundError, UnprocessableError
from app.schemas.orbits import ConjunctionRequest, PropagateRequest, WindowsRequest
from app.services.data_service import DataService
from core.ingestion import Catalog, ObjectType


def _start(catalog: Catalog, start: datetime | None) -> datetime:
    if start is not None:
        return start if start.tzinfo else start.replace(tzinfo=UTC)
    ref = catalog.reference_epoch
    if ref is None:
        raise UnprocessableError("catalog is empty")
    return ref.replace(microsecond=0)


class OrbitService:
    def __init__(self, data: DataService):
        self.data = data

    def propagate(self, req: PropagateRequest) -> dict[str, Any]:
        from core.orbital import TimeGrid, propagate  # noqa: PLC0415
        from core.orbital.frames import ecef_to_geodetic  # noqa: PLC0415

        catalog = self.data.catalog(req.snapshot_id)
        missing = [n for n in req.norad_ids if n not in catalog]
        if missing:
            raise NotFoundError(f"NORAD ids not in {req.snapshot_id}: {missing[:10]}")
        objs = [catalog.get(n) for n in req.norad_ids]
        start = _start(catalog, req.start)
        grid = TimeGrid.span(start, start + timedelta(hours=req.hours), req.step_s)
        if grid.n > 20_000:
            raise UnprocessableError("too many time steps; increase step_s or reduce hours")
        eph = propagate([o.tle for o in objs if o is not None], grid)
        frame = "itrs" if req.frame == "geodetic" else req.frame
        tracks = []
        for i, obj in enumerate(o for o in objs if o is not None):
            r, _ = eph.states(i, frame)
            if req.frame == "geodetic":
                lat, lon, alt = ecef_to_geodetic(r)
                rows = np.column_stack([lat, lon, alt])
            else:
                rows = r
            positions = [
                [None if not np.isfinite(v) else round(float(v), 6) for v in row] for row in rows
            ]
            tracks.append(
                {
                    "norad_id": obj.norad_id,
                    "name": obj.name,
                    "line1": obj.tle.line1,
                    "line2": obj.tle.line2,
                    "positions": positions,
                }
            )
        return {
            "frame": req.frame,
            "times": grid.epochs.datetimes(),
            "objects": tracks,
            "errors": {str(k): v for k, v in eph.errors_summary().items()},
        }

    def conjunctions(self, req: ConjunctionRequest) -> dict[str, Any]:
        from core.orbital import ScreeningConfig, screen  # noqa: PLC0415

        catalog = self.data.catalog(req.snapshot_id)
        if req.object_types:
            catalog = catalog.filter(object_types=[ObjectType(t) for t in req.object_types])
        if len(catalog) > req.max_objects:
            raise UnprocessableError(
                f"{len(catalog)} objects exceed max_objects={req.max_objects}; "
                "filter by object_types or raise the limit"
            )
        result = screen(
            catalog,
            ScreeningConfig(
                start=_start(catalog, req.start),
                duration_hours=req.hours,
                step_s=req.step_s,
                threshold_km=req.threshold_km,
                primaries=tuple(req.primaries) if req.primaries else None,
            ),
        )
        data = result.model_dump(mode="json")
        return {
            "snapshot_id": req.snapshot_id,
            "config": data["config"],
            "events": data["events"],
            "co_orbiting": data["co_orbiting"],
            "stats": data["stats"],
        }

    def windows(self, req: WindowsRequest) -> dict[str, Any]:
        from core.orbital import (  # noqa: PLC0415
            coverage_fraction,
            ground_station_passes,
            lighting_windows,
            load_ground_stations,
        )

        catalog = self.data.catalog(req.snapshot_id)
        obj = catalog.get(req.norad_id)
        if obj is None:
            raise NotFoundError(f"NORAD {req.norad_id} not in {req.snapshot_id}")
        start = _start(catalog, req.start)
        stop = start + timedelta(hours=req.hours)
        stations = load_ground_stations(REPO_ROOT / "configs" / "ground_stations.yaml")
        if req.stations:
            wanted = {s.lower() for s in req.stations}
            unknown = wanted - {s.name.lower() for s in stations}
            if unknown:
                raise UnprocessableError(f"unknown ground stations {sorted(unknown)}")
            stations = [s for s in stations if s.name.lower() in wanted]
        lighting = lighting_windows(obj.tle, start, stop, req.step_s)
        passes = {
            st.name: [
                p.model_dump(mode="json") | {"duration_s": p.duration_s}
                for p in ground_station_passes(obj.tle, st, start, stop)
            ]
            for st in stations
        }
        sunlit = [w for w in lighting if w.kind == "sunlit"]
        return {
            "norad_id": obj.norad_id,
            "name": obj.name,
            "start": start,
            "stop": stop,
            "sunlit_fraction": coverage_fraction(sunlit, start, stop),
            "lighting": [
                w.model_dump(mode="json") | {"duration_s": w.duration_s} for w in lighting
            ],
            "passes": passes,
        }
