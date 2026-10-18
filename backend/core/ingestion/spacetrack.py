"""Optional Space-Track.org client (D-04).

Requires a free account; credentials come from ``SPACETRACK_USER`` / ``SPACETRACK_PASS``.
Space-Track's usage policy caps clients at 30 requests/minute and 300/hour, so this client
throttles itself and should be used through the snapshot cache.

API docs: https://www.space-track.org/documentation#/api
"""

from __future__ import annotations

import contextlib
import json
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal
from urllib.parse import quote

import httpx
from pydantic import SecretStr

from core.ingestion.errors import FetchError, NotConfiguredError
from core.ingestion.http import RetryPolicy, build_client, raise_for_status, request_with_retry
from core.ingestion.tle import parse_omm_records, parse_tle_text

BASE_URL = "https://www.space-track.org"
MIN_INTERVAL_S = 2.1  # stays under 30 requests/minute

SpaceTrackFormat = Literal["3le", "json"]
SpaceTrackObjectType = Literal["PAYLOAD", "ROCKET BODY", "DEBRIS", "UNKNOWN"]


@dataclass(frozen=True)
class SpaceTrackResult:
    content: bytes
    query_path: str
    fmt: SpaceTrackFormat
    n_objects: int
    n_invalid: int


class SpaceTrackClient:
    """Session-based client. Use as a context manager so the session is logged out."""

    def __init__(
        self,
        username: str | None,
        password: SecretStr | str | None,
        client: httpx.Client | None = None,
        *,
        base_url: str = BASE_URL,
        retry: RetryPolicy | None = None,
        min_interval_s: float = MIN_INTERVAL_S,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not username or not password:
            raise NotConfiguredError(
                "Space-Track needs SPACETRACK_USER and SPACETRACK_PASS in the environment"
            )
        self._username = username
        self._password = password if isinstance(password, SecretStr) else SecretStr(password)
        self._client = client or build_client(90.0)
        self._owns_client = client is None
        self.base_url = base_url.rstrip("/")
        self.retry = retry or RetryPolicy()
        self._min_interval_s = min_interval_s
        self._clock = clock
        self._sleep = sleep
        self._last_request: float | None = None
        self._logged_in = False

    # ------------------------------------------------------------ session

    def __enter__(self) -> SpaceTrackClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        if self._logged_in:
            with contextlib.suppress(FetchError):
                self._request("GET", "/ajaxauth/logout")
            self._logged_in = False
        if self._owns_client:
            self._client.close()

    def _throttle(self) -> None:
        if self._last_request is not None:
            wait = self._min_interval_s - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _request(
        self, method: str, path: str, data: dict[str, str] | None = None
    ) -> httpx.Response:
        self._throttle()
        return request_with_retry(
            self._client,
            method,
            f"{self.base_url}{path}",
            data=data,
            policy=self.retry,
            sleep=self._sleep,
        )

    def login(self) -> None:
        response = self._request(
            "POST",
            "/ajaxauth/login",
            data={"identity": self._username, "password": self._password.get_secret_value()},
        )
        raise_for_status(response, "Space-Track")
        if "failed" in response.text.lower():
            raise NotConfiguredError("Space-Track login failed: check SPACETRACK_USER/PASS")
        self._logged_in = True

    # ------------------------------------------------------------ queries

    def query(self, path: str, fmt: SpaceTrackFormat = "3le") -> SpaceTrackResult:
        """Run a raw ``basicspacedata`` query path, e.g. ``/class/gp/NORAD_CAT_ID/25544``."""
        if not self._logged_in:
            self.login()
        full_path = f"/basicspacedata/query{path}/format/{fmt}"
        response = self._request("GET", full_path)
        raise_for_status(response, "Space-Track")

        if fmt == "3le":
            tles, errors = parse_tle_text(response.text, strict=False)
        else:
            try:
                records: list[dict[str, Any]] = json.loads(response.text)
            except json.JSONDecodeError as exc:
                raise FetchError(f"Space-Track returned invalid JSON: {exc}") from exc
            tles, errors = parse_omm_records(records, strict=False)
        return SpaceTrackResult(
            content=response.content,
            query_path=full_path,
            fmt=fmt,
            n_objects=len(tles),
            n_invalid=len(errors),
        )

    def latest_gp(
        self, norad_ids: Iterable[int], fmt: SpaceTrackFormat = "3le"
    ) -> SpaceTrackResult:
        """Newest element set for each of ``norad_ids``."""
        ids = ",".join(str(i) for i in dict.fromkeys(norad_ids))
        if not ids:
            raise ValueError("norad_ids must not be empty")
        return self.query(f"/class/gp/NORAD_CAT_ID/{ids}/orderby/NORAD_CAT_ID", fmt)

    def gp_history(
        self, norad_id: int, start: date, end: date, fmt: SpaceTrackFormat = "3le"
    ) -> SpaceTrackResult:
        """All element sets for one object with epochs in ``[start, end)``."""
        epoch = f"{start.isoformat()}--{end.isoformat()}"
        return self.query(
            f"/class/gp_history/NORAD_CAT_ID/{norad_id}/EPOCH/{epoch}/orderby/{quote('EPOCH asc')}",
            fmt,
        )

    def on_orbit(
        self,
        object_type: SpaceTrackObjectType | None = None,
        *,
        max_epoch_age_days: int = 30,
        fmt: SpaceTrackFormat = "json",
    ) -> SpaceTrackResult:
        """Current element sets for on-orbit (not decayed) objects, optionally by type.

        JSON is the default because it carries ``OBJECT_TYPE``, which 3LE does not.
        """
        path = f"/class/gp/DECAY_DATE/null-val/EPOCH/%3Enow-{max_epoch_age_days}"
        if object_type:
            path += f"/OBJECT_TYPE/{quote(object_type)}"
        return self.query(path + "/orderby/NORAD_CAT_ID", fmt)
