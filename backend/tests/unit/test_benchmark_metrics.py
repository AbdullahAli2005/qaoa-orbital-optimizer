from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from core.benchmark.aggregate import cluster_bootstrap_ci, records_frame, summarize
from core.benchmark.metrics import run_metrics
from core.benchmark.optima import OptimumRegistry, compute_optimum
from core.benchmark.storage import BenchmarkStore, RunRecord
from core.problems import synthetic_problem
from core.problems.penalty import with_penalty
from core.solvers import get_solver

PROBLEM = synthetic_problem("vertex_cover", "erdos_renyi", 8, seed=3, p=0.4)


@pytest.fixture(scope="module")
def optimum():  # type: ignore[no-untyped-def]
    return compute_optimum(PROBLEM)


def test_optimum_entry(optimum) -> None:  # type: ignore[no-untyped-def]
    truth = get_solver("brute_force").solve(PROBLEM)
    assert optimum.objective == truth.objective and optimum.proven_optimal
    assert optimum.cross_checked and optimum.cross_check_agrees
    assert sorted(optimum.optimal_bitstrings) == sorted(truth.extras["optimal_bitstrings"])
    assert optimum.ground_energy == pytest.approx(truth.qubo_energy)
    assert optimum.ground_energy < optimum.mean_energy < optimum.max_energy
    assert optimum.penalty_valid is True


def test_penalty_below_bound_is_flagged() -> None:
    bad = with_penalty(PROBLEM, 0.2 * PROBLEM.penalty_lower_bound())
    entry = compute_optimum(bad)
    assert entry.penalty_valid is False  # QUBO ground state is infeasible
    assert entry.objective == compute_optimum(PROBLEM).objective  # constrained optimum unchanged


def test_registry_persists_and_skips_recompute(tmp_path: Path) -> None:
    reg = OptimumRegistry(tmp_path / "optima.json")
    first = reg.ensure(PROBLEM)
    again = OptimumRegistry(tmp_path / "optima.json")
    assert PROBLEM.id in again and again.get(PROBLEM.id).objective == first.objective
    assert again.ensure(PROBLEM).computed_at == first.computed_at  # cached, not recomputed


def test_metrics_per_solver_family(optimum) -> None:  # type: ignore[no-untyped-def]
    exact = run_metrics(get_solver("cpsat").solve(PROBLEM), PROBLEM, optimum)
    assert exact["approx_ratio"] == 1.0 and exact["is_optimal"] == 1.0
    assert exact["success_probability"] == 1.0 and exact["feasibility_rate"] == 1.0
    assert exact["energy_gap"] == pytest.approx(0.0)

    sa = get_solver("simulated_annealing", {"num_reads": 50, "num_sweeps": 200}).solve(
        PROBLEM, seed=1
    )
    m = run_metrics(sa, PROBLEM, optimum)
    assert 0 < m["success_probability"] <= m["feasibility_rate"] <= 1

    qaoa = get_solver(
        "qaoa",
        {
            "p": 2,
            "maxiter": 40,
            "track_bitstrings": optimum.optimal_bitstrings,
            "compute_metrics": True,
        },
    ).solve(PROBLEM, seed=1)
    q = run_metrics(qaoa, PROBLEM, optimum)
    assert q["success_probability"] == pytest.approx(qaoa.extras["tracked_probability"])
    assert q["success_probability"] == pytest.approx(qaoa.extras["success_probability"])
    assert 0 < q["energy_gap"] < 1  # better than random, worse than perfect
    assert q["two_qubit_gates"] == qaoa.extras["circuit"]["logical"]["two_qubit_gates"]
    assert q["n_evals"] == qaoa.extras["n_evals"]


def test_cluster_bootstrap() -> None:
    values = pd.Series([1.0, 1.1, 0.9, 5.0, 5.2, 4.8])
    clusters = pd.Series(["a", "a", "a", "b", "b", "b"])
    lo, hi = cluster_bootstrap_ci(values, clusters, n_boot=2000, seed=1)
    assert lo <= values.mean() <= hi
    assert lo >= 0.9 and hi <= 5.2  # bounded by the cluster means
    assert cluster_bootstrap_ci(values, clusters, seed=1) == cluster_bootstrap_ci(
        values, clusters, seed=1
    )
    single = cluster_bootstrap_ci(pd.Series([2.0, 4.0]), pd.Series(["x", "x"]))
    assert single == (3.0, 3.0)
    assert np.isnan(cluster_bootstrap_ci(pd.Series([np.nan]), pd.Series(["x"]))[0])


def _record(i: int, label: str, status: str, ratio: float | None) -> RunRecord:
    now = datetime.now(UTC)
    return RunRecord(
        run_id=f"r{i}",
        instance_id=f"inst{i % 3}",
        solver="qaoa",
        solver_label=label,
        seed=i,
        params={"p": 2, "noise": {"p2": 0.01}},
        status=status,  # type: ignore[arg-type]
        instance={"source": "synthetic:x", "n_qubits": 8},
        started_at=now,
        finished_at=now,
        elapsed_s=0.1,
        metrics={"approx_ratio": ratio} if ratio is not None else {},
    )


def test_records_frame_and_summary() -> None:
    records = [_record(i, "a", "ok", 0.9 + 0.01 * i) for i in range(6)]
    records += [_record(9, "a", "timeout", None), _record(10, "b", "ok", 1.0)]
    df = records_frame(records)
    assert {"p", "noise", "n_qubits", "approx_ratio", "status"} <= set(df.columns)
    assert df["noise"].iloc[0] == "p2=0.01"  # dict-valued grid params become strings
    summary = summarize(df, ["solver_label"], ["approx_ratio"], n_boot=500)
    a = summary[summary["solver_label"] == "a"].iloc[0]
    assert (a["n_runs"], a["n_ok"], a["n_failed"], a["n_instances"]) == (7, 6, 1, 3)
    assert a["approx_ratio_mean"] == pytest.approx(np.mean([0.9 + 0.01 * i for i in range(6)]))
    assert a["approx_ratio_ci_low"] <= a["approx_ratio_mean"] <= a["approx_ratio_ci_high"]
    assert summarize(pd.DataFrame(), ["x"]).empty


def test_storage_tolerates_torn_lines_and_keeps_latest(tmp_path: Path) -> None:
    store = BenchmarkStore(tmp_path)
    store.append(_record(1, "a", "timeout", None))
    store.append(_record(1, "a", "ok", 0.95))  # retry supersedes
    with store.runs_path.open("a", encoding="utf-8") as fh:
        fh.write('{"run_id": "torn", "instan')  # crash mid-write
    records = store.records()
    assert len(records) == 1 and records[0].status == "ok"
    assert store.completed(include_failed=False) == {"r1"}
