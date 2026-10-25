"""``python -m cli orbit ...`` commands (Phase 2: orbital engine).

All commands read element sets from a snapshot and default their start time to the
snapshot's reference epoch (newest element-set epoch), so results are reproducible.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np

from app.config import REPO_ROOT
from core.ingestion import Catalog, ObjectType, SnapshotStore, load_horizons_vectors
from core.orbital import (
    ScreeningConfig,
    TimeGrid,
    compare_to_reference,
    coverage_fraction,
    ground_station_passes,
    lighting_windows,
    load_ground_stations,
    propagate,
    screen,
)
from core.orbital.frames import ecef_to_geodetic
from core.orbital.propagate import Frame

DEFAULT_STATIONS = REPO_ROOT / "configs" / "ground_stations.yaml"


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _start(args: argparse.Namespace, catalog: Catalog) -> datetime:
    if args.start:
        return _utc(args.start)
    ref = catalog.reference_epoch
    if ref is None:
        raise SystemExit("error: catalog is empty")
    return ref.replace(microsecond=0)


def _dump(obj: Any, out: Path | None) -> None:
    text = json.dumps(obj, indent=2, default=str)
    if out:
        out.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {out}")
    else:
        print(text)


def _object(catalog: Catalog, norad: int) -> Any:
    obj = catalog.get(norad)
    if obj is None:
        raise SystemExit(f"error: NORAD {norad} not in snapshot {catalog.snapshot_id}")
    return obj


# --------------------------------------------------------------------------- commands


def _propagate(args: argparse.Namespace, store: SnapshotStore) -> int:
    catalog = Catalog.from_snapshot(store, args.snapshot_id)
    obj = _object(catalog, args.norad)
    start = _start(args, catalog)
    grid = TimeGrid.span(start, start + timedelta(hours=args.hours), args.step)
    eph = propagate([obj.tle], grid)
    frame: Frame = "itrs" if args.frame == "geodetic" else args.frame
    r, v = eph.states(0, frame)
    times = grid.epochs.datetimes()
    rows: list[dict[str, Any]] = []
    if args.frame == "geodetic":
        lat, lon, h = ecef_to_geodetic(r)
        rows = [
            {"epoch": t.isoformat(), "lat_deg": float(a), "lon_deg": float(b), "alt_km": float(c)}
            for t, a, b, c in zip(times, lat, lon, h, strict=True)
        ]
    else:
        rows = [
            {
                "epoch": t.isoformat(),
                "x_km": p[0],
                "y_km": p[1],
                "z_km": p[2],
                "vx_km_s": w[0],
                "vy_km_s": w[1],
                "vz_km_s": w[2],
            }
            for t, p, w in zip(times, r.tolist(), v.tolist(), strict=True)
        ]
    if args.json or args.out:
        _dump(
            {"norad_id": obj.norad_id, "name": obj.name, "frame": args.frame, "states": rows},
            args.out,
        )
        return 0
    print(f"{obj.name} ({obj.norad_id}), frame={args.frame}, {len(rows)} states")
    for row in rows:
        values = "  ".join(f"{v:12.3f}" for k, v in row.items() if k != "epoch")
        print(f"{row['epoch'][:19]}  {values}")
    return 0


def _conjunctions(args: argparse.Namespace, store: SnapshotStore) -> int:
    catalog = Catalog.from_snapshot(store, args.snapshot_id)
    if args.type:
        catalog = catalog.filter(object_types=[ObjectType(t) for t in args.type])
    config = ScreeningConfig(
        start=_start(args, catalog),
        duration_hours=args.hours,
        step_s=args.step,
        threshold_km=args.threshold_km,
        exclude_co_orbiting=not args.include_co_orbiting,
        primaries=tuple(args.primary) if args.primary else None,
    )
    result = screen(catalog, config)
    if args.json or args.out:
        _dump({"snapshot_id": args.snapshot_id, **result.model_dump(mode="json")}, args.out)
        return 0
    s = result.stats
    print(
        f"{s.n_objects} objects ({s.n_objects_after_altitude_filter} after altitude filter), "
        f"{s.n_pairs_total} pairs -> {s.n_pairs_altitude_overlap} band-overlapping -> "
        f"{s.n_candidate_pairs} candidates; {s.n_events} events < {config.threshold_km} km, "
        f"{s.n_co_orbiting} co-orbiting pairs, {s.runtime_s:.1f}s"
    )
    events = sorted(result.events, key=lambda e: e.miss_distance_km)
    for e in events[: args.limit or None]:
        print(
            f"{e.tca:%Y-%m-%d %H:%M:%S}  {e.primary_name[:22]:22s} x {e.secondary_name[:22]:22s} "
            f"miss={e.miss_distance_km:7.3f} km  v={e.relative_speed_km_s:6.2f} km/s  "
            f"Pc={e.pc:8.1e}  {e.risk_level}"
        )
    if result.co_orbiting:
        print(
            f"co-orbiting (excluded): {len(result.co_orbiting)} pairs, e.g. "
            + ", ".join(f"{c.primary_name}x{c.secondary_name}" for c in result.co_orbiting[:3])
        )
    return 0


def _windows(args: argparse.Namespace, store: SnapshotStore) -> int:
    catalog = Catalog.from_snapshot(store, args.snapshot_id)
    obj = _object(catalog, args.norad)
    start = _start(args, catalog)
    stop = start + timedelta(hours=args.hours)
    stations = load_ground_stations(args.stations_file)
    if args.stations:
        wanted = {s.lower() for s in args.stations}
        stations = [s for s in stations if s.name.lower() in wanted]
        missing = wanted - {s.name.lower() for s in stations}
        if missing:
            raise SystemExit(f"error: unknown stations {sorted(missing)} in {args.stations_file}")

    lighting = lighting_windows(obj.tle, start, stop, args.step)
    passes = {st.name: ground_station_passes(obj.tle, st, start, stop) for st in stations}
    sunlit = [w for w in lighting if w.kind == "sunlit"]
    payload = {
        "norad_id": obj.norad_id,
        "name": obj.name,
        "start": start,
        "stop": stop,
        "sunlit_fraction": coverage_fraction(sunlit, start, stop),
        "lighting": [w.model_dump(mode="json") | {"duration_s": w.duration_s} for w in lighting],
        "passes": {
            k: [p.model_dump(mode="json") | {"duration_s": p.duration_s} for p in v]
            for k, v in passes.items()
        },
    }
    if args.json or args.out:
        _dump(payload, args.out)
        return 0
    print(
        f"{obj.name} {start:%Y-%m-%d %H:%M} -> {stop:%Y-%m-%d %H:%M} UTC, "
        f"sunlit {payload['sunlit_fraction']:.1%}"
    )
    shadow = [w for w in lighting if w.kind == "umbra"]
    if shadow:
        mean_min = np.mean([w.duration_s for w in shadow]) / 60
        print(f"  {len(shadow)} umbra intervals, mean {mean_min:.1f} min")
    for name, plist in passes.items():
        print(f"  {name}: {len(plist)} passes")
        for p in plist:
            print(
                f"    {p.start:%m-%d %H:%M:%S} -> {p.end:%H:%M:%S} ({p.duration_s / 60:4.1f} min) "
                f"max el {p.max_elevation_deg:5.1f} deg az {p.aos_azimuth_deg:3.0f} deg->{p.los_azimuth_deg:3.0f} deg"
            )
    return 0


def _validate(args: argparse.Namespace, store: SnapshotStore) -> int:
    catalog = Catalog.from_snapshot(store, args.tle_snapshot)
    obj = _object(catalog, args.norad)
    reference = load_horizons_vectors(store, args.horizons_snapshot)
    report = compare_to_reference(obj.tle, reference, args.horizons_snapshot)
    if args.json or args.out:
        _dump(report.model_dump(mode="json"), args.out)
        return 0
    print(f"{obj.name} TLE epoch {obj.tle.epoch:%Y-%m-%d %H:%M:%S} vs {args.horizons_snapshot}")
    print(
        f"{report.n_samples} samples, {report.span_hours[0]:+.1f} h to {report.span_hours[1]:+.1f} h"
    )
    print(report.markdown())
    return 0


# --------------------------------------------------------------------------- parser


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    orbit = sub.add_parser("orbit", help="propagation, conjunctions, windows, validation")
    cmds = orbit.add_subparsers(dest="orbit_command", required=True)

    def common(p: argparse.ArgumentParser, hours: float, step: float) -> None:
        p.add_argument("--start", help="UTC start (default: snapshot reference epoch)")
        p.add_argument("--hours", type=float, default=hours)
        p.add_argument("--step", type=float, default=step, help="grid step in seconds")
        p.add_argument("--json", action="store_true")
        p.add_argument("--out", type=Path, help="write JSON to this file")

    prop = cmds.add_parser("propagate", help="SGP4 states of one object")
    prop.add_argument("snapshot_id")
    prop.add_argument("--norad", type=int, required=True)
    prop.add_argument("--frame", choices=["teme", "gcrs", "itrs", "geodetic"], default="gcrs")
    common(prop, hours=1.5, step=300)

    conj = cmds.add_parser("conjunctions", help="screen a snapshot for close approaches")
    conj.add_argument("snapshot_id")
    conj.add_argument("--threshold-km", type=float, default=10.0)
    conj.add_argument("--primary", type=int, nargs="+", help="only pairs involving these ids")
    conj.add_argument("--type", nargs="+", choices=[t.value for t in ObjectType])
    conj.add_argument("--include-co-orbiting", action="store_true")
    conj.add_argument("--limit", type=int, default=25, help="events to print (0 = all)")
    common(conj, hours=72, step=30)

    win = cmds.add_parser("windows", help="sunlight/eclipse and ground-station passes")
    win.add_argument("snapshot_id")
    win.add_argument("--norad", type=int, default=25544)
    win.add_argument("--stations", nargs="+", help="station names (default: all in file)")
    win.add_argument("--stations-file", type=Path, default=DEFAULT_STATIONS)
    common(win, hours=24, step=30)

    val = cmds.add_parser("validate", help="SGP4 vs a Horizons snapshot")
    val.add_argument("--tle-snapshot", required=True)
    val.add_argument("--horizons-snapshot", required=True)
    val.add_argument("--norad", type=int, default=25544)
    val.add_argument("--json", action="store_true")
    val.add_argument("--out", type=Path)


def run(args: argparse.Namespace, store: SnapshotStore) -> int:
    handlers = {
        "propagate": _propagate,
        "conjunctions": _conjunctions,
        "windows": _windows,
        "validate": _validate,
    }
    return handlers[args.orbit_command](args, store)
