"""CelesTrak GP (general perturbations) client (D-01).

API docs: https://celestrak.org/NORAD/documentation/gp-data-formats.php
CelesTrak updates GP data every ~2 hours and returns HTTP 403 when the same query is
repeated before new data exists, so callers should go through the snapshot cache
(:mod:`core.ingestion.pipeline`) rather than calling this in a loop.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any, Literal

import httpx

from core.ingestion.errors import FetchError, RateLimitedError
from core.ingestion.http import RetryPolicy, build_client, raise_for_status, request_with_retry
from core.ingestion.tle import parse_omm_records, parse_tle_text

GP_URL = "https://celestrak.org/NORAD/elements/gp.php"

CelestrakFormat = Literal["tle", "json"]
QueryKind = Literal["GROUP", "CATNR", "INTDES", "NAME"]

# Curated groups relevant to this project (any valid CelesTrak group name also works).
KNOWN_GROUPS: dict[str, str] = {
    "stations": "Space stations (ISS, CSS) and visiting vehicles",
    "visual": "~100 brightest objects (mixed payloads and rocket bodies)",
    "active": "All active satellites (large: ~10k objects)",
    "starlink": "SpaceX Starlink constellation (large: ~8k objects)",
    "oneweb": "OneWeb constellation",
    "gps-ops": "Operational GPS satellites (MEO)",
    "last-30-days": "Objects launched in the last 30 days",
    "cosmos-1408-debris": "Debris from the 2021 Cosmos 1408 ASAT test",
    "fengyun-1c-debris": "Debris from the 2007 Fengyun-1C ASAT test",
    "iridium-33-debris": "Debris from the 2009 Iridium 33 / Cosmos 2251 collision",
    "cosmos-2251-debris": "Debris from the 2009 Iridium 33 / Cosmos 2251 collision",
}

_FORMAT_PARAM: dict[CelestrakFormat, str] = {"tle": "TLE", "json": "JSON"}


@dataclass(frozen=True)
class GPResult:
    """Raw payload from CelesTrak plus what was asked for."""

    content: bytes
    url: str
    params: dict[str, str]
    fmt: CelestrakFormat
    n_objects: int
    n_invalid: int = 0
    warnings: list[str] = field(default_factory=list)


class CelestrakClient:
    def __init__(
        self,
        client: httpx.Client | None = None,
        *,
        base_url: str = GP_URL,
        retry: RetryPolicy | None = None,
        timeout_s: float = 60.0,
    ):
        self._client = client or build_client(timeout_s)
        self._owns_client = client is None
        self.base_url = base_url
        self.retry = retry or RetryPolicy()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> CelestrakClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def fetch(self, kind: QueryKind, value: str, fmt: CelestrakFormat = "json") -> GPResult:
        """Run one GP query, validate the payload and count the objects in it."""
        params = {kind: value, "FORMAT": _FORMAT_PARAM[fmt]}
        response = request_with_retry(
            self._client, "GET", self.base_url, params=params, policy=self.retry
        )
        body = response.text
        if response.status_code == 403:
            # CelesTrak's "data has not updated since your last download" response.
            raise RateLimitedError(
                f"CelesTrak refused {kind}={value}: {body.strip()[:200]}",
                url=str(response.request.url),
                status=403,
            )
        raise_for_status(response, "CelesTrak")

        stripped = body.strip()
        if not stripped or stripped.lower().startswith(("no gp data found", "invalid query")):
            raise FetchError(
                f"CelesTrak returned no data for {kind}={value}: {stripped[:200]!r}",
                url=str(response.request.url),
                status=response.status_code,
            )

        if fmt == "tle":
            tles, errors = parse_tle_text(body, strict=False)
        else:
            try:
                records: list[dict[str, Any]] = json.loads(body)
            except json.JSONDecodeError as exc:
                raise FetchError(f"CelesTrak returned invalid JSON: {exc}") from exc
            tles, errors = parse_omm_records(records, strict=False)
        if not tles:
            raise FetchError(f"CelesTrak payload for {kind}={value} had no valid records")

        return GPResult(
            content=response.content,
            url=self.base_url,
            params=params,
            fmt=fmt,
            n_objects=len(tles),
            n_invalid=len(errors),
            warnings=[str(e) for e in errors[:20]],
        )

    def group(self, name: str, fmt: CelestrakFormat = "json") -> GPResult:
        return self.fetch("GROUP", name, fmt)

    def catalog_numbers(self, norad_ids: list[int], fmt: CelestrakFormat = "json") -> GPResult:
        """Fetch specific objects and merge them into one payload.

        CelesTrak only accepts a single CATNR per request, so this issues one request per id.
        """
        if not norad_ids:
            raise ValueError("norad_ids must not be empty")
        results = [self.fetch("CATNR", str(i), fmt) for i in dict.fromkeys(norad_ids)]
        if fmt == "tle":
            content = b"".join(r.content.rstrip(b"\r\n") + b"\n" for r in results)
        else:
            merged: list[Any] = []
            for r in results:
                merged.extend(json.loads(r.content))
            content = json.dumps(merged).encode()
        return GPResult(
            content=content,
            url=self.base_url,
            params={
                "CATNR": ",".join(str(i) for i in dict.fromkeys(norad_ids)),
                "FORMAT": _FORMAT_PARAM[fmt],
            },
            fmt=fmt,
            n_objects=sum(r.n_objects for r in results),
            n_invalid=sum(r.n_invalid for r in results),
            warnings=[w for r in results for w in r.warnings],
        )
