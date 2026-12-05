"""Phase 9: instance library, profiles, suite planning/running, findings (X-01..X-09)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from app.config import REPO_ROOT
from core.benchmark import findings as fnd
from core.benchmark import suite as suite_mod
from core.benchmark.config import ExperimentConfig, load_config
from core.benchmark.instances import build_instances
from core.benchmark.library import LibraryConfig, build_library, graph_stats, load_index, select
from core.benchmark.profiles import apply_profile, profile_text
from tests.fixtures import SNAPSHOTS_DIR

SYNTH = {
    "kind": "synthetic",
    "problem": "vertex_cover",
    "family": "erdos_renyi",
    "params": {"p": 0.5},
}


@pytest.fixture(scope="module")
def library(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("lib") / "v-test"
    config = LibraryConfig(
        name="v-test",
        per_group=3,
        instances=[
            {**SYNTH, "sizes": [5, 6], "seeds": [0, 1, 2, 3]},  # 4 per size, capped to 3
            {**SYNTH, "family": "regular", "params": {"d": 3}, "sizes": [6], "seeds": [0, 1]},
        ],
    )
    manifest = build_library(config, out, base_dir=REPO_ROOT, default_snapshots=SNAPSHOTS_DIR)
    assert manifest["n_instances"] == 3 + 3 + 2
    assert manifest["groups_short_of_target"] == {"synthetic:regular/vertex_cover/n6": 2}
    return out


def test_library_files_and_index(library: Path) -> None:
    rows = load_index(library)
    assert len(rows) == 8
    assert all((library / "instances" / f"{r['instance_id']}.json").is_file() for r in rows)
    assert {"density", "clustering", "degree_cv", "weight_cv", "source", "n_qubits"} <= set(rows[0])
    manifest = json.loads((library / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["config_hash"] and manifest["library_versions"]


def test_library_selection_is_deterministic(library: Path) -> None:
    rows = load_index(library)
    picked = select(rows, sources=["synthetic:erdos_renyi"], sizes=[6], max_per_group=2)
    assert [r["n_qubits"] for r in picked] == [6, 6]
    assert picked == select(rows, sources=["synthetic:erdos_renyi"], sizes=[6], max_per_group=2)
    assert select(rows, problems=["max_independent_set"]) == []


def test_library_spec_in_experiment(library: Path) -> None:
    config = ExperimentConfig.model_validate(
        {
            "name": "lib-test",
            "instances": [
                {
                    "kind": "library",
                    "path": str(library),
                    "sources": ["synthetic:erdos_renyi"],
                    "sizes": [5],
                    "max_per_group": 2,
                    "penalty_multipliers": [2.0, 4.0],
                }
            ],
            "solvers": [{"name": "greedy"}],
        }
    )
    instances, warnings = build_instances(
        config, base_dir=REPO_ROOT, default_snapshots=SNAPSHOTS_DIR
    )
    assert not warnings
    assert len(instances) == 4  # 2 instances x 2 penalty multipliers
    assert {round(i.describe()["penalty_multiplier"], 3) for i in instances} == {2.0, 4.0}
    assert all(i.source == "synthetic:erdos_renyi" for i in instances)


def test_max_instances_per_group_caps_build() -> None:
    config = ExperimentConfig.model_validate(
        {
            "name": "cap-test",
            "instances": [{**SYNTH, "sizes": [5, 6], "seeds": [0, 1, 2, 3]}],
            "solvers": [{"name": "greedy"}],
            "options": {"max_instances_per_group": 2},
        }
    )
    instances, _ = build_instances(config, base_dir=REPO_ROOT, default_snapshots=SNAPSHOTS_DIR)
    assert sorted(i.problem.n_qubits for i in instances) == [5, 5, 6, 6]


def test_graph_stats() -> None:
    from core.problems.synthetic import synthetic_problem

    stats = graph_stats(synthetic_problem("vertex_cover", "regular", 8, seed=0, d=3))
    assert stats["mean_degree"] == 3 and stats["degree_cv"] == 0
    assert 0 <= stats["clustering"] <= 1


# --------------------------------------------------------------------------- profiles


def test_quick_profile_shrinks_but_keeps_design() -> None:
    config, text = load_config(REPO_ROOT / "configs/experiments/p1_scaling.yaml")
    quick = apply_profile(config, "quick")
    assert quick.name == "p1_scaling-quick"
    assert quick.config_hash() != config.config_hash()
    assert quick.seeds == [0, 1, 2]
    lib = quick.instances[0]
    assert lib.kind == "library" and max(lib.sizes) <= 14 and lib.max_per_group == 8
    qaoa = next(s for s in quick.solvers if s.name == "qaoa")
    assert qaoa.config["maxiter"] == 200 and qaoa.config["p"] == 3
    assert quick.options.max_instances_per_group == 8
    assert apply_profile(config, "full") is config
    assert profile_text(config, text, "full") == text
    assert "quick" in profile_text(quick, text, "quick")


def test_all_suite_configs_load_under_both_profiles() -> None:
    for entry in suite_mod.SUITE:
        if entry.config is None:
            continue
        for profile in ("quick", "full"):
            config, _ = suite_mod.load_entry(entry, profile, REPO_ROOT)
            assert config.instances and config.variants()


def test_cost_model_grows_with_size_and_depth() -> None:
    est = suite_mod.estimate_seconds
    assert est("qaoa", {"p": 3, "maxiter": 300}, 20) > 10 * est(
        "qaoa", {"p": 3, "maxiter": 300}, 14
    )
    assert est("qaoa", {"p": 5, "maxiter": 300}, 16) > est("qaoa", {"p": 1, "maxiter": 300}, 16)
    assert est("cpsat", {}, 24) < 5


def test_unknown_experiment_id() -> None:
    with pytest.raises(ValueError, match="unknown experiment"):
        suite_mod.entries(["E99"])
    assert [e.id for e in suite_mod.entries(["e1", "E7"])] == ["E1", "E7"]


# --------------------------------------------------------------------------- statistics


def _frame() -> pd.DataFrame:
    rows = []
    for inst in range(10):
        for seed in range(3):
            rows.append(
                {
                    "instance_id": f"i{inst}",
                    "seed": seed,
                    "status": "ok",
                    "label": "a",
                    "x": 0.8 + 0.01 * inst,
                }
            )
            rows.append(
                {
                    "instance_id": f"i{inst}",
                    "seed": seed,
                    "status": "ok",
                    "label": "b",
                    "x": 0.7 + 0.01 * inst,
                }
            )
    return pd.DataFrame(rows)


def test_group_stats_and_paired_difference() -> None:
    df = _frame()
    st = fnd.group_stats(df, "x", ["label"])
    a = st[st["label"] == "a"].iloc[0]
    assert a["mean"] == pytest.approx(0.845) and a["n_instances"] == 10 and a["n_runs"] == 30
    assert a["ci_low"] < a["mean"] < a["ci_high"]
    d = fnd.paired_diff(df, "x", "label", "a", "b")
    assert d is not None and d.mean == pytest.approx(0.1) and d.significant
    assert d.frac_positive == 1.0
    same = fnd.paired_diff(df, "x", "label", "a", "a")
    assert same is not None and not same.significant


def test_unpaired_difference_and_formatting() -> None:
    df = _frame()
    d = fnd.unpaired_diff(df[df["label"] == "a"], df[df["label"] == "b"], "x")
    assert d is not None and d.mean == pytest.approx(0.1) and d.significant
    assert fnd.fmt(0.1234, "success_probability") == "12.3%"
    assert fnd.fmt_diff(d, "approx_ratio").startswith("+0.1")
    assert fnd.compare_word(d) == "higher"
    assert fnd.compare_word(None) == "not comparable"
    table = fnd.md_table(
        pd.DataFrame([{"a": 1, "b": np.nan}]), [("a", "A", "raw"), ("b", "B", "raw")]
    )
    assert table.splitlines()[0] == "| A | B |"


# --------------------------------------------------------------------------- end to end


def test_tiny_suite_run_and_findings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A one-experiment suite (E1 analyzer) through run_suite → findings.md/json → notebook."""
    exp = tmp_path / "configs" / "tiny_depth.yaml"
    exp.parent.mkdir(parents=True)
    exp.write_text(
        "name: tiny_depth\nseeds: [0, 1]\ninstances:\n"
        "  - {kind: synthetic, problem: vertex_cover, family: erdos_renyi, sizes: [5, 6], seeds: [0, 1, 2], params: {p: 0.5}}\n"
        "solvers:\n  - {name: cpsat, seeds: [0]}\n"
        "  - {name: qaoa, label: 'qaoa-p{p}', config: {maxiter: 15, compute_metrics: true}, grid: {p: [1, 2]}}\n"
        "options: {workers: 0}\n",
        encoding="utf-8",
    )
    tiny = [
        suite_mod.SuiteEntry("E1", "Depth sweep", "configs/tiny_depth.yaml", "Does depth help?")
    ]
    monkeypatch.setattr(suite_mod, "SUITE", tiny)
    results = tmp_path / "results"
    out = suite_mod.run_suite(
        "full",
        repo=tmp_path,
        results_root=results,
        default_snapshots=SNAPSHOTS_DIR,
        library_dir=tmp_path / "nolib",
        report=True,
    )
    rec = out.experiments["E1"]
    assert rec["status"] == "complete" and rec["n_tasks"] == 6 * (1 + 2 * 2)
    assert Path(rec["report"]).is_file()
    index = json.loads(out.index_path.read_text(encoding="utf-8"))
    assert index["experiments"]["E1"]["config_hash"] == rec["config_hash"]

    # Re-running resumes: nothing new is executed.
    again = suite_mod.run_suite(
        "full",
        repo=tmp_path,
        results_root=results,
        default_snapshots=SNAPSHOTS_DIR,
        library_dir=tmp_path / "nolib",
        report=False,
    )
    assert again.experiments["E1"]["n_tasks"] == rec["n_tasks"]

    path = fnd.generate_findings(results, "full", tmp_path / "findings")
    text = path.read_text(encoding="utf-8")
    assert "## E1 — Depth sweep" in text and "## Summary" in text
    assert "Mean expected approximation ratio goes from" in text
    assert "best-of-shots approximation ratio" in text
    data = json.loads((tmp_path / "findings" / "findings.json").read_text(encoding="utf-8"))
    e1 = data["experiments"]["E1"]
    assert e1["status"] == "ok" and e1["figures"]
    assert all((tmp_path / "findings" / "figures" / name).is_file() for name in e1["figures"])
    assert "p2_minus_p1" in e1["numbers"]["expected_ratio"]

    from core.benchmark.notebook import build_notebook

    nb = build_notebook("full")
    assert len(nb.cells) == 2 + 2 * len(tiny)


def test_hardware_findings_from_reports(tmp_path: Path) -> None:
    run = {
        "success_probability": 0.4,
        "approximation_ratio": 0.9,
        "circuit": {"transpiled": {"two_qubit_gates": 30}},
    }
    report = {
        "instance": {"id": "inst_x", "n_qubits": 6},
        "device": "fake_brisbane",
        "mode": "dry run (local fake device)",
        "source": "p1",
        "runs": {"ideal": {**run, "success_probability": 0.5}, "noisy_sim": run, "device": run},
        "tv_distance_noisy_sim_vs_device": 0.05,
        "tv_distance_ideal_vs_device": 0.2,
    }
    (tmp_path / "inst_x__fake_brisbane.json").write_text(json.dumps(report), encoding="utf-8")
    f = fnd.ExperimentFindings("E7", "Hardware", "?")
    fnd.analyze_hardware(f, {"dir": str(tmp_path)}, tmp_path / "fig")
    assert f.status == "ok"
    assert f.numbers["success_retention"] == pytest.approx(0.8)
    assert "Dry run" in f.summary and f.caveats and f.figures[0].is_file()


# --------------------------------------------------------------------------- metrics


def test_expected_ratio_matches_full_distribution() -> None:
    """At n=5 the stored top-64 distribution is the whole state: recompute E[r] by hand."""
    from core.benchmark.metrics import run_metrics
    from core.benchmark.optima import compute_optimum
    from core.problems.synthetic import synthetic_problem
    from core.solvers import get_solver
    from core.solvers.base import approximation_ratio

    problem = synthetic_problem("vertex_cover", "erdos_renyi", 5, seed=3, p=0.5)
    optimum = compute_optimum(problem)
    result = get_solver(
        "qaoa", {"p": 2, "maxiter": 40, "top_k": 64, "track_bitstrings": optimum.optimal_bitstrings}
    ).solve(problem, seed=0)
    dist = result.distribution or {}
    assert abs(sum(dist.values()) - 1) < 1e-6
    manual = sum(
        p
        * approximation_ratio(
            problem.evaluate(b).objective,
            optimum.objective,
            problem.sense,
            feasible=problem.evaluate(b).feasible,
        )
        for b, p in dist.items()
    )
    metrics = run_metrics(result, problem, optimum)
    assert metrics["expected_ratio"] == pytest.approx(manual, abs=1e-6)
    assert 0 < metrics["expected_ratio"] < metrics["approx_ratio"] == 1.0
    assert 0 <= metrics["most_probable_ratio"] <= 1

    cpsat = get_solver("cpsat").solve(problem, seed=0)
    m2 = run_metrics(cpsat, problem, optimum)
    assert m2["expected_ratio"] == m2["most_probable_ratio"] == m2["approx_ratio"] == 1.0


def test_recorded_result_dirs_survive_moving_results(tmp_path: Path) -> None:
    moved = tmp_path / "p1_depth_sweep-quick-25d31a11"
    moved.mkdir()
    resolve = suite_mod.resolve_result_dir
    assert resolve(tmp_path, str(moved)) == moved  # still valid
    windows = "D:\\old\\machine\results\\p1_depth_sweep-quick-25d31a11"
    assert resolve(tmp_path, windows) == moved
    assert resolve(tmp_path, "/home/u/results/p1_depth_sweep-quick-25d31a11/") == moved
