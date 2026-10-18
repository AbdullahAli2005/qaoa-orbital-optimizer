"""Regenerate the small offline sample snapshots committed for tests and CI (D-03).

Needs network access. Run from ``backend/``::

    python scripts/refresh_fixtures.py

Snapshots are immutable and dated, so re-running on the same day is a no-op; delete
``tests/fixtures/snapshots`` first to rebuild from scratch. Update the ids in
``tests/fixtures/__init__.py`` after a rebuild.
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from core.ingestion import (
    Catalog,
    FetchError,
    RateLimitedError,
    SnapshotStore,
    ingest_celestrak_group,
    ingest_donki,
    ingest_horizons_vectors,
)
from core.ingestion.spice import KernelManager
from core.ingestion.tle import parse_omm_record

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"
STARLINK_SAMPLE_SIZE = 120


def starlink_shell_sample(store: SnapshotStore, cache: SnapshotStore) -> str:
    """~120 objects from the densest Starlink shell: enough structure for conjunction tests.

    The full constellation download (~10k objects) goes to the runtime cache, not the
    fixtures. If CelesTrak's 2-hour limit blocks ``starlink``, ``active`` is used instead.
    """
    try:
        source = ingest_celestrak_group(cache, "starlink").manifest
    except RateLimitedError:
        source = ingest_celestrak_group(cache, "active").manifest
    records = [
        r
        for r in json.loads(cache.read_file(source.id))
        if str(r.get("OBJECT_NAME", "")).startswith("STARLINK")
    ]
    parsed = [(parse_omm_record(r), r) for r in records]
    bins = Counter((round(t.inclination_deg), int(t.perigee_alt_km // 10) * 10) for t, _ in parsed)
    (inc, alt), _ = bins.most_common(1)[0]
    shell = sorted(
        (
            (t.norad_id, r)
            for t, r in parsed
            if round(t.inclination_deg) == inc and int(t.perigee_alt_km // 10) * 10 == alt
        ),
        key=lambda item: item[0],
    )
    sample = [r for _, r in shell[:STARLINK_SAMPLE_SIZE]]
    manifest = store.save(
        "celestrak",
        "starlink-shell-sample",
        {"gp.json": json.dumps(sample, indent=1).encode()},
        fmt="omm_json",
        request=source.request,
        n_objects=len(sample),
        extras={
            "derived_from": source.id,
            "selection": f"densest shell: inclination ~{inc} deg, perigee {alt}-{alt + 10} km, "
            "lowest NORAD ids first",
            "n_source_starlink": len(records),
            "n_shell_objects": len(shell),
        },
        exist_ok=True,
    )
    return manifest.id


def main() -> int:
    store = SnapshotStore(FIXTURES / "snapshots")
    ids: dict[str, str] = {}

    ids["stations"] = ingest_celestrak_group(store, "stations").manifest.id
    ids["stations_tle"] = ingest_celestrak_group(store, "stations", fmt="tle").manifest.id
    ids["visual"] = ingest_celestrak_group(store, "visual").manifest.id
    ids["cosmos_1408"] = ingest_celestrak_group(store, "cosmos-1408-debris").manifest.id
    cache = SnapshotStore(get_settings().snapshots_dir)
    ids["starlink_sample"] = starlink_shell_sample(store, cache)

    # ISS vectors from Horizons around the ISS element-set epoch (for O-03 validation).
    iss = Catalog.from_snapshot(store, ids["stations"]).get(25544)
    assert iss is not None, "ISS missing from stations group"
    epoch = iss.tle.epoch.replace(second=0, microsecond=0)
    start = epoch.replace(minute=epoch.minute - epoch.minute % 10) - timedelta(hours=6)
    ids["horizons_iss"] = ingest_horizons_vectors(
        store, "iss", start, start + timedelta(hours=12), "10m"
    ).manifest.id

    # May 2024 "Gannon" storm: a real G5 (Kp 9) event.
    try:
        ids["donki_gst"] = ingest_donki(
            store, "GST", date(2024, 5, 1), date(2024, 5, 31)
        ).manifest.id
    except FetchError as exc:
        print(f"warning: DONKI unavailable, keeping hand-written sample: {exc}")

    KernelManager(FIXTURES / "kernels").ensure(["naif0012.tls"])

    for key, snapshot_id in ids.items():
        print(f"{key:16s} {snapshot_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
