import json
import shutil
from pathlib import Path

import pytest

import cli
from tests import fixtures as fx


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = cli.main(["--snapshots-dir", str(fx.SNAPSHOTS_DIR), *args])
    out, err = capsys.readouterr()
    return code, out, err


def test_list(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "data", "list")
    assert code == 0
    for snapshot_id in fx.ALL_SNAPSHOTS:
        assert snapshot_id in out


def test_list_json_filtered(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "data", "list", "--source", "horizons", "--json")
    assert code == 0
    assert [m["id"] for m in json.loads(out)] == [fx.HORIZONS_ISS]


def test_show(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "data", "show", fx.STATIONS)
    assert code == 0
    assert json.loads(out)["n_objects"] == 21


def test_verify_all(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "data", "verify")
    assert code == 0
    assert out.count("OK") == len(fx.ALL_SNAPSHOTS)


def test_verify_detects_tampering(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = tmp_path / "snaps"
    shutil.copytree(fx.SNAPSHOTS_DIR, root)
    (gp,) = root.glob("celestrak/*/stations/gp.json")
    gp.write_text("[]")
    code = cli.main(["--snapshots-dir", str(root), "data", "verify"])
    out, _ = capsys.readouterr()
    assert code == 1
    assert f"FAIL {fx.STATIONS}: gp.json: SHA-256 mismatch" in out


def test_catalog_filters(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys, "data", "catalog", fx.VISUAL, "--type", "rocket_body", "--json", "--limit", "0"
    )
    rows = json.loads(out)
    assert code == 0 and rows
    assert {r["object_type"] for r in rows} == {"rocket_body"}

    code, out, _ = run(capsys, "data", "catalog", fx.STATIONS, "--name", "iss")
    assert code == 0
    assert "ISS (ZARYA)" in out and "CSS" not in out


def test_missing_snapshot_is_a_clean_error(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "data", "show", "snap_2026-01-01_celestrak_nope")
    assert code == 1
    assert "not found" in err


def test_kernels_listing(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "data", "kernels")
    assert code == 0
    assert "naif0012.tls" in out and "de440s.bsp" in out
