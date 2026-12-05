"""The Phase 9 experiment suite (E1-E8): plan, run, report (X-02..X-09).

``run_suite`` runs every experiment of the suite under a profile (``quick`` or ``full``),
resuming whatever already finished, writes each experiment's report, runs the E7 hardware
check, and records an index at ``<results>/suite-<profile>/suite.json`` that the findings
generator reads. ``plan_suite`` counts runs and estimates CPU time without running anything.
"""

from __future__ import annotations

import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.benchmark.config import ExperimentConfig, load_config
from core.benchmark.profiles import apply_profile, profile_text


@dataclass(frozen=True)
class SuiteEntry:
    id: str
    title: str
    config: str | None  # experiment YAML (relative to the repo root); None for E7
    question: str


SUITE: list[SuiteEntry] = [
    SuiteEntry(
        "E1",
        "Depth sweep",
        "configs/experiments/p1_depth_sweep.yaml",
        "How do approximation ratio and success probability change with QAOA depth p = 1..5?",
    ),
    SuiteEntry(
        "E2",
        "Variant comparison",
        "configs/experiments/variant_comparison.yaml",
        "Do CVaR-QAOA or warm-start QAOA beat vanilla QAOA at equal depth?",
    ),
    SuiteEntry(
        "E3",
        "Scaling (P1)",
        "configs/experiments/p1_scaling.yaml",
        "How do quality and cost scale with problem size, quantum vs classical?",
    ),
    SuiteEntry(
        "E3b",
        "Scaling (P2)",
        "configs/experiments/p2_scaling.yaml",
        "Does the docking problem scale like the collision-avoidance problem?",
    ),
    SuiteEntry(
        "E4",
        "Optimizer and initialization",
        "configs/experiments/optimizer_study.yaml",
        "Which classical optimizer and parameter initialization work best for QAOA?",
    ),
    SuiteEntry(
        "E5",
        "Real vs random structure",
        "configs/experiments/real_vs_random.yaml",
        "Are real conjunction graphs easier or harder for QAOA than random graphs?",
    ),
    SuiteEntry(
        "E6",
        "Noise",
        "configs/experiments/noise_study.yaml",
        "How fast does QAOA degrade with two-qubit error rate and on a device model?",
    ),
    SuiteEntry(
        "E7",
        "Hardware sanity check",
        None,
        "Does a device (or its calibrated twin) reproduce the noisy simulation?",
    ),
    SuiteEntry(
        "E8",
        "Penalty sensitivity",
        "configs/experiments/penalty_sweep.yaml",
        "How does the QUBO penalty multiplier affect feasibility and quality?",
    ),
]

# E7: instances from the library and devices per profile (fake twins work offline).
E7_SETTINGS: dict[str, dict[str, Any]] = {
    "quick": {"p1_n6": 2, "p2_n8": 1, "devices": ["fake_brisbane", "fake_torino"], "shots": 4000},
    "full": {"p1_n6": 4, "p2_n8": 2, "devices": ["fake_brisbane", "fake_torino"], "shots": 8000},
}

QUANTUM = {"qaoa", "cvar_qaoa", "warm_start_qaoa"}
ProgressFn = Callable[[str], None]


def entries(only: list[str] | None = None) -> list[SuiteEntry]:
    if not only:
        return SUITE
    wanted = {o.upper() for o in only}
    unknown = wanted - {e.id.upper() for e in SUITE}
    if unknown:
        raise ValueError(
            f"unknown experiment ids {sorted(unknown)}; known: {[e.id for e in SUITE]}"
        )
    return [e for e in SUITE if e.id.upper() in wanted]


def load_entry(entry: SuiteEntry, profile: str, repo: Path) -> tuple[ExperimentConfig, str]:
    assert entry.config is not None
    config, text = load_config(repo / entry.config)
    derived = apply_profile(config, profile)
    return derived, profile_text(derived, text, profile)


# --------------------------------------------------------------------------- cost model


def estimate_seconds(solver: str, config: dict[str, Any], n: int) -> float:
    """Rough single-core wall time of one run (calibrated on the NumPy statevector engine).

    Statevector cost per objective evaluation ~ 3.3e-8 s x 2^n x n x p (memory-bound) plus a
    small constant; noisy Aer runs add shot simulation. Classical solvers are cheap here.
    Treat the result as an order of magnitude.
    """
    if solver in QUANTUM:
        p = int(config.get("p", 1))
        maxiter = int(config.get("maxiter", 300))
        optimizer = str(config.get("optimizer", "COBYLA"))
        evals = {"SPSA": 2 * maxiter + 50, "L-BFGS-B": maxiter * (2 * p + 1)}.get(
            optimizer, maxiter
        )
        evals *= int(config.get("n_restarts", 1))
        backend = config.get("backend", "statevector")
        per_eval = 0.004 + 3.3e-8 * (2**n) * n * p
        if backend == "aer_noisy":
            shots = int(config.get("shots", 1024))
            per_eval = 0.05 + 2e-6 * shots * n * p + per_eval
        seconds = evals * per_eval + 0.5
        if backend in ("fake_backend", "aer_noisy"):
            seconds += 5 + 1e-4 * int(config.get("final_shots", 4096)) * n
        return float(seconds)
    if solver == "simulated_annealing":
        return (
            0.1 + 2e-8 * int(config.get("num_reads", 100)) * int(config.get("num_sweeps", 1000)) * n
        )
    if solver in ("cpsat", "pulp_cbc", "gurobi"):
        return 0.2 + 0.002 * n * n
    if solver == "brute_force":
        return float(1e-7 * 2**n * n)
    return 0.05


def plan_suite(
    profile: str,
    *,
    repo: Path,
    default_snapshots: Path,
    only: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Per experiment: instances, runs, runs by solver, estimated CPU hours."""
    from core.benchmark.instances import build_instances  # noqa: PLC0415
    from core.benchmark.runner import plan  # noqa: PLC0415

    out = []
    for entry in entries(only):
        if entry.config is None:
            s = E7_SETTINGS[profile]
            n_jobs = (s["p1_n6"] + s["p2_n8"]) * len(s["devices"])
            out.append(
                {
                    "id": entry.id,
                    "title": entry.title,
                    "instances": s["p1_n6"] + s["p2_n8"],
                    "runs": n_jobs * 3,
                    "by_solver": {"qaoa (3 backends)": n_jobs * 3},
                    "cpu_hours": n_jobs * 60 / 3600,
                    "skipped_solver_limits": 0,
                }
            )
            continue
        config, _ = load_entry(entry, profile, repo)
        instances, _w = build_instances(config, base_dir=repo, default_snapshots=default_snapshots)
        tasks, skipped = plan(config, instances)
        by_id = {i.id: i for i in instances}
        seconds = sum(
            estimate_seconds(
                t.variant.solver, t.variant.config, by_id[t.instance_id].problem.n_qubits
            )
            for t in tasks
        )
        out.append(
            {
                "id": entry.id,
                "title": entry.title,
                "name": config.name,
                "instances": len(instances),
                "runs": len(tasks),
                "by_solver": dict(Counter(t.variant.solver for t in tasks)),
                "cpu_hours": seconds / 3600,
                "skipped_solver_limits": len(skipped),
            }
        )
    return out


# --------------------------------------------------------------------------- running


@dataclass
class SuiteResult:
    profile: str
    index_path: Path
    experiments: dict[str, dict[str, Any]] = field(default_factory=dict)


def suite_dir(results_root: Path, profile: str) -> Path:
    return results_root / f"suite-{profile}"


def resolve_result_dir(results_root: Path, recorded: str) -> Path:
    """A results directory recorded in suite.json, also after moving results elsewhere.

    The index stores the absolute path of the machine that ran the suite; when that path does
    not exist here (another machine, a container mount), use ``<results_root>/<dir name>``.
    """
    path = Path(recorded)
    if path.is_dir():
        return path
    name = recorded.replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    return results_root / name


def _load_index(path: Path) -> dict[str, Any]:
    if path.is_file():
        data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        return data
    return {"experiments": {}}


def _save_index(path: Path, index: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(index, indent=2, default=str) + "\n", encoding="utf-8")


def run_hardware_check(
    profile: str,
    out_dir: Path,
    *,
    library_dir: Path,
    real_device: str | None = None,
    device_solver: Any = None,
    progress: ProgressFn | None = None,
) -> list[Path]:
    """E7 over a few small library instances on each configured (fake) device."""
    from core.benchmark.hardware import hardware_check  # noqa: PLC0415
    from core.benchmark.library import load_index, select  # noqa: PLC0415
    from core.problems.io import load_instance  # noqa: PLC0415

    s = E7_SETTINGS[profile]
    rows = load_index(library_dir)
    picked = select(rows, sources=["p1"], sizes=[6], max_per_group=s["p1_n6"])
    picked += select(rows, sources=["p2"], sizes=[8], max_per_group=s["p2_n8"])
    devices = [real_device] if real_device else s["devices"]
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for row in picked:
        problem = load_instance(library_dir / "instances" / f"{row['instance_id']}.json")
        for device in devices:
            path = out_dir / f"{row['instance_id']}__{device}.json"
            if path.is_file():  # resume
                paths.append(path)
                continue
            if progress:
                progress(f"E7 {row['source']} n={row['n_qubits']} {row['instance_id']} on {device}")
            report = hardware_check(
                problem,
                device=device,
                real=real_device is not None,
                shots=s["shots"],
                device_solver=device_solver,
            )
            report["source"] = row["source"]
            path.write_text(json.dumps(report, indent=2, default=str) + "\n", encoding="utf-8")
            paths.append(path)
    return paths


def run_suite(
    profile: str,
    *,
    repo: Path,
    results_root: Path,
    default_snapshots: Path,
    library_dir: Path,
    only: list[str] | None = None,
    workers: int | None = None,
    report: bool = True,
    progress: ProgressFn | None = None,
) -> SuiteResult:
    from core.benchmark.reporting import report_store  # noqa: PLC0415
    from core.benchmark.runner import run_benchmark  # noqa: PLC0415

    say = progress or (lambda _msg: None)
    index_path = suite_dir(results_root, profile) / "suite.json"
    index = _load_index(index_path)
    index.update({"profile": profile, "updated_at": datetime.now(UTC).isoformat()})
    result = SuiteResult(profile=profile, index_path=index_path)

    for entry in entries(only):
        t0 = time.monotonic()
        if entry.config is None:
            out_dir = suite_dir(results_root, profile) / "e7"
            paths = run_hardware_check(profile, out_dir, library_dir=library_dir, progress=say)
            record: dict[str, Any] = {
                "title": entry.title,
                "kind": "hardware",
                "dir": str(out_dir),
                "files": [p.name for p in paths],
                "status": "complete",
            }
        else:
            config, text = load_entry(entry, profile, repo)
            say(f"{entry.id} {entry.title}: {config.name}")

            def tick(done: int, total: int, rec: Any, _id: str = entry.id) -> None:
                if done == total or done % 25 == 0:
                    say(f"  {_id}: {done}/{total} ({rec.solver_label} {rec.status})")

            outcome = run_benchmark(
                config,
                text,
                results_root=results_root,
                base_dir=repo,
                default_snapshots=default_snapshots,
                workers=workers,
                progress=tick,
            )
            reported = report_store(outcome.store, config) if report else None
            record = {
                "title": entry.title,
                "kind": "benchmark",
                "name": config.name,
                "config_hash": config.config_hash(),
                "dir": str(outcome.store.dir),
                "n_instances": outcome.n_instances,
                "n_tasks": outcome.n_tasks,
                "skipped_solver_limits": len(outcome.skipped),
                "warnings": outcome.warnings[:20],
                "status": "interrupted" if outcome.interrupted else "complete",
                "report": str(reported["report"]) if reported else None,
            }
        record["elapsed_s"] = round(time.monotonic() - t0, 1)
        record["question"] = entry.question
        index["experiments"][entry.id] = record
        result.experiments[entry.id] = record
        _save_index(index_path, index)
        say(f"{entry.id} done in {record['elapsed_s']:.0f} s")
    return result
