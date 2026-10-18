"""JPL Horizons state-vector client (D-05).

Talks to the Horizons REST API directly (https://ssd-api.jpl.nasa.gov/doc/horizons.html)
rather than through ``astroquery``: one GET request, easy to mock, and the full raw text
can be archived in the snapshot for provenance.

Vectors are geometric (no aberration), geocentric (``500@399``), in the ICRF frame
(``REF_PLANE=FRAME``), km and km/s. Times are UT (``TIME_TYPE=UT``) so they compare
directly with SGP4 output, which is UTC-based.

Note: Horizons' ISS trajectory is itself TLE-derived, so ISS comparisons against SGP4 test
the implementation more than the underlying data quality (documented for O-03).
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import BaseModel, ConfigDict

from core.ingestion.errors import FetchError
from core.ingestion.http import RetryPolicy, build_client, raise_for_status, request_with_retry

API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
JD_UNIX_EPOCH = 2440587.5
MAX_TLIST = 100  # keep discrete-epoch requests well under URL-length limits

# Spacecraft ids in Horizons are negative NORAD ids prefixed with 1 (ISS = -125544).
KNOWN_TARGETS: dict[str, str] = {
    "iss": "-125544",
    "hst": "-48",
    "moon": "301",
    "sun": "10",
}

_TARGET_RE = re.compile(r"Target body name:\s*(.+?)\s*\{", re.MULTILINE)
_FRAME_RE = re.compile(r"Reference frame\s*:\s*(\S+)")


def datetime_to_jd(dt: datetime) -> float:
    if dt.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC)")
    return JD_UNIX_EPOCH + dt.astimezone(UTC).timestamp() / 86400.0


def jd_to_datetime(jd: float) -> datetime:
    return datetime(1970, 1, 1, tzinfo=UTC) + timedelta(days=jd - JD_UNIX_EPOCH)


def resolve_target(target: str) -> str:
    return KNOWN_TARGETS.get(target.lower(), target)


class StateVector(BaseModel):
    model_config = ConfigDict(frozen=True)

    epoch: datetime  # UT
    jd_ut: float
    x_km: float
    y_km: float
    z_km: float
    vx_km_s: float
    vy_km_s: float
    vz_km_s: float


@dataclass(frozen=True)
class HorizonsVectors:
    target_id: str
    target_name: str
    center: str
    frame: str
    vectors: list[StateVector]
    raw_text: str
    request_params: dict[str, str] = field(default_factory=dict)

    def to_csv(self) -> str:
        buf = io.StringIO()
        writer = csv.writer(buf, lineterminator="\n")
        writer.writerow(
            ["epoch_utc", "jd_ut", "x_km", "y_km", "z_km", "vx_km_s", "vy_km_s", "vz_km_s"]
        )
        for v in self.vectors:
            writer.writerow(
                [
                    v.epoch.isoformat(),
                    f"{v.jd_ut:.9f}",
                    repr(v.x_km),
                    repr(v.y_km),
                    repr(v.z_km),
                    repr(v.vx_km_s),
                    repr(v.vy_km_s),
                    repr(v.vz_km_s),
                ]
            )
        return buf.getvalue()


def vectors_from_csv(text: str) -> list[StateVector]:
    """Inverse of :meth:`HorizonsVectors.to_csv` (used when loading snapshots)."""
    rows = csv.DictReader(io.StringIO(text))
    return [
        StateVector(
            epoch=datetime.fromisoformat(r["epoch_utc"]),
            jd_ut=float(r["jd_ut"]),
            x_km=float(r["x_km"]),
            y_km=float(r["y_km"]),
            z_km=float(r["z_km"]),
            vx_km_s=float(r["vx_km_s"]),
            vy_km_s=float(r["vy_km_s"]),
            vz_km_s=float(r["vz_km_s"]),
        )
        for r in rows
    ]


def parse_vectors_result(result: str) -> tuple[str, str, list[StateVector]]:
    """Parse the ``result`` text of a CSV vector request → (target name, frame, vectors)."""
    start, end = result.find("$$SOE"), result.find("$$EOE")
    if start < 0 or end < 0:
        # Horizons reports problems (out-of-range epochs, unknown ids) as plain text.
        message = result.strip().splitlines()[-1] if result.strip() else "empty result"
        raise FetchError(f"Horizons returned no ephemeris: {message}")
    target = _TARGET_RE.search(result)
    frame = _FRAME_RE.search(result)
    vectors = []
    for line in result[start + len("$$SOE") : end].strip().splitlines():
        cols = [c.strip() for c in line.split(",")]
        if len(cols) < 8:
            raise FetchError(f"unexpected Horizons vector row: {line!r}")
        jd = float(cols[0])
        x, y, z, vx, vy, vz = (float(c) for c in cols[2:8])
        vectors.append(
            StateVector(
                epoch=jd_to_datetime(jd),
                jd_ut=jd,
                x_km=x,
                y_km=y,
                z_km=z,
                vx_km_s=vx,
                vy_km_s=vy,
                vz_km_s=vz,
            )
        )
    return (
        target.group(1) if target else "unknown",
        frame.group(1) if frame else "unknown",
        vectors,
    )


class HorizonsClient:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        base_url: str = API_URL,
        retry: RetryPolicy | None = None,
        timeout_s: float = 90.0,
    ):
        self._client = client or build_client(timeout_s)
        self._owns_client = client is None
        self.base_url = base_url
        self.retry = retry or RetryPolicy()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> HorizonsClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    @staticmethod
    def _base_params(target_id: str, center: str) -> dict[str, str]:
        return {
            "format": "json",
            "COMMAND": f"'{target_id}'",
            "OBJ_DATA": "NO",
            "MAKE_EPHEM": "YES",
            "EPHEM_TYPE": "VECTORS",
            "CENTER": f"'{center}'",
            "REF_PLANE": "FRAME",
            "VEC_TABLE": "2",
            "VEC_CORR": "NONE",
            "OUT_UNITS": "KM-S",
            "CSV_FORMAT": "YES",
            "TIME_TYPE": "UT",
        }

    def _run(self, target_id: str, center: str, params: dict[str, str]) -> HorizonsVectors:
        response = request_with_retry(
            self._client, "GET", self.base_url, params=params, policy=self.retry
        )
        raise_for_status(response, "Horizons")
        try:
            payload = response.json()
        except ValueError as exc:
            raise FetchError(f"Horizons returned non-JSON: {response.text[:200]!r}") from exc
        if payload.get("error"):
            raise FetchError(f"Horizons error: {str(payload['error']).strip()}")
        result = str(payload.get("result", ""))
        name, frame, vectors = parse_vectors_result(result)
        return HorizonsVectors(
            target_id=target_id,
            target_name=name,
            center=center,
            frame=frame,
            vectors=vectors,
            raw_text=result,
            request_params=params,
        )

    def vectors(
        self,
        target: str,
        start: datetime,
        stop: datetime,
        step: str = "10m",
        *,
        center: str = "500@399",
    ) -> HorizonsVectors:
        """State vectors on a regular grid; ``step`` uses Horizons syntax (``'10m'``, ``'1h'``)."""
        if stop <= start:
            raise ValueError("stop must be after start")
        target_id = resolve_target(target)
        params = self._base_params(target_id, center) | {
            "START_TIME": f"'{start.astimezone(UTC):%Y-%m-%d %H:%M:%S}'",
            "STOP_TIME": f"'{stop.astimezone(UTC):%Y-%m-%d %H:%M:%S}'",
            "STEP_SIZE": f"'{step}'",
        }
        return self._run(target_id, center, params)

    def vectors_at(
        self, target: str, epochs: Sequence[datetime], *, center: str = "500@399"
    ) -> HorizonsVectors:
        """State vectors at specific UTC epochs (batched to respect URL limits)."""
        if not epochs:
            raise ValueError("epochs must not be empty")
        target_id = resolve_target(target)
        batches = [epochs[i : i + MAX_TLIST] for i in range(0, len(epochs), MAX_TLIST)]
        results = []
        for batch in batches:
            params = self._base_params(target_id, center) | {
                "TLIST": " ".join(f"'{datetime_to_jd(e):.9f}'" for e in batch),
                "TLIST_TYPE": "JD",
            }
            results.append(self._run(target_id, center, params))
        first = results[0]
        return HorizonsVectors(
            target_id=target_id,
            target_name=first.target_name,
            center=center,
            frame=first.frame,
            vectors=[v for r in results for v in r.vectors],
            raw_text="\n".join(r.raw_text for r in results),
            request_params=first.request_params | {"TLIST": f"<{len(epochs)} epochs>"},
        )
