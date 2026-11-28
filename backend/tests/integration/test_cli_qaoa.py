import json
from pathlib import Path

import pytest

import cli
from core.problems import save_instance, synthetic_problem


@pytest.fixture
def instance(tmp_path: Path) -> Path:
    return save_instance(synthetic_problem("max_independent_set", "regular", 8, seed=2), tmp_path)


def test_solve_with_qaoa(instance: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        [
            "solve",
            str(instance),
            "--solver",
            "warm_start_qaoa",
            "--set",
            "p=2",
            "maxiter=50",
            "--json",
        ]
    )
    data = json.loads(capsys.readouterr().out)
    assert code == 0 and data["family"] == "quantum" and data["config"]["p"] == 2
    assert data["feasible"] and data["extras"]["success_probability"] > 0


def test_compare_includes_quantum(instance: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = cli.main(
        ["solve", str(instance), "--compare", "--solvers", "cpsat", "qaoa", "cvar_qaoa"]
    )
    out = capsys.readouterr().out
    assert code == 0 and "qaoa" in out and "cvar_qaoa" in out and "optimum:" in out


def test_solvers_lists_quantum(capsys: pytest.CaptureFixture[str]) -> None:
    cli.main(["solvers"])
    out = capsys.readouterr().out
    assert "warm_start_qaoa" in out and "quantum" in out


@pytest.mark.slow
def test_ibm_dry_run_script(tmp_path: Path) -> None:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))
    import ibm_run

    out = tmp_path / "e7.json"
    assert ibm_run.main(["--shots", "1500", "--p", "1", "--out", str(out)]) == 0
    report = json.loads(out.read_text())
    assert report["mode"].startswith("dry run")
    assert set(report["runs"]) == {"ideal", "noisy_sim", "device"}
    assert report["runs"]["device"]["backend"]["mode"] == "local (dry run)"
    assert (
        0
        <= report["tv_distance_noisy_sim_vs_device"]
        < report["tv_distance_ideal_vs_device"] + 0.05
    )
    with pytest.raises(SystemExit):
        ibm_run.main(["--real", "--device", "fake_brisbane"])
