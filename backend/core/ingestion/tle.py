"""TLE and OMM parsing with strict validation (D-08).

Handles:
- 3-line (named) and 2-line element sets, including Space-Track's ``0 NAME`` name lines
- Alpha-5 catalog numbers (``A0001`` == 100001)
- implied-decimal exponent fields (``-11606-4`` == -0.11606e-4)
- OMM records (CelesTrak/Space-Track ``FORMAT=json``), converted through ``sgp4`` so both
  formats end up as the same :class:`TLE` model.

Reference: https://celestrak.org/columns/v04n03/ (TLE format), CCSDS 502.0-B-3 (OMM).
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from pydantic import BaseModel, ConfigDict, computed_field
from sgp4 import exporter, omm
from sgp4.api import Satrec

from core.ingestion.errors import TLEParseError

MU_EARTH_KM3_S2 = 398600.4418
R_EARTH_KM = 6378.137
TLE_LINE_LENGTH = 69

_ALPHA5 = "ABCDEFGHJKLMNPQRSTUVWXYZ"  # I and O are skipped to avoid confusion with 1 and 0


def checksum(line: str) -> int:
    """TLE modulo-10 checksum over the first 68 columns (digits count, '-' counts 1)."""
    total = 0
    for ch in line[:68]:
        if ch.isdigit():
            total += int(ch)
        elif ch == "-":
            total += 1
    return total % 10


def decode_catalog_number(field: str) -> int:
    """Decode a 5-character catalog number, including the Alpha-5 extension."""
    field = field.strip()
    if not field:
        raise TLEParseError("empty catalog number")
    head = field[0].upper()
    if head.isdigit():
        return int(field)
    if head not in _ALPHA5:
        raise TLEParseError(f"invalid Alpha-5 catalog number: {field!r}")
    return (_ALPHA5.index(head) + 10) * 10_000 + int(field[1:])


def _implied_decimal(field: str) -> float:
    """Parse fields like ``' 14361-3'`` → 0.14361e-3 and ``'-11606-4'`` → -0.11606e-4."""
    s = field.strip()
    if not s:
        return 0.0
    sign = -1.0 if s[0] == "-" else 1.0
    s = s.lstrip("+-")
    mantissa, exponent = s[:-2], s[-2:]
    return sign * float(f"0.{mantissa}") * 10.0 ** int(exponent)


def _float(field: str, what: str) -> float:
    try:
        return float(field.strip() or 0.0)
    except ValueError as exc:
        raise TLEParseError(f"invalid {what}: {field!r}") from exc


def _epoch(year2: str, day: str) -> datetime:
    yy = int(year2)
    year = yy + (1900 if yy >= 57 else 2000)
    return datetime(year, 1, 1, tzinfo=UTC) + timedelta(days=float(day) - 1.0)


def _intl_designator(field: str) -> str | None:
    """``'98067A  '`` → ``'1998-067A'``; blank (e.g. analyst objects) → ``None``."""
    field = field.strip()
    if len(field) < 5 or not field[:5].isdigit():
        return None
    yy = int(field[:2])
    year = yy + (1900 if yy >= 57 else 2000)
    return f"{year}-{field[2:5]}{field[5:]}"


class TLE(BaseModel):
    """One validated element set. Angles in degrees, mean motion in rev/day."""

    model_config = ConfigDict(frozen=True)

    name: str
    line1: str
    line2: str
    norad_id: int
    classification: str
    intl_designator: str | None
    epoch: datetime
    mean_motion_dot: float
    mean_motion_ddot: float
    bstar: float
    element_set_no: int
    inclination_deg: float
    raan_deg: float
    eccentricity: float
    arg_perigee_deg: float
    mean_anomaly_deg: float
    mean_motion_rev_per_day: float
    rev_number: int
    object_type_hint: str | None = None  # e.g. OMM/SATCAT OBJECT_TYPE when available
    # Original OMM key/values (as strings) when this record came from OMM. The fixed-width
    # TLE lines cannot hold OMM's full precision, so propagation uses these instead.
    omm_fields: dict[str, str] | None = None

    @computed_field  # type: ignore[prop-decorator]
    @property
    def period_min(self) -> float:
        return 1440.0 / self.mean_motion_rev_per_day

    @computed_field  # type: ignore[prop-decorator]
    @property
    def semi_major_axis_km(self) -> float:
        n_rad_s = self.mean_motion_rev_per_day * 2.0 * math.pi / 86400.0
        return float((MU_EARTH_KM3_S2 / n_rad_s**2) ** (1.0 / 3.0))

    @computed_field  # type: ignore[prop-decorator]
    @property
    def perigee_alt_km(self) -> float:
        return self.semi_major_axis_km * (1.0 - self.eccentricity) - R_EARTH_KM

    @computed_field  # type: ignore[prop-decorator]
    @property
    def apogee_alt_km(self) -> float:
        return self.semi_major_axis_km * (1.0 + self.eccentricity) - R_EARTH_KM

    def to_satrec(self) -> Satrec:
        """An ``sgp4`` satellite record ready for propagation (full OMM precision if available)."""
        if self.omm_fields is not None:
            sat = Satrec()
            omm.initialize(sat, self.omm_fields)
            return sat
        return Satrec.twoline2rv(self.line1, self.line2)

    def age_days(self, at: datetime | None = None) -> float:
        at = at or datetime.now(UTC)
        return (at - self.epoch).total_seconds() / 86400.0


def parse_tle(line1: str, line2: str, name: str | None = None) -> TLE:
    """Validate and parse a single two-line element set."""
    l1, l2 = line1.rstrip(), line2.rstrip()
    for idx, line in ((1, l1), (2, l2)):
        if len(line) != TLE_LINE_LENGTH:
            raise TLEParseError(f"line {idx} has length {len(line)}, expected 69: {line!r}")
        if line[0] != str(idx) or line[1] != " ":
            raise TLEParseError(f"line {idx} must start with '{idx} ': {line!r}")
        if not line[68].isdigit() or checksum(line) != int(line[68]):
            raise TLEParseError(
                f"line {idx} checksum mismatch (expected {checksum(line)}): {line!r}"
            )

    sat1, sat2 = decode_catalog_number(l1[2:7]), decode_catalog_number(l2[2:7])
    if sat1 != sat2:
        raise TLEParseError(f"catalog number mismatch between lines: {sat1} vs {sat2}")

    try:
        epoch = _epoch(l1[18:20], l1[20:32])
        tle = TLE(
            name=(name or "").strip() or str(sat1),
            line1=l1,
            line2=l2,
            norad_id=sat1,
            classification=l1[7].strip() or "U",
            intl_designator=_intl_designator(l1[9:17]),
            epoch=epoch,
            mean_motion_dot=_float(l1[33:43], "mean motion dot"),
            mean_motion_ddot=_implied_decimal(l1[44:52]),
            bstar=_implied_decimal(l1[53:61]),
            element_set_no=int(l1[64:68].strip() or 0),
            inclination_deg=_float(l2[8:16], "inclination"),
            raan_deg=_float(l2[17:25], "RAAN"),
            eccentricity=float(f"0.{l2[26:33].strip()}"),
            arg_perigee_deg=_float(l2[34:42], "argument of perigee"),
            mean_anomaly_deg=_float(l2[43:51], "mean anomaly"),
            mean_motion_rev_per_day=_float(l2[52:63], "mean motion"),
            rev_number=int(l2[63:68].strip() or 0),
        )
    except (ValueError, IndexError) as exc:
        raise TLEParseError(f"malformed TLE for {sat1}: {exc}") from exc

    if not 0.0 <= tle.inclination_deg <= 180.0:
        raise TLEParseError(f"inclination out of range for {sat1}: {tle.inclination_deg}")
    if not 0.0 <= tle.eccentricity < 1.0:
        raise TLEParseError(f"eccentricity out of range for {sat1}: {tle.eccentricity}")
    if tle.mean_motion_rev_per_day <= 0.0:
        raise TLEParseError(f"non-positive mean motion for {sat1}")
    return tle


def _clean_name(line: str) -> str:
    name = line.strip()
    if name.startswith("0 "):  # Space-Track 3LE convention
        name = name[2:].strip()
    return name


def parse_tle_text(text: str, *, strict: bool = True) -> tuple[list[TLE], list[TLEParseError]]:
    """Parse a block of 2LE/3LE text.

    With ``strict=True`` the first invalid record raises; otherwise invalid records are
    skipped and returned as the second element so callers can report them.
    """
    lines = [ln.rstrip("\r") for ln in text.splitlines() if ln.strip()]
    tles: list[TLE] = []
    errors: list[TLEParseError] = []
    pending_name: str | None = None
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.startswith("1 ") and i + 1 < len(lines) and lines[i + 1].startswith("2 "):
            try:
                tles.append(parse_tle(line, lines[i + 1], pending_name))
            except TLEParseError as exc:
                if strict:
                    raise
                errors.append(exc)
            pending_name = None
            i += 2
            continue
        if line.startswith(("1 ", "2 ")):
            orphan = TLEParseError(f"orphan TLE line {i + 1}: {line!r}")
            if strict:
                raise orphan
            errors.append(orphan)
            pending_name = None
        else:
            pending_name = _clean_name(line)
        i += 1
    return tles, errors


def _omm_epoch(value: str) -> datetime:
    epoch = datetime.fromisoformat(value)
    return epoch.replace(tzinfo=UTC) if epoch.tzinfo is None else epoch.astimezone(UTC)


def parse_omm_record(record: Mapping[str, Any]) -> TLE:
    """Convert one OMM (JSON key/value) record into a :class:`TLE`.

    The equivalent TLE lines are generated through ``sgp4`` (and validated like any TLE),
    but element values, epoch and propagation keep the OMM's full precision.
    """
    name = str(record.get("OBJECT_NAME", ""))
    try:
        fields = {k: str(v) for k, v in record.items() if v is not None}
        sat = Satrec()
        omm.initialize(sat, fields)
        line1, line2 = exporter.export_tle(sat)
        tle = parse_tle(line1, line2, name)
        precise = {
            "epoch": _omm_epoch(fields["EPOCH"]),
            "inclination_deg": float(fields["INCLINATION"]),
            "raan_deg": float(fields["RA_OF_ASC_NODE"]),
            "eccentricity": float(fields["ECCENTRICITY"]),
            "arg_perigee_deg": float(fields["ARG_OF_PERICENTER"]),
            "mean_anomaly_deg": float(fields["MEAN_ANOMALY"]),
            "mean_motion_rev_per_day": float(fields["MEAN_MOTION"]),
            "bstar": float(fields["BSTAR"]),
            "mean_motion_dot": float(fields["MEAN_MOTION_DOT"]),
            "mean_motion_ddot": float(fields["MEAN_MOTION_DDOT"]),
            "omm_fields": fields,
        }
    except (KeyError, ValueError) as exc:
        raise TLEParseError(f"invalid OMM record for {name or '?'}: {exc}") from exc
    if record.get("OBJECT_TYPE"):
        precise["object_type_hint"] = str(record["OBJECT_TYPE"])
    return tle.model_copy(update=precise)


def parse_omm_records(
    records: Iterable[Mapping[str, Any]], *, strict: bool = True
) -> tuple[list[TLE], list[TLEParseError]]:
    tles: list[TLE] = []
    errors: list[TLEParseError] = []
    for record in records:
        try:
            tles.append(parse_omm_record(record))
        except TLEParseError as exc:
            if strict:
                raise
            errors.append(exc)
    return tles, errors
