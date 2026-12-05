"""End-to-end benchmark runs: in-process and process pool, resume, retries, reports, CLI."""

import json
from pathlib import Path

import pytest
import yaml

import cli
from app.config import REPO_ROOT
from core.benchmark import BenchmarkStore, ExperimentConfig, run_benchmark
from core.benchmark.storage import ConfigMismatchError

TINY = {
    "name": "tiny",
    "seeds": [0, 1],
    "instances": [
        {
            "kind": "synthetic",
            "problem": "vertex_cover",
            "family": "erdos_renyi",
            "sizes": [6, 8],
            "seeds": [0],
            "params": {"p": 0.4},
        },
        {
            "kind": "synthetic",
            "problem": "max_independent_set",
            "family": "regular",
            "sizes": [8],
            "seeds": [1],
            "params": {"d": 3},
        },
    ],
    "solvers": [
        {"name": "cpsat", "seeds": [0]},
        {"name": "brute_force", "config": {"max_qubits": 6}, "seeds": [0]},
        {"name": "greedy", "seeds": [0]},
        {
            "name": "qaoa",
            "label": "q{p}",
            "config": {"maxiter": 15, "compute_metrics": False},
            "grid": {"p": [1, 2]},
        },
    ],
    "options": {"workers": 0, "timeout_s": 120},
}


def write(tmp_path: Path, data: dict) -> tuple[ExperimentConfig, str, Path]:  # type: ignore[type-arg]
    path = tmp_path / f"{data['name']}.yaml"
    text = yaml.safe_dump(data)
    path.write_text(text)
    return ExperimentConfig.model_validate(data), text, path


def run(config: ExperimentConfig, text: str, root: Path, **kw: object):  # type: ignore[no-untyped-def]
    return run_benchmark(
        config,
        text,
        results_root=root,
        base_dir=REPO_ROOT,
        default_snapshots=REPO_ROOT / "data" / "snapshots",
        **kw,
    )  # type: ignore[arg-type]


def test_inline_run_resume_and_skips(tmp_path: Path) -> None:
    config, text, _ = write(tmp_path, TINY)
    root = tmp_path / "results"
    first = run(config, text, root)
    # 3 instances x (cpsat 1 + greedy 1 + q1 2 + q2 2) + brute force only on the n=6 instance
    assert first.n_tasks == 3 * 6 + 1 and first.n_ok == first.n_tasks and first.n_failed == 0
    assert len(first.skipped) == 2 and all("brute_force" in s for s in first.skipped)

    store = first.store
    manifest = store.manifest()
    assert manifest["status"] == "complete" and manifest["config_hash"] == config.config_hash()
    assert manifest["library_versions"]["qiskit"] and manifest["platform"]["python"]
    assert len(list(store.instances_dir.glob("inst_*.json"))) == 3
    assert len(json.loads(store.optima_path.read_text())) == 3

    records = store.records()
    assert len(records) == first.n_tasks
    q = [r for r in records if r.solver == "qaoa"]
    assert all(0 < r.metrics["success_probability"] <= 1 for r in q)
    assert all("track_bitstrings" not in (r.result or {}).get("config", {}) for r in q)
    assert {r.params.get("p") for r in q} == {1, 2}

    again = run(config, text, root)
    assert again.n_executed == 0 and again.n_skipped_existing == first.n_tasks


def test_pool_run_with_timeouts_and_retry(tmp_path: Path) -> None:
    data = {
        **TINY,
        "name": "pool",
        "solvers": [
            {"name": "greedy", "seeds": [0]},
            {
                "name": "qaoa",
                "label": "slow",
                "config": {"p": 5, "maxiter": 100000, "tol": 1e-12, "compute_metrics": False},
            },
        ],
        "options": {"workers": 2, "timeout_s": 2},
    }
    config, text, _ = write(tmp_path, data)
    root = tmp_path / "results"
    out = run(config, text, root)
    records = out.store.records()
    by_status = {s: sum(r.status == s for r in records) for s in ("ok", "timeout")}
    assert by_status["ok"] == 3 and by_status["timeout"] == 6  # greedy fine, slow QAOA killed
    assert all("exceeded 2 s" in (r.error or "") for r in records if r.status == "timeout")

    resumed = run(config, text, root)
    assert resumed.n_executed == 0  # failures count as done unless retried
    retried = run(config, text, root, retry_failed=True, limit=2)
    assert retried.n_executed == 2


def test_config_mismatch_is_refused(tmp_path: Path) -> None:
    config, text, _ = write(tmp_path, TINY)
    store = BenchmarkStore(tmp_path / "shared")
    store.initialize(config, text, REPO_ROOT)
    other = ExperimentConfig.model_validate({**TINY, "seeds": [7]})
    with pytest.raises(ConfigMismatchError):
        store.initialize(other, text, REPO_ROOT)


def test_cli_run_report_export_status_list(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, path = write(tmp_path, TINY)
    root = tmp_path / "results"
    assert (
        cli.main(["bench", "run", "--config", str(path), "--results-dir", str(root), "--dry-run"])
        == 0
    )
    assert "19 runs" in capsys.readouterr().out
    assert (
        cli.main(
            [
                "bench",
                "run",
                "--config",
                str(path),
                "--results-dir",
                str(root),
                "--quiet",
                "--report",
            ]
        )
        == 0
    )
    out = capsys.readouterr().out
    assert "19 executed (19 ok" in out and "report:" in out

    (run_dir,) = [p for p in root.iterdir() if p.is_dir()]
    for name in ("summary.csv", "summary.json", "report.md", "runs.jsonl", "manifest.json"):
        assert (run_dir / name).is_file()
    figures = list((run_dir / "figures").glob("*.png"))
    assert figures and len(list((run_dir / "figures").glob("*.svg"))) == len(figures)
    report = (run_dir / "report.md").read_text()
    assert "# Benchmark report: tiny" in report and "cluster bootstrap" in report

    assert (
        cli.main(["bench", "export", run_dir.name, "--results-dir", str(root), "--format", "json"])
        == 0
    )
    rows = json.loads((run_dir / "runs.json").read_text())
    assert len(rows) == 19 and {"approx_ratio", "solver_label", "n_qubits"} <= set(rows[0])
    assert (
        cli.main(
            [
                "bench",
                "export",
                str(path),
                "--results-dir",
                str(root),
                "--raw",
                "--out",
                str(tmp_path / "raw.json"),
            ]
        )
        == 0
    )
    assert len(json.loads((tmp_path / "raw.json").read_text())) == 19
    capsys.readouterr()
    assert cli.main(["bench", "status", run_dir.name, "--results-dir", str(root)]) == 0
    assert "ok=19" in capsys.readouterr().out
    assert cli.main(["bench", "list", "--results-dir", str(root)]) == 0
    assert run_dir.name in capsys.readouterr().out
    assert (
        cli.main(
            [
                "bench",
                "run",
                "--config",
                str(path),
                "--results-dir",
                str(root),
                "--only",
                "q1",
                "--quiet",
            ]
        )
        == 0
    )  # all done already → 0 executed
    assert "0 executed" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["bench", "report", "missing-dir", "--results-dir", str(root)])


def test_real_p1_instances_build(tmp_path: Path) -> None:
    from core.benchmark.instances import build_instances

    # The shipped experiments read the instance library; build the same P1 slice inline.
    config = ExperimentConfig.model_validate(
        {
            **TINY,
            "name": "p1-inline",
            "instances": [
                {
                    "kind": "p1",
                    "snapshot": "snap_2026-10-18_celestrak_starlink-shell-sample",
                    "snapshots_dir": "backend/tests/fixtures/snapshots",
                    "screening": {"hours": 72, "threshold_km": 10, "step_s": 30},
                    "sizes": [8, 10, 12],
                    "extraction_seeds": [0, 1, 2, 3, 4, 5, 6],
                }
            ],
        }
    )
    instances, warnings = build_instances(
        config, base_dir=REPO_ROOT, default_snapshots=REPO_ROOT / "data" / "snapshots"
    )
    assert not warnings and len(instances) == 21
    assert {i.problem.n_qubits for i in instances} == {8, 10, 12}
    assert all(i.source == "p1" and i.problem.metadata["source"] == "real" for i in instances)
    assert len({i.id for i in instances}) == 21


def test_p2_file_and_penalty_instances(tmp_path: Path) -> None:
    from core.benchmark.instances import build_instances
    from core.problems import save_instance, synthetic_problem

    snapshots = REPO_ROOT / "data" / "snapshots"
    fixtures = "backend/tests/fixtures/snapshots"
    variant = ExperimentConfig.model_validate(
        {
            **TINY,
            "name": "p2-inline",
            "instances": [
                {
                    "kind": "p2",
                    "vehicles": [3],
                    "scenario_seeds": [0, 1, 2],
                    "snapshot": "snap_2026-10-18_celestrak_stations",
                    "snapshots_dir": fixtures,
                    "target_qubits": [12],
                }
            ],
        }
    )
    instances, _ = build_instances(variant, base_dir=REPO_ROOT, default_snapshots=snapshots)
    p2 = [i for i in instances if i.source == "p2"]
    assert p2 and all(i.problem.kind == "max_independent_set" for i in p2)
    assert all(i.params["lighting"] == "orbit" and i.problem.n_qubits <= 12 for i in p2)

    sweep = ExperimentConfig.model_validate(
        {
            **TINY,
            "name": "penalty-inline",
            "instances": [
                {
                    "kind": "p1",
                    "snapshot": "snap_2026-10-18_celestrak_starlink-shell-sample",
                    "snapshots_dir": fixtures,
                    "sizes": [8],
                    "extraction_seeds": [0, 1],
                    "penalty_multipliers": [0.5, 0.9, 1.1, 1.5, 2.0, 4.0, 8.0],
                }
            ],
        }
    )
    instances, _ = build_instances(sweep, base_dir=REPO_ROOT, default_snapshots=snapshots)
    multipliers = {i.describe()["penalty_multiplier"] for i in instances}
    assert multipliers == {0.5, 0.9, 1.1, 1.5, 2.0, 4.0, 8.0}
    below = next(i for i in instances if i.describe()["penalty_multiplier"] == 0.5)
    assert below.problem.penalty < below.problem.penalty_lower_bound()

    path = save_instance(synthetic_problem("vertex_cover", "regular", 8, seed=1), tmp_path)
    cfg = ExperimentConfig.model_validate(
        {**TINY, "name": "files", "instances": [{"kind": "file", "paths": [str(path)]}]}
    )
    (only,), _ = build_instances(cfg, base_dir=REPO_ROOT, default_snapshots=snapshots)
    assert only.source == "file" and only.id == path.stem
