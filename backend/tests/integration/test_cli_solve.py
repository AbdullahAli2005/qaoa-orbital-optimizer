import json
from pathlib import Path

import pytest

import cli
from core.problems import save_instance, synthetic_problem


@pytest.fixture
def instance(tmp_path: Path) -> Path:
    return save_instance(
        synthetic_problem("vertex_cover", "erdos_renyi", 12, seed=3, p=0.3), tmp_path
    )


def run(capsys: pytest.CaptureFixture[str], *args: str) -> tuple[int, str, str]:
    code = cli.main(list(args))
    out, err = capsys.readouterr()
    return code, out, err


def test_solvers_listing(capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(capsys, "solvers")
    assert code == 0 and "cpsat" in out and "gurobi" in out and "unavailable" in out
    code, out, _ = run(capsys, "solvers", "--json")
    data = json.loads(out)
    assert {s["name"] for s in data} >= {"brute_force", "cpsat", "pulp_cbc", "greedy"}
    assert all("config_schema" in s for s in data)


def test_single_solver_with_settings(instance: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys,
        "solve",
        str(instance),
        "--solver",
        "simulated_annealing",
        "--set",
        "num_reads=5",
        "num_sweeps=20",
        "--seed",
        "3",
        "--json",
    )
    data = json.loads(out)
    assert code == 0 and data["config"]["num_reads"] == 5 and data["seed"] == 3
    assert data["feasible"]


def test_compare_writes_json(
    instance: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out_file = tmp_path / "cmp.json"
    code, out, _ = run(
        capsys,
        "solve",
        str(instance),
        "--compare",
        "--out",
        str(out_file),
        "--solvers",
        "brute_force",
        "cpsat",
        "pulp_cbc",
        "gurobi",
        "greedy",
        "simulated_annealing",
    )
    data = json.loads(out_file.read_text())
    assert code == 0 and "wrote" in out
    names = {r["solver"] for r in data["results"]}
    assert {"brute_force", "cpsat", "pulp_cbc", "greedy", "simulated_annealing"} <= names
    assert "gurobi" not in names  # disabled by default
    exact = [r for r in data["results"] if r["proven_optimal"]]
    assert {r["objective"] for r in exact} == {data["optimum"]}
    assert all(r["approximation_ratio"] <= 1 + 1e-9 for r in data["results"])


def test_compare_table(instance: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code, out, _ = run(
        capsys, "solve", str(instance), "--compare", "--solvers", "brute_force", "greedy"
    )
    assert code == 0 and "optimum:" in out and "ratio 1.0000" in out and "greedy" in out


def test_errors(instance: Path, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit, match="--solver NAME"):
        run(capsys, "solve", str(instance))
    with pytest.raises(SystemExit, match="key=value"):
        run(capsys, "solve", str(instance), "--solver", "greedy", "--set", "oops")
    with pytest.raises(SystemExit, match="no instance"):
        run(capsys, "solve", "inst_missing", "--solver", "greedy")
    code, _, err = run(
        capsys, "solve", str(instance), "--solver", "brute_force", "--set", "max_qubits=4"
    )
    assert code == 1 and "at most 4" in err
