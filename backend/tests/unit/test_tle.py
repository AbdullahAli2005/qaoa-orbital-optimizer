from datetime import UTC, datetime

import pytest
from sgp4.api import SGP4_ERRORS, Satrec

from core.ingestion.errors import TLEParseError
from core.ingestion.tle import (
    checksum,
    decode_catalog_number,
    parse_omm_record,
    parse_tle,
    parse_tle_text,
)

# Real ISS element set from the committed stations fixture.
ISS_L1 = "1 25544U 98067A   26291.46721112  .00007452  00000+0  14361-3 0  9999"
ISS_L2 = "2 25544  51.6327  50.0298 0006784 279.2532  80.7689 15.48923373590866"

# Classic 2008 ISS example (negative ndot and B*), widely used in TLE documentation.
OLD_L1 = "1 25544U 98067A   08264.51782528 -.00002182  00000-0 -11606-4 0  2927"
OLD_L2 = "2 25544  51.6416 247.4627 0006703 130.5360 325.0288 15.72125391563537"


def with_checksum(line: str) -> str:
    """Replace column 69 with the correct checksum (to build deliberately-edited lines)."""
    return line[:68] + str(checksum(line))


def test_checksum_matches_real_lines() -> None:
    for line in (ISS_L1, ISS_L2, OLD_L1, OLD_L2):
        assert checksum(line) == int(line[68])


def test_parse_iss_fields() -> None:
    tle = parse_tle(ISS_L1, ISS_L2, "ISS (ZARYA)            ")
    assert tle.name == "ISS (ZARYA)"
    assert tle.norad_id == 25544
    assert tle.classification == "U"
    assert tle.intl_designator == "1998-067A"
    assert tle.epoch == datetime(2026, 10, 18, 11, 12, 47, 40768, tzinfo=UTC)
    assert tle.inclination_deg == pytest.approx(51.6327)
    assert tle.raan_deg == pytest.approx(50.0298)
    assert tle.eccentricity == pytest.approx(0.0006784)
    assert tle.arg_perigee_deg == pytest.approx(279.2532)
    assert tle.mean_anomaly_deg == pytest.approx(80.7689)
    assert tle.mean_motion_rev_per_day == pytest.approx(15.48923373)
    assert tle.mean_motion_dot == pytest.approx(0.00007452)
    assert tle.bstar == pytest.approx(0.14361e-3)
    assert tle.element_set_no == 999
    assert tle.rev_number == 59086


def test_derived_orbit_quantities_are_physical() -> None:
    tle = parse_tle(ISS_L1, ISS_L2)
    assert tle.period_min == pytest.approx(92.97, abs=0.01)
    assert 400 < tle.perigee_alt_km < tle.apogee_alt_km < 440
    assert tle.semi_major_axis_km == pytest.approx(6798, abs=5)


def test_negative_implied_decimal_fields_and_old_epoch() -> None:
    tle = parse_tle(OLD_L1, OLD_L2)
    assert tle.mean_motion_dot == pytest.approx(-0.00002182)
    assert tle.bstar == pytest.approx(-0.11606e-4)
    assert tle.mean_motion_ddot == 0.0
    assert tle.epoch.year == 2008
    assert tle.epoch.timetuple().tm_yday == 264
    assert tle.rev_number == 56353


def test_unnamed_record_gets_norad_id_as_name() -> None:
    assert parse_tle(ISS_L1, ISS_L2).name == "25544"


def test_to_satrec_propagates() -> None:
    sat = parse_tle(ISS_L1, ISS_L2).to_satrec()
    err, r, _v = sat.sgp4(sat.jdsatepoch, sat.jdsatepochF + 0.5)
    assert err == 0, SGP4_ERRORS[err]
    radius = sum(c * c for c in r) ** 0.5
    assert 6700 < radius < 6900


@pytest.mark.parametrize(
    ("field", "expected"),
    [
        ("25544", 25544),
        ("00005", 5),
        ("A0000", 100000),
        ("A0057", 100057),
        ("H9999", 179999),
        ("J0000", 180000),
        ("P0000", 230000),
        ("Z9999", 339999),
    ],
)
def test_alpha5_decoding(field: str, expected: int) -> None:
    assert decode_catalog_number(field) == expected


@pytest.mark.parametrize("field", ["I0001", "O0001", "", "!1234"])
def test_alpha5_rejects_invalid(field: str) -> None:
    with pytest.raises(TLEParseError):
        decode_catalog_number(field)


@pytest.mark.parametrize(
    ("l1", "l2", "match"),
    [
        (ISS_L1[:-1] + "0", ISS_L2, "checksum"),
        (ISS_L1, ISS_L2[:-1] + "0", "checksum"),
        (ISS_L1[:60], ISS_L2, "length"),
        (ISS_L2, ISS_L1, "must start"),
        (ISS_L1, with_checksum(ISS_L2[:2] + "25545" + ISS_L2[7:]), "mismatch"),
        (ISS_L1, with_checksum(ISS_L2[:8] + "191.0000" + ISS_L2[16:]), "inclination"),
    ],
)
def test_invalid_tles_are_rejected(l1: str, l2: str, match: str) -> None:
    with pytest.raises(TLEParseError, match=match):
        parse_tle(l1, l2)


def test_parse_text_handles_2le_3le_and_spacetrack_names() -> None:
    text = f"ISS (ZARYA)\n{ISS_L1}\n{ISS_L2}\n\n0 OLD ISS\r\n{OLD_L1}\r\n{OLD_L2}\r\n{ISS_L1}\n{ISS_L2}\n"
    tles, errors = parse_tle_text(text)
    assert errors == []
    assert [t.name for t in tles] == ["ISS (ZARYA)", "OLD ISS", "25544"]


def test_parse_text_lenient_collects_errors() -> None:
    bad = ISS_L1[:-1] + "0"
    text = f"BAD\n{bad}\n{ISS_L2}\nORPHAN\n{ISS_L2}\nGOOD\n{ISS_L1}\n{ISS_L2}\n"
    tles, errors = parse_tle_text(text, strict=False)
    assert [t.name for t in tles] == ["GOOD"]
    assert len(errors) == 2
    with pytest.raises(TLEParseError):
        parse_tle_text(text, strict=True)


OMM_SOYUZ = {
    "OBJECT_NAME": "SOYUZ-MS 29",
    "OBJECT_ID": "2026-162A",
    "EPOCH": "2026-10-18T03:28:15.076416",
    "MEAN_MOTION": 15.48918166,
    "ECCENTRICITY": 0.00067803,
    "INCLINATION": 51.6328,
    "RA_OF_ASC_NODE": 51.6259,
    "ARG_OF_PERICENTER": 277.7856,
    "MEAN_ANOMALY": 82.2363,
    "EPHEMERIS_TYPE": 0,
    "CLASSIFICATION_TYPE": "U",
    "NORAD_CAT_ID": 100057,
    "ELEMENT_SET_NO": 999,
    "REV_AT_EPOCH": 59074,
    "BSTAR": 0.00014456442,
    "MEAN_MOTION_DOT": 7.503e-05,
    "MEAN_MOTION_DDOT": 0,
}


def test_omm_with_six_digit_norad_id_round_trips_via_alpha5() -> None:
    tle = parse_omm_record(OMM_SOYUZ)
    assert tle.norad_id == 100057
    assert tle.line1[2:7] == "A0057"
    assert tle.name == "SOYUZ-MS 29"
    assert tle.intl_designator == "2026-162A"
    assert tle.inclination_deg == pytest.approx(51.6328)
    assert tle.eccentricity == pytest.approx(0.00067803)
    assert tle.epoch == datetime(2026, 10, 18, 3, 28, 15, 76416, tzinfo=UTC)


def test_omm_object_type_hint_is_kept() -> None:
    tle = parse_omm_record(OMM_SOYUZ | {"OBJECT_TYPE": "PAYLOAD"})
    assert tle.object_type_hint == "PAYLOAD"


def test_omm_missing_fields_raise() -> None:
    with pytest.raises(TLEParseError):
        parse_omm_record({"OBJECT_NAME": "BROKEN"})


def test_omm_keeps_full_precision_for_propagation() -> None:
    tle = parse_omm_record(OMM_SOYUZ)
    assert tle.eccentricity == 0.00067803  # TLE text can only hold 0.0006780
    assert tle.bstar == pytest.approx(0.00014456442, rel=1e-12)
    sat = tle.to_satrec()
    assert sat.ecco == pytest.approx(0.00067803, rel=1e-12)
    assert sat.bstar == pytest.approx(0.00014456442, rel=1e-12)
    # The lossy TLE lines alone would give a slightly different satellite record.
    assert Satrec.twoline2rv(tle.line1, tle.line2).ecco != sat.ecco
