import json
from pathlib import Path

import pytest

import cli
from tests import fixtures as fx


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str]:
    code = cli.main(["--snapshots-dir", str(fx.SNAPSHOTS_DIR), "orbit", *args])
    out, _ = capsys.readouterr()
    return code, out


def test_propagate_geodetic(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(
        capsys,
        "propagate",
        fx.STATIONS,
        "--norad",
        "25544",
        "--frame",
        "geodetic",
        "--hours",
        "1",
        "--step",
        "600",
        "--json",
    )
    data = json.loads(out)
    assert code == 0 and data["frame"] == "geodetic" and len(data["states"]) == 7
    for s in data["states"]:
        assert abs(s["lat_deg"]) <= 52.0 and 400 < s["alt_km"] < 440  # ISS inclination/altitude


def test_propagate_table_and_unknown_object(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, "propagate", fx.STATIONS, "--norad", "25544", "--hours", "0.2")
    assert code == 0 and "ISS (ZARYA)" in out
    with pytest.raises(SystemExit, match="not in snapshot"):
        run(capsys, "propagate", fx.STATIONS, "--norad", "1")


def test_conjunctions_json_to_file(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out_file = tmp_path / "conj.json"
    code, out = run(
        capsys, "conjunctions", fx.STARLINK_SAMPLE, "--hours", "4", "--out", str(out_file)
    )
    data = json.loads(out_file.read_text())
    assert code == 0 and "wrote" in out
    assert data["snapshot_id"] == fx.STARLINK_SAMPLE
    assert data["stats"]["n_events"] == len(data["events"]) > 0
    assert {"tca", "miss_distance_km", "pc", "risk_level"} <= set(data["events"][0])


def test_conjunctions_table_with_primary(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(capsys, "conjunctions", fx.STATIONS, "--hours", "6", "--primary", "25544")
    assert code == 0 and "co-orbiting (excluded)" in out and "POISK" in out


def test_windows(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(
        capsys, "windows", fx.STATIONS, "--hours", "12", "--stations", "houston", "--json"
    )
    data = json.loads(out)
    assert code == 0 and 0.5 < data["sunlit_fraction"] < 0.8
    assert {w["kind"] for w in data["lighting"]} == {"sunlit", "penumbra", "umbra"}
    assert list(data["passes"]) == ["houston"]
    with pytest.raises(SystemExit, match="unknown stations"):
        run(capsys, "windows", fx.STATIONS, "--stations", "atlantis")


def test_validate(capsys: pytest.CaptureFixture[str]) -> None:
    code, out = run(
        capsys, "validate", "--tle-snapshot", fx.STATIONS, "--horizons-snapshot", fx.HORIZONS_ISS
    )
    assert code == 0 and "| radial (km) |" in out and "73 samples" in out
