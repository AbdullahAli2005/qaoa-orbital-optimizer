import json
from pathlib import Path

import pytest

import cli
from tests import fixtures as fx


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = cli.main(["--snapshots-dir", str(fx.SNAPSHOTS_DIR), "problem", *args])
    out, err = capsys.readouterr()
    return code, out, err


def test_p1_build_save_check_show(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys,
        "p1",
        fx.STARLINK_SAMPLE,
        "--hours",
        "12",
        "--target-qubits",
        "8",
        "--instances-dir",
        str(tmp_path),
        "--json",
    )
    data = json.loads(out)
    assert code == 0 and data["summary"]["n_qubits"] <= 8
    inst_id = data["summary"]["id"]
    assert (tmp_path / f"{inst_id}.json").is_file()

    code, out, _ = run(capsys, "check", inst_id, "--instances-dir", str(tmp_path))
    assert code == 0 and "VALID" in out and "optimal plan" in out

    code, out, _ = run(
        capsys, "show", inst_id, "--instances-dir", str(tmp_path), "--qubo", "--ising"
    )
    shown = json.loads(out)
    assert shown["summary"]["id"] == inst_id
    assert len(shown["qubo"]["linear"]) == shown["summary"]["n_qubits"]
    assert shown["ising"]["terms"]

    code, out, _ = run(capsys, "list", "--instances-dir", str(tmp_path))
    assert inst_id in out


def test_p1_without_decision_variables_is_a_clean_error(capsys: pytest.CaptureFixture[str]) -> None:
    code, _, err = run(capsys, "p1", fx.VISUAL, "--hours", "24")
    assert code == 1 and "no decision variables" in err


def test_p2_with_real_station_orbit(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys,
        "p2",
        "--vehicles",
        "3",
        "--seed",
        "1",
        "--snapshot-id",
        fx.STATIONS,
        "--instances-dir",
        str(tmp_path),
    )
    assert code == 0 and "candidates" in out and "lighting" in out
    (path,) = tmp_path.glob("inst_*.json")
    code, out, _ = run(capsys, "check", str(path))
    assert code == 0 and "VALID" in out
    assert "-> fwd" in out or "-> zenith" in out  # crew vehicles only fit these ports


def test_synthetic_and_check_json(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys,
        "synthetic",
        "--kind",
        "max_independent_set",
        "--family",
        "regular",
        "--n",
        "10",
        "--seed",
        "2",
        "--save",
        "--instances-dir",
        str(tmp_path),
    )
    assert code == 0 and "10 qubits" in out
    (path,) = tmp_path.glob("inst_*.json")
    code, out, _ = run(capsys, "check", str(path), "--json")
    report = json.loads(out)
    assert code == 0 and report["all_minimizers_feasible"] and report["checked_exhaustively"]


def test_unknown_instance(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit, match="no instance"):
        run(capsys, "check", "inst_doesnotexist")
