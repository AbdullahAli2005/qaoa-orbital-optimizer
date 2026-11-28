"""Command-line entrypoint: ``python -m cli <command>`` (run from ``backend/``).

Examples::

    python -m cli data fetch celestrak --group stations
    python -m cli data fetch celestrak --norad 25544 48274 --label iss-css
    python -m cli data fetch horizons --target iss --start 2026-10-17 --stop 2026-10-18 --step 10m
    python -m cli data fetch donki --event GST --start 2026-09-01 --end 2026-10-01
    python -m cli data fetch spacetrack --norad 25544
    python -m cli data list
    python -m cli data show snap_2026-10-18_celestrak_stations
    python -m cli data catalog snap_2026-10-18_celestrak_stations --type debris
    python -m cli data verify
    python -m cli data kernels --download time
    python -m cli orbit propagate snap_2026-10-18_celestrak_stations --norad 25544 --frame geodetic
    python -m cli orbit conjunctions snap_2026-10-18_celestrak_visual --hours 72 --threshold-km 10
    python -m cli orbit windows snap_2026-10-18_celestrak_stations --norad 25544 --stations houston
    python -m cli orbit validate --tle-snapshot <stations> --horizons-snapshot <horizons>
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import cli_orbit
import cli_problem
import cli_solve
from app.config import Settings, get_settings
from core.ingestion import (
    Catalog,
    IngestionError,
    IngestOutcome,
    ObjectType,
    OrbitRegime,
    SnapshotStore,
    ingest_celestrak_group,
    ingest_celestrak_objects,
    ingest_donki,
    ingest_horizons_vectors,
    ingest_spacetrack_objects,
    ingest_spacetrack_on_orbit,
)
from core.ingestion.celestrak import KNOWN_GROUPS
from core.ingestion.nasa_open import DONKI_EVENTS, DonkiClient
from core.ingestion.spacetrack import SpaceTrackClient, SpaceTrackFormat
from core.ingestion.spice import KERNEL_SETS, KERNELS, KernelManager
from core.problems.base import ProblemBuildError
from core.solvers import SolverError
from core.utils import configure_logging, library_versions


def _utc(value: str) -> datetime:
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def _print_json(obj: Any) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _report(outcome: IngestOutcome) -> int:
    m = outcome.manifest
    print(
        f"{outcome.status:8s} {m.id}  objects={m.n_objects}  fetched_at={m.fetched_at:%Y-%m-%d %H:%M}Z"
    )
    if outcome.error:
        print(f"warning: fetch failed, serving stale snapshot: {outcome.error}", file=sys.stderr)
    return 0


# --------------------------------------------------------------------------- data fetch


def _fetch(args: argparse.Namespace, settings: Settings, store: SnapshotStore) -> int:
    max_age = args.max_age_hours
    if args.source == "celestrak":
        if args.norad:
            return _report(
                ingest_celestrak_objects(
                    store, args.norad, label=args.label, fmt=args.format, max_age_hours=max_age
                )
            )
        return _report(
            ingest_celestrak_group(store, args.group, fmt=args.format, max_age_hours=max_age)
        )
    if args.source == "spacetrack":
        with SpaceTrackClient(settings.spacetrack_user, settings.spacetrack_pass) as client:
            if args.norad:
                fmt: SpaceTrackFormat = "json" if args.format == "json" else "3le"
                return _report(
                    ingest_spacetrack_objects(
                        store, client, args.norad, label=args.label, fmt=fmt, max_age_hours=max_age
                    )
                )
            return _report(
                ingest_spacetrack_on_orbit(store, client, args.object_type, max_age_hours=max_age)
            )
    if args.source == "horizons":
        return _report(
            ingest_horizons_vectors(
                store,
                args.target,
                _utc(args.start),
                _utc(args.stop),
                args.step,
                max_age_hours=max_age,
            )
        )
    if args.source == "donki":
        with DonkiClient(settings.nasa_api_key) as client:
            return _report(
                ingest_donki(
                    store,
                    args.event,
                    date.fromisoformat(args.start),
                    date.fromisoformat(args.end),
                    client=client,
                    max_age_hours=max_age,
                )
            )
    raise AssertionError(args.source)


# --------------------------------------------------------------------------- data inspect


def _list(args: argparse.Namespace, store: SnapshotStore) -> int:
    manifests = store.list(args.source)
    if args.json:
        _print_json([m.model_dump(mode="json") for m in manifests])
        return 0
    if not manifests:
        print(f"no snapshots under {store.root}")
        return 0
    for m in manifests:
        print(f"{m.id:60s} {m.format:17s} objects={m.n_objects!s:>6}  age={m.age_hours():7.1f}h")
    return 0


def _show(args: argparse.Namespace, store: SnapshotStore) -> int:
    _print_json(store.get(args.snapshot_id).model_dump(mode="json"))
    return 0


def _verify(args: argparse.Namespace, store: SnapshotStore) -> int:
    ids = [args.snapshot_id] if args.snapshot_id else [m.id for m in store.list()]
    failures = 0
    for snapshot_id in ids:
        problems = store.verify(snapshot_id)
        print(
            f"{'OK  ' if not problems else 'FAIL'} {snapshot_id}"
            + (f": {'; '.join(problems)}" if problems else "")
        )
        failures += bool(problems)
    return 1 if failures else 0


def _catalog(args: argparse.Namespace, store: SnapshotStore) -> int:
    catalog = Catalog.from_snapshot(store, args.snapshot_id).filter(
        object_types=[ObjectType(t) for t in args.type] if args.type else None,
        regimes=[OrbitRegime(r) for r in args.regime] if args.regime else None,
        name_contains=args.name,
        min_perigee_km=args.min_perigee,
        max_apogee_km=args.max_apogee,
    )
    rows = catalog.to_records()[: args.limit] if args.limit else catalog.to_records()
    if args.json:
        _print_json(rows)
        return 0
    print(f"{len(catalog)} objects (reference epoch {catalog.reference_epoch})")
    for r in rows:
        print(
            f"{r['norad_id']:>7}  {r['name'][:28]:28s} {r['object_type']:12s} {r['regime']:4s} "
            f"perigee={r['perigee_alt_km']:9.1f}  apogee={r['apogee_alt_km']:9.1f}  "
            f"inc={r['inclination_deg']:6.2f}"
        )
    return 0


def _kernels(args: argparse.Namespace, settings: Settings) -> int:
    manager = KernelManager(settings.kernels_dir)
    if args.download:
        names = KERNEL_SETS.get(args.download, (args.download,))
        for name in names:
            print(f"ensuring {name} ...")
        manager.ensure(names)
    index = manager.index()
    for name, spec in KERNELS.items():
        state = "present" if manager.is_available(name) else "missing"
        sha = index.get(name, {}).get("sha256", "")[:12]
        print(
            f"{name:30s} {spec.kind:4s} {spec.approx_size:>7s}  {state:8s} {sha}  {spec.description}"
        )
    print("sets: " + ", ".join(f"{k}={'+'.join(v)}" for k, v in KERNEL_SETS.items()))
    return 0


# --------------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="qaoa-orbital")
    parser.add_argument("--snapshots-dir", type=Path, help="override settings.snapshots_dir")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("versions", help="print tracked library versions")

    bench = sub.add_parser("bench", help="benchmark runner (K-07)")
    bench.add_argument("action", choices=["run", "report", "export"])
    bench.add_argument("--config", required=True)

    data = sub.add_parser("data", help="data ingestion and snapshots").add_subparsers(
        dest="data_command", required=True
    )

    fetch = data.add_parser("fetch", help="fetch from a source into a dated snapshot")
    fetch.add_argument(
        "--max-age-hours",
        type=float,
        default=None,
        help="reuse a snapshot younger than this (default: reuse only today's)",
    )
    sources = fetch.add_subparsers(dest="source", required=True)

    ct = sources.add_parser(
        "celestrak", help="CelesTrak GP data", epilog="known groups: " + ", ".join(KNOWN_GROUPS)
    )
    ct_target = ct.add_mutually_exclusive_group(required=True)
    ct_target.add_argument("--group", help="GP group name, e.g. stations")
    ct_target.add_argument("--norad", type=int, nargs="+", help="specific NORAD ids")
    ct.add_argument("--label", help="snapshot group name when using --norad")
    ct.add_argument("--format", choices=["json", "tle"], default="json")

    st = sources.add_parser("spacetrack", help="Space-Track.org (needs credentials)")
    st_target = st.add_mutually_exclusive_group(required=True)
    st_target.add_argument("--norad", type=int, nargs="+")
    st_target.add_argument("--object-type", choices=["PAYLOAD", "ROCKET BODY", "DEBRIS", "UNKNOWN"])
    st.add_argument("--label")
    st.add_argument("--format", choices=["json", "tle"], default="json")

    hz = sources.add_parser("horizons", help="JPL Horizons state vectors")
    hz.add_argument("--target", default="iss", help="iss, hst, or a Horizons id like -125544")
    hz.add_argument("--start", required=True, help="UTC, e.g. 2026-10-17 or 2026-10-17T06:00")
    hz.add_argument("--stop", required=True)
    hz.add_argument("--step", default="10m", help="Horizons step, e.g. 1m, 10m, 1h")

    dk = sources.add_parser("donki", help="NASA DONKI space weather")
    dk.add_argument("--event", choices=sorted(DONKI_EVENTS), default="GST")
    dk.add_argument("--start", required=True, help="YYYY-MM-DD")
    dk.add_argument("--end", required=True, help="YYYY-MM-DD")

    ls = data.add_parser("list", help="list snapshots (newest first)")
    ls.add_argument("--source")
    ls.add_argument("--json", action="store_true")

    show = data.add_parser("show", help="print a snapshot manifest")
    show.add_argument("snapshot_id")

    verify = data.add_parser("verify", help="check snapshot SHA-256 integrity")
    verify.add_argument("snapshot_id", nargs="?")

    cat = data.add_parser("catalog", help="list objects in a TLE/OMM snapshot")
    cat.add_argument("snapshot_id")
    cat.add_argument("--type", nargs="+", choices=[t.value for t in ObjectType])
    cat.add_argument("--regime", nargs="+", choices=[r.value for r in OrbitRegime])
    cat.add_argument("--name", help="case-insensitive substring")
    cat.add_argument("--min-perigee", type=float)
    cat.add_argument("--max-apogee", type=float)
    cat.add_argument("--limit", type=int, default=50, help="0 for all")
    cat.add_argument("--json", action="store_true")

    kern = data.add_parser("kernels", help="list or download NAIF SPICE kernels")
    kern.add_argument(
        "--download",
        metavar="SET_OR_NAME",
        help=f"a kernel set ({', '.join(KERNEL_SETS)}) or a kernel file name",
    )
    cli_orbit.add_parser(sub)
    cli_problem.add_parser(sub)
    cli_solve.add_parsers(sub)
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    settings = get_settings()
    configure_logging("WARNING", json_output=False)

    if args.command == "versions":
        _print_json(library_versions())
        return 0
    if args.command == "bench":
        print(f"'bench {args.action}' is not implemented yet (K-07)", file=sys.stderr)
        return 2

    store = SnapshotStore(args.snapshots_dir or settings.snapshots_dir)
    try:
        if args.command == "orbit":
            return cli_orbit.run(args, store)
        if args.command == "problem":
            return cli_problem.run(args, store, settings)
        if args.command in ("solve", "solvers"):
            return cli_solve.run(args, settings)
        match args.data_command:
            case "fetch":
                return _fetch(args, settings, store)
            case "list":
                return _list(args, store)
            case "show":
                return _show(args, store)
            case "verify":
                return _verify(args, store)
            case "catalog":
                return _catalog(args, store)
            case "kernels":
                return _kernels(args, settings)
    except (IngestionError, ProblemBuildError, SolverError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    raise AssertionError(args.data_command)


if __name__ == "__main__":
    raise SystemExit(main())
