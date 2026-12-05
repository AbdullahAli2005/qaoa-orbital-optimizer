"""Aggregation with bootstrap confidence intervals (K-05).

Runs are flattened into a DataFrame (one row per run), then grouped (default: solver
label × source × size). Each metric gets mean, median, std and a 95 % confidence interval
from a **cluster bootstrap over instances**: instances are resampled with replacement and
each contributes the mean of its seeds. Seeds of the same instance are correlated, so
resampling individual runs would understate the uncertainty (ARCHITECTURE §8.3).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import numpy as np
import pandas as pd

from core.benchmark.storage import RunRecord

DEFAULT_METRICS = (
    "approx_ratio",
    "expected_ratio",
    "most_probable_ratio",
    "is_optimal",
    "success_probability",
    "feasibility_rate",
    "energy_gap",
    "wall_time_s",
    "n_evals",
    "two_qubit_gates",
)


def records_frame(records: Sequence[RunRecord]) -> pd.DataFrame:
    """One row per run: identity, instance attributes, grid params and metrics."""
    rows = []
    for r in records:
        row: dict[str, Any] = {
            "run_id": r.run_id,
            "instance_id": r.instance_id,
            "solver": r.solver,
            "solver_label": r.solver_label,
            "seed": r.seed,
            "status": r.status,
            "error": r.error,
        }
        row.update({k: v for k, v in r.instance.items() if k != "instance_id"})
        row.update(r.params)  # grid values, e.g. p, alpha, noise
        row.update({k: v for k, v in r.metrics.items() if k != "status"})
        rows.append(row)
    df = pd.DataFrame(rows)
    for col in df.columns:  # dict-valued grid params (e.g. noise) → readable strings
        if df[col].map(lambda v: isinstance(v, dict)).any():
            df[col] = df[col].map(
                lambda v: (
                    ",".join(f"{k}={x}" for k, x in sorted(v.items())) if isinstance(v, dict) else v
                )
            )
    return df


def cluster_bootstrap_ci(
    values: pd.Series,
    clusters: pd.Series,
    *,
    n_boot: int = 2000,
    confidence: float = 0.95,
    seed: int = 0,
) -> tuple[float, float]:
    """CI of the mean, resampling clusters (instances) with replacement."""
    frame = pd.DataFrame({"v": values.astype(float), "c": clusters}).dropna()
    if frame.empty:
        return float("nan"), float("nan")
    per_cluster = frame.groupby("c")["v"].mean().to_numpy()
    if per_cluster.size == 1:
        v = float(per_cluster[0])
        return v, v
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, per_cluster.size, size=(n_boot, per_cluster.size))
    means = per_cluster[idx].mean(axis=1)
    lo, hi = np.percentile(means, [(1 - confidence) / 2 * 100, (1 + confidence) / 2 * 100])
    return float(lo), float(hi)


def summarize(
    df: pd.DataFrame,
    group_by: Sequence[str],
    metrics: Sequence[str] | None = None,
    *,
    n_boot: int = 2000,
    seed: int = 0,
) -> pd.DataFrame:
    """Per-group statistics over successful runs (failed runs are counted, not averaged)."""
    if df.empty:
        return pd.DataFrame()
    group_by = [g for g in group_by if g in df.columns]
    metrics = [m for m in (metrics or DEFAULT_METRICS) if m in df.columns]
    out = []
    for raw_key, group in df.groupby(group_by, dropna=False, sort=True):
        key = raw_key if isinstance(raw_key, tuple) else (raw_key,)
        ok = group[group["status"] == "ok"]
        row: dict[str, Any] = dict(zip(group_by, key, strict=True))
        row.update(
            n_runs=len(group),
            n_ok=len(ok),
            n_failed=len(group) - len(ok),
            n_instances=ok["instance_id"].nunique(),
        )
        for m in metrics:
            values = pd.to_numeric(ok[m], errors="coerce")
            if values.notna().sum() == 0:
                continue
            lo, hi = cluster_bootstrap_ci(values, ok["instance_id"], n_boot=n_boot, seed=seed)
            row.update(
                {
                    f"{m}_mean": float(values.mean()),
                    f"{m}_median": float(values.median()),
                    f"{m}_std": float(values.std(ddof=1)) if values.notna().sum() > 1 else 0.0,
                    f"{m}_ci_low": lo,
                    f"{m}_ci_high": hi,
                }
            )
        out.append(row)
    return pd.DataFrame(out)
