"""NASA Open APIs: DONKI space-weather events (D-07, stretch).

Used later to close docking windows during strong geomagnetic storms (P2 extension).
API docs: https://api.nasa.gov (DONKI section). ``DEMO_KEY`` works but is heavily
rate-limited; set ``NASA_API_KEY`` for real use. The key is never written to snapshots.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any, Literal

import httpx
from pydantic import BaseModel, ConfigDict, SecretStr

from core.ingestion.errors import FetchError
from core.ingestion.http import RetryPolicy, build_client, raise_for_status, request_with_retry

DONKI_URL = "https://api.nasa.gov/DONKI"

DonkiEvent = Literal["GST", "FLR", "CME", "SEP", "IPS", "MPC", "RBE", "HSS"]
DONKI_EVENTS: dict[str, str] = {
    "GST": "Geomagnetic storms (with Kp index observations)",
    "FLR": "Solar flares",
    "CME": "Coronal mass ejections",
    "SEP": "Solar energetic particle events",
    "IPS": "Interplanetary shocks",
    "MPC": "Magnetopause crossings",
    "RBE": "Radiation belt enhancements",
    "HSS": "High-speed solar wind streams",
}


@dataclass(frozen=True)
class DonkiResult:
    content: bytes  # normalized JSON array
    url: str
    params: dict[str, str]  # without the API key
    event: DonkiEvent
    records: list[dict[str, Any]]


class KpObservation(BaseModel):
    model_config = ConfigDict(frozen=True)

    observed_time: datetime
    kp_index: float
    source: str | None = None


class GeomagneticStorm(BaseModel):
    model_config = ConfigDict(frozen=True)

    gst_id: str
    start_time: datetime
    observations: list[KpObservation]

    @property
    def max_kp(self) -> float:
        return max((o.kp_index for o in self.observations), default=0.0)

    @property
    def noaa_g_scale(self) -> int:
        """NOAA G-scale (0-5) from the peak Kp: G1 = Kp 5 ... G5 = Kp 9."""
        return max(0, min(5, int(self.max_kp) - 4))


class SolarFlare(BaseModel):
    model_config = ConfigDict(frozen=True)

    flr_id: str
    begin_time: datetime
    peak_time: datetime | None
    end_time: datetime | None
    class_type: str | None


def _dt(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def parse_storms(records: list[dict[str, Any]]) -> list[GeomagneticStorm]:
    return [
        GeomagneticStorm(
            gst_id=r["gstID"],
            start_time=datetime.fromisoformat(r["startTime"]),
            observations=[
                KpObservation(
                    observed_time=datetime.fromisoformat(kp["observedTime"]),
                    kp_index=float(kp["kpIndex"]),
                    source=kp.get("source"),
                )
                for kp in (r.get("allKpIndex") or [])
            ],
        )
        for r in records
    ]


def parse_flares(records: list[dict[str, Any]]) -> list[SolarFlare]:
    return [
        SolarFlare(
            flr_id=r["flrID"],
            begin_time=datetime.fromisoformat(r["beginTime"]),
            peak_time=_dt(r.get("peakTime")),
            end_time=_dt(r.get("endTime")),
            class_type=r.get("classType"),
        )
        for r in records
    ]


class DonkiClient:
    def __init__(
        self,
        api_key: SecretStr | str = "DEMO_KEY",
        client: httpx.Client | None = None,
        *,
        base_url: str = DONKI_URL,
        retry: RetryPolicy | None = None,
        timeout_s: float = 60.0,
    ):
        self._api_key = api_key if isinstance(api_key, SecretStr) else SecretStr(api_key)
        self._client = client or build_client(timeout_s)
        self._owns_client = client is None
        self.base_url = base_url.rstrip("/")
        self.retry = retry or RetryPolicy()

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> DonkiClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def events(self, event: DonkiEvent, start: date, end: date) -> DonkiResult:
        if event not in DONKI_EVENTS:
            raise ValueError(f"unknown DONKI event type {event!r}")
        if end < start:
            raise ValueError("end must not be before start")
        url = f"{self.base_url}/{event}"
        public_params = {"startDate": start.isoformat(), "endDate": end.isoformat()}
        response = request_with_retry(
            self._client,
            "GET",
            url,
            params=public_params | {"api_key": self._api_key.get_secret_value()},
            policy=self.retry,
        )
        raise_for_status(response, "NASA DONKI")

        text = response.text.strip()
        try:
            records: list[dict[str, Any]] = json.loads(text) if text else []
        except json.JSONDecodeError as exc:
            raise FetchError(f"DONKI returned invalid JSON: {text[:200]!r}") from exc
        if not isinstance(records, list):
            raise FetchError(f"DONKI returned an unexpected payload: {text[:200]!r}")
        return DonkiResult(
            content=json.dumps(records, indent=1).encode(),
            url=url,
            params=public_params,
            event=event,
            records=records,
        )

    def storms(self, start: date, end: date) -> list[GeomagneticStorm]:
        return parse_storms(self.events("GST", start, end).records)

    def flares(self, start: date, end: date) -> list[SolarFlare]:
        return parse_flares(self.events("FLR", start, end).records)
