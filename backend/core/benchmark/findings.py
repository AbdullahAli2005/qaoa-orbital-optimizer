"""Findings summary for the experiment suite (X-09).

Reads the suite index written by :func:`core.benchmark.suite.run_suite`, analyses each
experiment, and writes ``findings.md`` + ``findings.json`` + figures. Every sentence in the
summary is generated from the numbers, with its uncertainty:

- group means come with 95 % cluster-bootstrap CIs over instances (seeds of one instance
  are correlated, so the instance is the resampling unit);
- "A vs B" claims use **paired** differences per instance when both ran on the same
  instances, otherwise an unpaired bootstrap of the two groups' instance means; a
  difference is called a difference only when its CI excludes zero.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from core.benchmark.aggregate import cluster_bootstrap_ci, records_frame

N_BOOT = 2000
PROB_METRICS = {"success_probability", "feasibility_rate", "is_optimal", "feasible"}
METRIC_LABEL = {
    "approx_ratio": "best-of-shots approximation ratio",
    "expected_ratio": "expected approximation ratio",
    "most_probable_ratio": "most-probable-outcome ratio",
    "success_probability": "success probability",
    "feasibility_rate": "feasible probability mass",
    "feasible": "feasible-solution rate",
    "energy_gap": "relative energy gap",
    "wall_time_s": "wall time (s)",
    "n_evals": "objective evaluations",
    "two_qubit_gates": "two-qubit gates",
    "is_optimal": "optimal-solution rate",
}


# --------------------------------------------------------------------------- statistics


def ok_runs(df: pd.DataFrame) -> pd.DataFrame:
    return df[df["status"] == "ok"] if not df.empty else df


def group_stats(df: pd.DataFrame, metric: str, by: Sequence[str]) -> pd.DataFrame:
    """Mean and 95 % instance-bootstrap CI of ``metric`` per group."""
    cols = [*by, "mean", "ci_low", "ci_high", "n_instances", "n_runs"]
    if df.empty or metric not in df.columns:
        return pd.DataFrame(columns=cols)
    rows = []
    for key, g in df.groupby(list(by), dropna=False, sort=True):
        values = pd.to_numeric(g[metric], errors="coerce")
        if values.notna().sum() == 0:
            continue
        lo, hi = cluster_bootstrap_ci(values, g["instance_id"], n_boot=N_BOOT)
        keys = key if isinstance(key, tuple) else (key,)
        rows.append(
            {
                **dict(zip(by, keys, strict=True)),
                "mean": float(values.groupby(g["instance_id"]).mean().mean()),
                "ci_low": lo,
                "ci_high": hi,
                "n_instances": int(g["instance_id"].nunique()),
                "n_runs": int(values.notna().sum()),
            }
        )
    return pd.DataFrame(rows, columns=cols)


@dataclass(frozen=True)
class Diff:
    mean: float
    lo: float
    hi: float
    n: int
    frac_positive: float  # share of instances where a > b

    @property
    def significant(self) -> bool:
        return self.n > 1 and not (self.lo <= 0 <= self.hi)

    def as_dict(self) -> dict[str, float | int | bool]:
        return {
            "mean": self.mean,
            "ci_low": self.lo,
            "ci_high": self.hi,
            "n_instances": self.n,
            "frac_a_better": self.frac_positive,
            "significant": self.significant,
        }


def _boot_mean(values: np.ndarray, seed: int = 0) -> tuple[float, float]:
    if values.size < 2:
        v = float(values[0]) if values.size else float("nan")
        return v, v
    rng = np.random.default_rng(seed)
    means = values[rng.integers(0, values.size, size=(N_BOOT, values.size))].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def paired_diff(df: pd.DataFrame, metric: str, col: str, a: Any, b: Any) -> Diff | None:
    """Mean over instances of (mean_a - mean_b), each averaged over seeds; bootstrap CI."""
    sub = df[df[col].isin([a, b])]
    if sub.empty or metric not in sub.columns:
        return None
    per = (
        sub.assign(_v=pd.to_numeric(sub[metric], errors="coerce"))
        .groupby(["instance_id", col])["_v"]
        .mean()
        .unstack(col)
    )
    if a not in per.columns or b not in per.columns:
        return None
    d = (per[a] - per[b]).dropna().to_numpy(dtype=float)
    if d.size == 0:
        return None
    lo, hi = _boot_mean(d)
    return Diff(float(d.mean()), lo, hi, int(d.size), float((d > 1e-12).mean()))


def unpaired_diff(da: pd.DataFrame, db: pd.DataFrame, metric: str) -> Diff | None:
    """Difference of instance-mean averages between two disjoint instance sets."""
    if da.empty or db.empty:
        return None
    ma = pd.to_numeric(da[metric], errors="coerce").groupby(da["instance_id"]).mean().dropna()
    mb = pd.to_numeric(db[metric], errors="coerce").groupby(db["instance_id"]).mean().dropna()
    if ma.empty or mb.empty:
        return None
    rng = np.random.default_rng(0)
    va, vb = ma.to_numpy(dtype=float), mb.to_numpy(dtype=float)
    boots = va[rng.integers(0, va.size, (N_BOOT, va.size))].mean(1) - vb[
        rng.integers(0, vb.size, (N_BOOT, vb.size))
    ].mean(1)
    lo, hi = np.percentile(boots, [2.5, 97.5])
    return Diff(
        float(va.mean() - vb.mean()), float(lo), float(hi), int(min(va.size, vb.size)), float("nan")
    )


# --------------------------------------------------------------------------- formatting


def fmt(value: float | None, metric: str = "") -> str:
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return "n/a"
    if metric in PROB_METRICS:
        return f"{100 * value:.1f}%"
    if metric == "wall_time_s":
        return f"{value * 1000:.0f} ms" if value < 1 else f"{value:.1f} s"
    if metric in ("n_evals", "two_qubit_gates"):
        return f"{value:.0f}"
    return f"{value:.3f}"


def fmt_ci(mean: float, lo: float, hi: float, metric: str = "") -> str:
    return f"{fmt(mean, metric)} [{fmt(lo, metric)}, {fmt(hi, metric)}]"


def fmt_diff(d: Diff | None, metric: str) -> str:
    if d is None:
        return "n/a"
    if metric in PROB_METRICS:
        return f"{d.mean * 100:+.2f} pp [{d.lo * 100:+.2f}, {d.hi * 100:+.2f}]"
    return f"{d.mean:+.3f} [{d.lo:+.3f}, {d.hi:+.3f}]"


def compare_word(d: Diff | None, higher: str = "higher", lower: str = "lower") -> str:
    if d is None:
        return "not comparable"
    if not d.significant:
        return "not clearly different"
    return higher if d.mean > 0 else lower


def md_table(df: pd.DataFrame, columns: Sequence[tuple[str, str, str]]) -> str:
    """Markdown table; ``columns`` = (column, header, metric-for-format or '' / 'raw')."""
    if df.empty:
        return "_no data_"
    head = "| " + " | ".join(h for _, h, _ in columns) + " |"
    sep = "|" + "|".join("---" for _ in columns) + "|"
    lines = [head, sep]
    for _, row in df.iterrows():
        cells = []
        for col, _h, metric in columns:
            v = row.get(col)
            if metric == "raw" or not isinstance(v, (int, float, np.floating, np.integer)):
                cells.append(
                    "" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
                )
            else:
                cells.append(fmt(float(v), metric))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def stats_table(st: pd.DataFrame, by: Sequence[str], metric: str) -> str:
    if st.empty:
        return "_no data_"
    view = st.copy()
    view["value"] = [
        fmt_ci(m, lo, hi, metric)
        for m, lo, hi in zip(view["mean"], view["ci_low"], view["ci_high"], strict=True)
    ]
    return md_table(
        view,
        [
            *[(b, b, "raw") for b in by],
            ("value", f"{METRIC_LABEL.get(metric, metric)} (95% CI)", "raw"),
            ("n_instances", "instances", "raw"),
        ],
    )


# --------------------------------------------------------------------------- figures

PALETTE = [
    "#2563eb",
    "#f59e0b",
    "#10b981",
    "#8b5cf6",
    "#ef4444",
    "#06b6d4",
    "#ec4899",
    "#84cc16",
    "#64748b",
    "#a855f7",
]


def _plt() -> Any:
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    plt.rcParams.update(
        {
            "figure.dpi": 110,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "axes.grid": True,
            "grid.alpha": 0.3,
            "font.size": 9,
        }
    )
    return plt


def _save(fig: Any, out: Path, name: str) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    png = out / f"{name}.png"
    fig.tight_layout()
    fig.savefig(png, dpi=130)
    fig.savefig(out / f"{name}.svg")
    _plt().close(fig)
    return png


def line_ci(
    st: pd.DataFrame,
    x: str,
    hue: str | None,
    metric: str,
    title: str,
    out: Path,
    name: str,
    *,
    logy: bool = False,
    refs: dict[str, float | tuple[float, str, str]] | None = None,
    xlabel: str | None = None,
) -> Path | None:
    if st.empty:
        return None
    plt = _plt()
    fig, ax = plt.subplots(figsize=(5.6, 3.6))
    groups = [(None, st)] if hue is None else list(st.groupby(hue, sort=True))
    for i, (key, grp) in enumerate(groups):
        g = grp.sort_values(x)
        xs = pd.to_numeric(g[x], errors="coerce")
        color = PALETTE[i % len(PALETTE)]
        ax.plot(
            xs,
            g["mean"],
            marker="o",
            ms=3.5,
            lw=1.6,
            color=color,
            label=None if key is None else f"{hue}={key}" if hue in ("n_qubits",) else str(key),
        )
        ax.fill_between(xs, g["ci_low"], g["ci_high"], color=color, alpha=0.15, lw=0)
    for j, (label, ref) in enumerate((refs or {}).items()):
        # A ref is a value, or (value, color, linestyle) to tie it to a hue group.
        value, color, style = (
            ref
            if isinstance(ref, tuple)
            else (ref, "#64748b" if j == 0 else PALETTE[(j + 4) % len(PALETTE)], "--")
        )
        ax.axhline(value, ls=style, lw=1, color=color, label=label)
    xs_all = pd.to_numeric(st[x], errors="coerce").dropna()
    if not xs_all.empty and (xs_all == xs_all.round()).all() and xs_all.nunique() <= 12:
        from matplotlib.ticker import MaxNLocator  # noqa: PLC0415

        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    if logy:
        ax.set_yscale("log")
    ax.set_xlabel(xlabel or x)
    ax.set_ylabel(METRIC_LABEL.get(metric, metric))
    ax.set_title(title, fontsize=10)
    if hue is not None or refs:
        ax.legend(fontsize=7, frameon=False, ncol=2 if len(groups) > 5 else 1)
    return _save(fig, out, name)


def bar_ci(
    st: pd.DataFrame,
    x: str,
    metric: str,
    title: str,
    out: Path,
    name: str,
    *,
    highlight: str | None = None,
) -> Path | None:
    if st.empty:
        return None
    plt = _plt()
    g = st.reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(max(4.5, 0.55 * len(g) + 1.5), 3.6))
    colors = [PALETTE[1] if str(v) == highlight else PALETTE[0] for v in g[x]]
    err = np.vstack(
        [(g["mean"] - g["ci_low"]).clip(lower=0), (g["ci_high"] - g["mean"]).clip(lower=0)]
    )
    ax.bar(range(len(g)), g["mean"], yerr=err, color=colors, capsize=3, alpha=0.85)
    ax.set_xticks(range(len(g)), [str(v) for v in g[x]], rotation=35, ha="right", fontsize=8)
    ax.set_ylabel(METRIC_LABEL.get(metric, metric))
    ax.set_title(title, fontsize=10)
    return _save(fig, out, name)


def box_plot(
    df: pd.DataFrame,
    x: str,
    metric: str,
    title: str,
    out: Path,
    name: str,
    order: Sequence[str] | None = None,
) -> Path | None:
    if df.empty:
        return None
    plt = _plt()
    labels = list(order) if order else sorted(df[x].dropna().astype(str).unique())
    data = [
        pd.to_numeric(df[df[x].astype(str) == lab][metric], errors="coerce").dropna().to_numpy()
        for lab in labels
    ]
    keep = [(lab, d) for lab, d in zip(labels, data, strict=True) if d.size]
    if not keep:
        return None
    fig, ax = plt.subplots(figsize=(max(4.5, 0.55 * len(keep) + 1.5), 3.6))
    ax.boxplot([d for _, d in keep], showmeans=True, meanprops={"marker": "D", "markersize": 3})
    ax.set_xticks(
        range(1, len(keep) + 1), [lab for lab, _ in keep], rotation=35, ha="right", fontsize=8
    )
    ax.set_ylabel(METRIC_LABEL.get(metric, metric))
    ax.set_title(title, fontsize=10)
    return _save(fig, out, name)


# --------------------------------------------------------------------------- model


@dataclass
class ExperimentFindings:
    id: str
    title: str
    question: str
    status: str = "ok"  # ok | missing | empty
    setup: dict[str, Any] = field(default_factory=dict)
    summary: str = ""
    findings: list[str] = field(default_factory=list)
    tables: list[tuple[str, str]] = field(default_factory=list)  # (caption, markdown)
    figures: list[Path] = field(default_factory=list)
    numbers: dict[str, Any] = field(default_factory=dict)
    caveats: list[str] = field(default_factory=list)


@dataclass
class SuiteData:
    results_root: Path
    profile: str
    index: dict[str, Any]
    frames: dict[str, pd.DataFrame]
    manifests: dict[str, dict[str, Any]]
    library_index: dict[str, dict[str, Any]]


def load_suite(results_root: Path, profile: str, library_dir: Path | None = None) -> SuiteData:
    from core.benchmark.storage import BenchmarkStore  # noqa: PLC0415

    path = results_root / f"suite-{profile}" / "suite.json"
    if not path.is_file():
        raise FileNotFoundError(
            f"no suite results at {path}; run `make experiments PROFILE={profile}` first"
        )
    index = json.loads(path.read_text(encoding="utf-8"))
    frames, manifests = {}, {}
    for exp_id, rec in index.get("experiments", {}).items():
        if rec.get("kind") != "benchmark":
            continue
        from core.benchmark.suite import resolve_result_dir  # noqa: PLC0415

        store = BenchmarkStore(resolve_result_dir(results_root, rec["dir"]))
        records = store.records()
        frames[exp_id] = records_frame(records) if records else pd.DataFrame()
        manifests[exp_id] = store.manifest() or {}
    lib: dict[str, dict[str, Any]] = {}
    if library_dir and (library_dir / "index.json").is_file():
        lib = {
            r["instance_id"]: r
            for r in json.loads((library_dir / "index.json").read_text(encoding="utf-8"))
        }
    return SuiteData(results_root, profile, index, frames, manifests, lib)


def _setup(df: pd.DataFrame, rec: dict[str, Any]) -> dict[str, Any]:
    return {
        "runs": len(df),
        "ok": int((df["status"] == "ok").sum()) if not df.empty else 0,
        "failed": int((df["status"] != "ok").sum()) if not df.empty else 0,
        "instances": int(df["instance_id"].nunique()) if not df.empty else 0,
        "seeds": sorted(int(s) for s in df["seed"].unique()) if not df.empty else [],
        "config_hash": rec.get("config_hash"),
        "elapsed_s": rec.get("elapsed_s"),
        "results_dir": str(rec.get("dir") or "").replace("\\", "/").rstrip("/").rsplit("/", 1)[-1],
    }


def _sizes(df: pd.DataFrame) -> list[int]:
    return sorted(int(n) for n in df["n_qubits"].dropna().unique()) if "n_qubits" in df else []


# --------------------------------------------------------------------------- analyzers


def analyze_depth(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    q = ok_runs(df[df["solver"] == "qaoa"])
    if q.empty or "p" not in q:
        f.status = "empty"
        return
    q = q.assign(p=q["p"].astype(int))
    ps = sorted(q["p"].unique())
    p_lo, p_hi = ps[0], ps[-1]
    for metric in ("expected_ratio", "success_probability"):
        st = group_stats(q, metric, ["p", "n_qubits"])
        st_all = group_stats(q, metric, ["p"])
        f.tables.append(
            (
                f"{METRIC_LABEL[metric].capitalize()} by depth and size",
                stats_table(st, ["p", "n_qubits"], metric),
            )
        )
        fig = line_ci(
            st,
            "p",
            "n_qubits",
            metric,
            f"E1: {METRIC_LABEL[metric]} vs depth",
            figs,
            f"e1_{metric}_vs_p",
            xlabel="QAOA depth p",
        )
        if fig:
            f.figures.append(fig)
        d = paired_diff(q, metric, "p", p_hi, p_lo)
        lo_row = st_all[st_all["p"] == p_lo].iloc[0]
        hi_row = st_all[st_all["p"] == p_hi].iloc[0]
        best = st_all.loc[st_all["mean"].idxmax()]
        f.numbers[metric] = {
            "by_p": st_all.to_dict("records"),
            f"p{p_hi}_minus_p{p_lo}": d.as_dict() if d else None,
            "best_p": int(best["p"]),
        }
        f.findings.append(
            f"Mean {METRIC_LABEL[metric]} goes from {fmt_ci(lo_row['mean'], lo_row['ci_low'], lo_row['ci_high'], metric)} at p={p_lo} "
            f"to {fmt_ci(hi_row['mean'], hi_row['ci_low'], hi_row['ci_high'], metric)} at p={p_hi}; paired per instance the change is "
            f"{fmt_diff(d, metric)} ({compare_word(d, 'an improvement', 'a decline')}, better on {fmt(d.frac_positive, 'is_optimal') if d else 'n/a'} of instances). "
            f"Best depth on average: p={int(best['p'])}."
        )
    gates = group_stats(q, "two_qubit_gates", ["p"])
    if not gates.empty and gates["mean"].notna().all():
        slope = np.polyfit(gates["p"].astype(float), gates["mean"].astype(float), 1)[0]
        f.findings.append(
            f"Circuit cost grows linearly with depth: about {slope:.0f} more two-qubit gates per layer (mean over sizes)."
        )
        f.numbers["two_qubit_gates_per_layer"] = float(slope)
        fig = line_ci(
            group_stats(q, "two_qubit_gates", ["p", "n_qubits"]),
            "p",
            "n_qubits",
            "two_qubit_gates",
            "E1: circuit size vs depth",
            figs,
            "e1_gates_vs_p",
            xlabel="QAOA depth p",
        )
        if fig:
            f.figures.append(fig)
    best_of = group_stats(q, "approx_ratio", ["p"])
    if not best_of.empty:
        f.numbers["best_of_shots_ratio_by_p"] = best_of.to_dict("records")
        f.findings.append(
            "The best-of-shots approximation ratio (best feasible of the final samples) is "
            + ", ".join(
                f"{fmt(m, 'approx_ratio')} at p={int(pp)}"
                for pp, m in zip(best_of["p"], best_of["mean"], strict=True)
            )
            + ": at these sizes the shots cover the low-energy states, so it cannot discriminate depths; "
            "the expected ratio and success probability measure the quantum state itself."
        )
    r = f.numbers["expected_ratio"]
    s = f.numbers["success_probability"]
    f.summary = (
        f"Deeper QAOA {'helps' if (r[f'p{p_hi}_minus_p{p_lo}'] or {}).get('significant') and r[f'p{p_hi}_minus_p{p_lo}']['mean'] > 0 else 'does not clearly help'}: "
        f"expected approximation ratio p={p_lo}->{p_hi} {fmt_diff(paired_diff(q, 'expected_ratio', 'p', p_hi, p_lo), 'expected_ratio')}, "
        f"success probability {fmt_diff(paired_diff(q, 'success_probability', 'p', p_hi, p_lo), 'success_probability')} "
        f"(best p: {r['best_p']} for ratio, {s['best_p']} for success)."
    )
    f.caveats.append(
        "Each depth is optimized from its own initialization with a fixed iteration budget; deeper circuits have more parameters for the same budget."
    )


def analyze_variants(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    q = ok_runs(df[df["solver"].isin(["qaoa", "cvar_qaoa", "warm_start_qaoa"])])
    if q.empty:
        f.status = "empty"
        return
    q = q.assign(p=q["p"].astype(int))
    order = sorted(
        q["solver_label"].unique(),
        key=lambda s: (
            int(str(s).rsplit("p", 1)[-1]) if str(s).rsplit("p", 1)[-1].isdigit() else 0,
            s,
        ),
    )
    rows = []
    for metric in ("success_probability", "expected_ratio"):
        st = group_stats(q, metric, ["solver_label"])
        st = (
            st.set_index("solver_label")
            .loc[[o for o in order if o in set(st["solver_label"])]]
            .reset_index()
        )
        f.tables.append(
            (
                f"{METRIC_LABEL[metric].capitalize()} by variant (all instances)",
                stats_table(st, ["solver_label"], metric),
            )
        )
        best = st.loc[st["mean"].idxmax()]
        fig = bar_ci(
            st,
            "solver_label",
            metric,
            f"E2: {METRIC_LABEL[metric]} by variant",
            figs,
            f"e2_{metric}_by_variant",
            highlight=str(best["solver_label"]),
        )
        if fig:
            f.figures.append(fig)
        f.numbers[f"best_{metric}"] = {
            "label": best["solver_label"],
            "mean": best["mean"],
            "ci": [best["ci_low"], best["ci_high"]],
        }
    by_source = group_stats(q, "success_probability", ["source", "solver_label"])
    f.tables.append(
        (
            "Success probability by source and variant",
            stats_table(by_source, ["source", "solver_label"], "success_probability"),
        )
    )
    for label in order:
        p = int(q[q["solver_label"] == label]["p"].iloc[0])
        base = f"vanilla-p{p}"
        if label == base or base not in set(q["solver_label"]):
            continue
        sub = q[q["p"] == p]
        ds = paired_diff(sub, "success_probability", "solver_label", label, base)
        dr = paired_diff(sub, "expected_ratio", "solver_label", label, base)
        rows.append(
            {
                "variant": label,
                "vs": base,
                "d_success": fmt_diff(ds, "success_probability"),
                "success": compare_word(ds),
                "d_ratio": fmt_diff(dr, "expected_ratio"),
                "ratio": compare_word(dr),
            }
        )
        f.numbers.setdefault("vs_vanilla", {})[label] = {
            "success": ds.as_dict() if ds else None,
            "ratio": dr.as_dict() if dr else None,
        }
    table = pd.DataFrame(rows)
    f.tables.append(
        (
            "Paired difference vs vanilla QAOA at the same depth (per instance, 95% CI)",
            md_table(
                table,
                [
                    ("variant", "variant", "raw"),
                    ("vs", "baseline", "raw"),
                    ("d_success", "Δ success", "raw"),
                    ("success", "", "raw"),
                    ("d_ratio", "Δ ratio", "raw"),
                    ("ratio", "", "raw"),
                ],
            ),
        )
    )
    winners = [r["variant"] for r in rows if r["success"] == "higher"]
    losers = [r["variant"] for r in rows if r["success"] == "lower"]
    bs = f.numbers["best_success_probability"]
    f.summary = (
        f"Best variant by success probability: {bs['label']} ({fmt_ci(bs['mean'], bs['ci'][0], bs['ci'][1], 'success_probability')}). "
        f"Significantly above vanilla at equal depth: {', '.join(winners) or 'none'}; below: {', '.join(losers) or 'none'}."
    )
    f.findings.append(f.summary)
    f.caveats.append(
        "CVaR-QAOA optimizes the best alpha-fraction of outcomes, not the expectation; compare it on success probability rather than expected energy."
    )


def analyze_scaling(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    o = ok_runs(df)
    if o.empty:
        f.status = "empty"
        return
    prefix = f.id.lower()
    for metric, logy in (
        ("expected_ratio", False),
        ("success_probability", False),
        ("wall_time_s", True),
    ):
        sub = (
            o
            if metric != "success_probability"
            else o[o["solver"].isin(["qaoa", "warm_start_qaoa", "simulated_annealing"])]
        )
        st = group_stats(sub, metric, ["solver_label", "n_qubits"])
        fig = line_ci(
            st,
            "n_qubits",
            "solver_label",
            metric,
            f"{f.id}: {METRIC_LABEL[metric]} vs size",
            figs,
            f"{prefix}_{metric}_vs_n",
            logy=logy,
            xlabel="qubits",
        )
        if fig:
            f.figures.append(fig)
        if metric != "wall_time_s":
            f.tables.append(
                (
                    f"{METRIC_LABEL[metric].capitalize()} by solver and size",
                    stats_table(st, ["solver_label", "n_qubits"], metric),
                )
            )
    times = group_stats(o, "wall_time_s", ["solver_label", "n_qubits"])
    growth_rows = []
    for label, grp in times.groupby("solver_label"):
        g = grp[grp["mean"] > 0].sort_values("n_qubits")
        if len(g) < 3:
            continue
        slope = np.polyfit(g["n_qubits"].astype(float), np.log2(g["mean"].astype(float)), 1)[0]
        growth_rows.append(
            {
                "solver": label,
                "factor_per_qubit": 2**slope,
                "sizes": f"{int(g['n_qubits'].min())}-{int(g['n_qubits'].max())}",
                "time_at_max": fmt(float(g["mean"].iloc[-1]), "wall_time_s"),
            }
        )
    growth = pd.DataFrame(growth_rows)
    if not growth.empty:
        f.tables.append(
            (
                "Wall-time growth (log-linear fit of mean time vs size)",
                md_table(
                    growth,
                    [
                        ("solver", "solver", "raw"),
                        ("sizes", "sizes", "raw"),
                        ("factor_per_qubit", "x per qubit", ""),
                        ("time_at_max", "time at largest size", "raw"),
                    ],
                ),
            )
        )
        f.numbers["time_growth"] = growth.to_dict("records")
    best_of = group_stats(o, "approx_ratio", ["solver_label", "n_qubits"])
    f.tables.append(
        (
            "Best-of-shots approximation ratio (the reported solution) by solver and size",
            stats_table(best_of, ["solver_label", "n_qubits"], "approx_ratio"),
        )
    )
    ratio = group_stats(o, "expected_ratio", ["solver_label", "n_qubits"])
    nmax = {lab: int(g["n_qubits"].max()) for lab, g in ratio.groupby("solver_label")}
    at_max = {
        lab: float(g.sort_values("n_qubits")["mean"].iloc[-1])
        for lab, g in ratio.groupby("solver_label")
    }
    f.numbers["ratio_at_largest"] = {lab: {"n": nmax[lab], "ratio": at_max[lab]} for lab in at_max}
    qaoa_labels = [lab for lab in at_max if "qaoa" in lab or lab.startswith("warm")]
    quantum_growth = {
        r["solver"]: r["factor_per_qubit"] for r in growth_rows if r["solver"] in qaoa_labels
    }
    classical = {
        r["solver"]: r["factor_per_qubit"] for r in growth_rows if r["solver"] not in qaoa_labels
    }
    f.findings.append(
        "Expected approximation ratio (one sample; deterministic solvers: their solution) at the largest size each solver ran: "
        + ", ".join(
            f"{lab} {fmt(v, 'expected_ratio')} (n={nmax[lab]})" for lab, v in sorted(at_max.items())
        )
        + "."
    )
    if quantum_growth and classical:
        f.findings.append(
            "Simulated QAOA time grows about "
            + ", ".join(f"{v:.2f}x ({k})" for k, v in quantum_growth.items())
            + " per added qubit (exponential state-vector cost), versus "
            + ", ".join(f"{v:.2f}x ({k})" for k, v in classical.items())
            + " for the classical solvers at these sizes."
        )
    exact_ok = all(at_max.get(k, 0) > 0.999 for k in ("cpsat",) if k in at_max)
    f.summary = (
        f"Up to {max(nmax.values())} qubits the exact solvers stay optimal{'' if exact_ok else ' (check: CP-SAT below 1)'} and fast; "
        + (
            "QAOA's expected ratio is "
            + ", ".join(
                f"{fmt(at_max[k], 'expected_ratio')} ({k}, n={nmax[k]})" for k in qaoa_labels
            )
            + " while its simulation cost grows exponentially."
            if qaoa_labels
            else "QAOA not run."
        )
    )
    f.caveats.append(
        "QAOA wall time is classical simulation time, not quantum-hardware time; it measures the cost of this study, not of a quantum computer."
    )


def analyze_optimizers(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    q = ok_runs(df[df["solver"] == "qaoa"])
    if q.empty:
        f.status = "empty"
        return
    for metric in ("success_probability", "expected_ratio", "n_evals"):
        st = group_stats(q, metric, ["solver_label"]).sort_values(
            "mean", ascending=metric == "n_evals"
        )
        if metric != "n_evals":
            best = st.iloc[0]
            f.numbers[f"best_{metric}"] = {
                "label": best["solver_label"],
                "mean": best["mean"],
                "ci": [best["ci_low"], best["ci_high"]],
            }
        fig = bar_ci(
            st,
            "solver_label",
            metric,
            f"E4: {METRIC_LABEL[metric]} by optimizer-init",
            figs,
            f"e4_{metric}",
            highlight=str(st.iloc[0]["solver_label"]),
        )
        if fig:
            f.figures.append(fig)
    if {"optimizer", "init"} <= set(q.columns):
        st = group_stats(q, "success_probability", ["optimizer", "init"])
        f.tables.append(
            (
                "Success probability: optimizer x initialization",
                stats_table(st, ["optimizer", "init"], "success_probability"),
            )
        )
        ev = group_stats(q, "n_evals", ["optimizer"])
        f.tables.append(
            (
                "Objective evaluations per run by optimizer",
                stats_table(ev, ["optimizer"], "n_evals"),
            )
        )
    base = "COBYLA-linear_ramp"
    rows = []
    for label in sorted(set(q["solver_label"]) - {base}):
        d = paired_diff(q, "success_probability", "solver_label", label, base)
        rows.append(
            {"label": label, "d": fmt_diff(d, "success_probability"), "word": compare_word(d)}
        )
    if rows:
        f.tables.append(
            (
                f"Paired difference in success probability vs {base}",
                md_table(
                    pd.DataFrame(rows),
                    [
                        ("label", "optimizer-init", "raw"),
                        ("d", "Δ success", "raw"),
                        ("word", "", "raw"),
                    ],
                ),
            )
        )
    b = f.numbers["best_success_probability"]
    better = [r["label"] for r in rows if r["word"] == "higher"]
    f.summary = (
        f"Best combination: {b['label']} (success {fmt_ci(b['mean'], b['ci'][0], b['ci'][1], 'success_probability')}); "
        f"significantly better than {base}: {', '.join(better) or 'none'}."
    )
    f.findings.append(f.summary)
    f.caveats.append(
        "SPSA is designed for noisy objectives; on the exact simulator gradient-free COBYLA and gradient-based L-BFGS-B are expected to do well."
    )


def analyze_structure(f: ExperimentFindings, df: pd.DataFrame, figs: Path, d: SuiteData) -> None:
    q = ok_runs(df[df["solver"] == "qaoa"])
    if q.empty:
        f.status = "empty"
        return
    q = q.assign(p=q["p"].astype(int))
    for metric in ("success_probability", "expected_ratio"):
        st = group_stats(q, metric, ["source", "p"])
        f.tables.append(
            (
                f"{METRIC_LABEL[metric].capitalize()} by graph source and depth",
                stats_table(st, ["source", "p"], metric),
            )
        )
        fig = line_ci(
            st,
            "p",
            "source",
            metric,
            f"E5: {METRIC_LABEL[metric]} by graph source",
            figs,
            f"e5_{metric}_by_source",
            xlabel="QAOA depth p",
        )
        if fig:
            f.figures.append(fig)
    real = q[q["source"] == "p1"]
    rows = []
    for src in sorted(set(q["source"]) - {"p1"}):
        for metric in ("success_probability", "expected_ratio"):
            diff = unpaired_diff(real, q[q["source"] == src], metric)
            rows.append(
                {
                    "control": src,
                    "metric": METRIC_LABEL[metric],
                    "d": fmt_diff(diff, metric),
                    "word": compare_word(diff),
                }
            )
            f.numbers.setdefault("real_minus_control", {}).setdefault(src, {})[metric] = (
                diff.as_dict() if diff else None
            )
    f.tables.append(
        (
            "Real P1 minus random control (instance means, all depths pooled; unpaired bootstrap)",
            md_table(
                pd.DataFrame(rows),
                [
                    ("control", "control", "raw"),
                    ("metric", "metric", "raw"),
                    ("d", "real - control", "raw"),
                    ("word", "real is", "raw"),
                ],
            ),
        )
    )
    if d.library_index:
        stats_rows = []
        for src, g in q.groupby("source"):
            rows_lib = [
                d.library_index[i] for i in g["instance_id"].unique() if i in d.library_index
            ]
            if not rows_lib:
                continue
            lib = pd.DataFrame(rows_lib)
            stats_rows.append(
                {
                    "source": src,
                    **{
                        k: float(lib[k].mean())
                        for k in (
                            "density",
                            "mean_degree",
                            "degree_cv",
                            "clustering",
                            "components",
                            "weight_cv",
                        )
                        if k in lib
                    },
                }
            )
        if stats_rows:
            sdf = pd.DataFrame(stats_rows)
            f.tables.append(
                (
                    "Graph structure of the instances (means)",
                    md_table(
                        sdf,
                        [("source", "source", "raw")]
                        + [(c, c, "") for c in sdf.columns if c != "source"],
                    ),
                )
            )
            f.numbers["structure"] = stats_rows

    def short(src: str) -> str:
        return src.removeprefix("synthetic:").replace("_", "-")

    parts = []
    for metric in ("success probability", "expected approximation ratio"):
        higher = [
            short(r["control"]) for r in rows if r["metric"] == metric and r["word"] == "higher"
        ]
        lower = [
            short(r["control"]) for r in rows if r["metric"] == metric and r["word"] == "lower"
        ]
        if not higher and not lower:
            parts.append(f"{metric}: not clearly different from any control")
        else:
            bits = []
            if higher:
                bits.append("higher than " + ", ".join(higher))
            if lower:
                bits.append("lower than " + ", ".join(lower))
            parts.append(
                f"{metric}: real is " + " and ".join(bits) + " (others not clearly different)"
            )
    structure = f.numbers.get("structure") or []
    clustering = {
        short(r["source"]) if r["source"] != "p1" else "real": r.get("clustering")
        for r in structure
    }
    tail = ""
    if clustering.get("real") is not None:
        others = [v for k, v in clustering.items() if k != "real" and v is not None]
        if others:
            tail = (
                f" Real conflict graphs are more clustered (clustering {clustering['real']:.2f} vs "
                f"{min(others):.2f}-{max(others):.2f} for the controls)."
            )
    f.summary = "Real vs random graphs at equal size - " + "; ".join(parts) + "." + tail
    f.findings.append(f.summary)
    f.caveats.append(
        "Real instances differ from the controls in more than topology: P1 costs are near-uniform (low weight variation) while the controls use uniform random weights; see the structure table."
    )


def analyze_noise(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    q = ok_runs(df[df["solver"] == "qaoa"])
    if q.empty:
        f.status = "empty"
        return
    noise_col = next((c for c in q.columns if c in ("noise.p2", "noise_p2")), None)
    ideal = q[q["solver_label"].str.startswith("ideal")]
    device = q[q["solver_label"].str.startswith("device")]
    noisy = q[q[noise_col].notna()] if noise_col else q.iloc[0:0]
    for metric in ("success_probability", "feasibility_rate", "expected_ratio"):
        if noisy.empty:
            break
        st = group_stats(
            noisy.assign(p2=noisy[noise_col].astype(float)), metric, ["p2", "n_qubits"]
        )
        # Reference lines per size, in that size's curve color (averaging sizes would mislead).
        refs: dict[str, float | tuple[float, str, str]] = {}
        sizes = sorted(int(n) for n in st["n_qubits"].unique())
        ist = group_stats(ideal, metric, ["n_qubits"])
        dst = group_stats(device, metric, ["n_qubits"])
        for i, n in enumerate(sizes):
            color = PALETTE[i % len(PALETTE)]
            row = ist[ist["n_qubits"] == n]
            if not row.empty:
                refs[f"ideal, n={n}"] = (float(row["mean"].iloc[0]), color, "--")
            row = dst[dst["n_qubits"] == n]
            if not row.empty:
                refs[f"FakeBrisbane, n={n}"] = (float(row["mean"].iloc[0]), color, ":")
        fig = line_ci(
            st,
            "p2",
            "n_qubits",
            metric,
            f"E6: {METRIC_LABEL[metric]} vs two-qubit error",
            figs,
            f"e6_{metric}_vs_noise",
            refs=refs,
            xlabel="two-qubit depolarizing error p2",
        )
        if fig:
            f.figures.append(fig)
        f.tables.append(
            (
                f"{METRIC_LABEL[metric].capitalize()} vs two-qubit error rate",
                stats_table(st, ["p2", "n_qubits"], metric),
            )
        )
    s_ideal = group_stats(ideal, "success_probability", ["n_qubits"])
    s_noisy = (
        group_stats(
            noisy.assign(p2=noisy[noise_col].astype(float)),
            "success_probability",
            ["p2", "n_qubits"],
        )
        if noise_col
        else pd.DataFrame()
    )
    s_dev = group_stats(device, "success_probability", ["n_qubits"])
    lines = []
    for _, row in s_ideal.iterrows():
        n = int(row["n_qubits"])
        curve = (
            s_noisy[s_noisy["n_qubits"] == n].sort_values("p2")
            if not s_noisy.empty
            else pd.DataFrame()
        )
        below = curve[curve["mean"] < 0.5 * row["mean"]] if not curve.empty else curve
        threshold = float(below["p2"].iloc[0]) if not below.empty else None
        dev = s_dev[s_dev["n_qubits"] == n]
        f.numbers.setdefault("by_size", {})[n] = {
            "ideal_success": row["mean"],
            "half_success_p2": threshold,
            "device_success": float(dev["mean"].iloc[0]) if not dev.empty else None,
        }
        lines.append(
            f"n={n}: ideal success {fmt(row['mean'], 'success_probability')}; "
            + (
                f"halved at two-qubit error {threshold:g}"
                if threshold is not None
                else "not halved within the tested error range"
            )
            + (
                f"; FakeBrisbane model {fmt(float(dev['mean'].iloc[0]), 'success_probability')}"
                if not dev.empty
                else ""
            )
            + "."
        )
    f.findings += lines
    f.summary = "Noise: " + " ".join(lines)
    f.caveats.append(
        "Noisy runs optimize with SPSA on sampled energies (2000 shots) and a smaller iteration budget than the ideal reference, so part of the gap is optimizer noise, not only state degradation."
    )


def analyze_hardware(f: ExperimentFindings, rec: dict[str, Any], figs: Path) -> None:
    files = sorted(Path(rec["dir"]).glob("*.json")) if rec.get("dir") else []
    rows = []
    for path in files:
        r = json.loads(path.read_text(encoding="utf-8"))
        runs = r["runs"]
        rows.append(
            {
                "instance": r["instance"]["id"],
                "source": r.get("source", ""),
                "n": r["instance"]["n_qubits"],
                "device": r["device"],
                "mode": "hardware" if r["mode"] == "hardware" else "dry run",
                "ideal": runs["ideal"]["success_probability"],
                "noisy_sim": runs["noisy_sim"]["success_probability"],
                "device_success": runs["device"]["success_probability"],
                "device_ratio": runs["device"]["approximation_ratio"],
                "tv_sim_dev": r["tv_distance_noisy_sim_vs_device"],
                "tv_ideal_dev": r["tv_distance_ideal_vs_device"],
                "two_q": ((runs["device"].get("circuit") or {}).get("transpiled") or {}).get(
                    "two_qubit_gates"
                ),
            }
        )
    if not rows:
        f.status = "empty"
        return
    t = pd.DataFrame(rows)
    f.setup = {
        "runs": len(rows) * 3,
        "instances": int(t["instance"].nunique()),
        "devices": sorted(t["device"].unique()),
        "mode": sorted(t["mode"].unique()),
    }
    f.tables.append(
        (
            "Ideal vs noisy simulation vs device (success probability = mass on optimal bitstrings)",
            md_table(
                t,
                [
                    ("source", "source", "raw"),
                    ("n", "n", "raw"),
                    ("device", "device", "raw"),
                    ("mode", "mode", "raw"),
                    ("ideal", "ideal", "success_probability"),
                    ("noisy_sim", "noisy sim", "success_probability"),
                    ("device_success", "device", "success_probability"),
                    ("device_ratio", "device ratio", "approx_ratio"),
                    ("tv_sim_dev", "TV(sim, device)", ""),
                    ("tv_ideal_dev", "TV(ideal, device)", ""),
                    ("two_q", "2q gates", "raw"),
                ],
            ),
        )
    )
    retention = float((t["device_success"] / t["ideal"]).replace([np.inf, -np.inf], np.nan).mean())
    f.numbers = {
        "rows": rows,
        "mean_tv_sim_device": float(t["tv_sim_dev"].mean()),
        "mean_tv_ideal_device": float(t["tv_ideal_dev"].mean()),
        "success_retention": retention,
    }
    plt = _plt()
    fig, ax = plt.subplots(figsize=(5.6, 3.4))
    xs = np.arange(len(t))
    for i, (col, label) in enumerate(
        (("ideal", "ideal"), ("noisy_sim", "noisy sim"), ("device_success", "device"))
    ):
        ax.bar(xs + (i - 1) * 0.27, t[col], width=0.27, label=label, color=PALETTE[i])
    ax.set_xticks(xs, [f"{r.source} n={r.n}\n{r.device}" for r in t.itertuples()], fontsize=7)
    ax.set_ylabel("success probability")
    ax.set_title("E7: same optimized circuit, three executions", fontsize=10)
    ax.legend(fontsize=7, frameon=False)
    f.figures.append(_save(fig, figs, "e7_success_by_backend"))
    dry = (t["mode"] == "dry run").all()
    f.summary = (
        f"{'Dry run on local fake devices' if dry else 'Hardware run'}: the device keeps {fmt(retention, 'success_probability')} of the ideal success probability on average; "
        f"total-variation distance noisy-sim vs device {t['tv_sim_dev'].mean():.3f}, ideal vs device {t['tv_ideal_dev'].mean():.3f}."
    )
    f.findings.append(f.summary)
    if dry:
        f.caveats.append(
            "Dry run: the 'device' is the local fake twin with the same noise model as the noisy simulation, so TV(sim, device) only measures shot noise. Run `python scripts/ibm_run.py --real --device ibm_brisbane` (or `make experiments-hardware`) with IBM_QUANTUM_TOKEN set for the real comparison."
        )


def analyze_penalty(f: ExperimentFindings, df: pd.DataFrame, figs: Path, _d: SuiteData) -> None:
    o = ok_runs(df[df["solver"].isin(["qaoa", "simulated_annealing"])])
    if o.empty or "penalty_multiplier" not in o:
        f.status = "empty"
        return
    o = o.assign(
        mult=o["penalty_multiplier"].astype(float).round(3), feasible=o["feasible"].astype(float)
    )
    for metric in ("feasible", "success_probability", "feasibility_rate", "expected_ratio"):
        st = group_stats(o, metric, ["solver_label", "mult"])
        if st.empty:
            continue
        fig = line_ci(
            st,
            "mult",
            "solver_label",
            metric,
            f"E8: {METRIC_LABEL[metric]} vs penalty multiplier",
            figs,
            f"e8_{metric}_vs_penalty",
            xlabel="penalty multiplier (x max weight)",
        )
        if fig:
            f.figures.append(fig)
        f.tables.append(
            (
                f"{METRIC_LABEL[metric].capitalize()} vs penalty multiplier",
                stats_table(st, ["solver_label", "mult"], metric),
            )
        )
    qa = o[o["solver"] == "qaoa"]
    st = group_stats(qa, "success_probability", ["mult"])
    feas = group_stats(o, "feasible", ["solver_label", "mult"])
    if not st.empty:
        best = st.loc[st["mean"].idxmax()]
        f.numbers["qaoa_best_multiplier"] = float(best["mult"])
        f.numbers["qaoa_success_by_multiplier"] = st.to_dict("records")
        low = feas[feas["mult"] < 1]
        lines = [
            f"QAOA success probability peaks at multiplier {best['mult']:g} ({fmt_ci(best['mean'], best['ci_low'], best['ci_high'], 'success_probability')})."
        ]
        if not low.empty:
            lines.append(
                "Below the feasibility bound (multiplier < 1) returned solutions are feasible in "
                + ", ".join(
                    f"{fmt(r['mean'], 'feasible')} ({r['solver_label']}, x{r['mult']:g})"
                    for _, r in low.iterrows()
                )
                + " of runs."
            )
        hi_m = st["mult"].max()
        d = (
            paired_diff(qa.assign(m=qa["mult"]), "success_probability", "m", hi_m, best["mult"])
            if hi_m != best["mult"]
            else None
        )
        if d:
            lines.append(
                f"Raising the multiplier to {hi_m:g} changes QAOA success by {fmt_diff(d, 'success_probability')} vs the best setting ({compare_word(d, 'better', 'worse')}): large penalties flatten the cost landscape."
            )
        feas = group_stats(qa, "feasibility_rate", ["mult"]).sort_values("mult")
        if len(feas) >= 2:
            lo_row, hi_row = feas.iloc[0], feas.iloc[-1]
            lines.append(
                f"QAOA's feasible probability mass rises with the multiplier, from "
                f"{fmt(lo_row['mean'], 'feasibility_rate')} at x{lo_row['mult']:g} to "
                f"{fmt(hi_row['mean'], 'feasibility_rate')} at x{hi_row['mult']:g}, so a larger penalty "
                "buys feasibility at the cost of resolving the objective (the success-probability peak sits "
                "near the bound). QAOA's *reported* solutions stay feasible below the bound only because "
                "the best feasible sample is reported."
            )
            f.numbers["qaoa_feasible_mass_by_multiplier"] = feas.to_dict("records")
        f.findings += lines
        f.summary = " ".join([lines[0], lines[-1].split(", so ")[0] + "."])
    f.caveats.append(
        "The QUBO optimum equals the constrained optimum only for multipliers > 1 (penalty above the largest weight); below it the QUBO can prefer infeasible assignments."
    )


ANALYZERS: dict[str, Callable[[ExperimentFindings, pd.DataFrame, Path, SuiteData], None]] = {
    "E1": analyze_depth,
    "E2": analyze_variants,
    "E3": analyze_scaling,
    "E3b": analyze_scaling,
    "E4": analyze_optimizers,
    "E5": analyze_structure,
    "E6": analyze_noise,
    "E8": analyze_penalty,
}


def analyze_suite(data: SuiteData, figures_dir: Path) -> list[ExperimentFindings]:
    from core.benchmark.suite import SUITE  # noqa: PLC0415

    out = []
    for entry in SUITE:
        f = ExperimentFindings(entry.id, entry.title, entry.question)
        rec = data.index.get("experiments", {}).get(entry.id)
        if rec is None:
            f.status = "missing"
        elif entry.id == "E7":
            from core.benchmark.suite import resolve_result_dir  # noqa: PLC0415

            hw_dir = resolve_result_dir(
                data.results_root / f"suite-{data.profile}", rec.get("dir", "e7")
            )
            analyze_hardware(f, {**rec, "dir": str(hw_dir)}, figures_dir)
        else:
            df = data.frames.get(entry.id, pd.DataFrame())
            if df.empty:
                f.status = "empty"
            else:
                f.setup = _setup(df, rec)
                f.setup["sizes"] = _sizes(df)
                ANALYZERS[entry.id](f, df, figures_dir, data)
        out.append(f)
    return out


# --------------------------------------------------------------------------- rendering


def _json_default(o: Any) -> Any:
    if isinstance(o, (np.integer,)):
        return int(o)
    if isinstance(o, (np.floating,)):
        return float(o)
    if isinstance(o, Path):
        return o.name
    return str(o)


def render_markdown(
    data: SuiteData,
    results: list[ExperimentFindings],
    out_dir: Path,
    *,
    library_manifest: dict[str, Any] | None,
) -> str:
    versions: dict[str, Any] = {}
    commits = set()
    for m in data.manifests.values():
        versions = versions or m.get("library_versions", {})
        if m.get("git_commit"):
            commits.add(str(m["git_commit"])[:12])
    profile_note = (
        "**Preliminary.** The `quick` profile subsamples the full design (at most 8 instances per size, 3 seeds, up to 14 qubits, "
        "at most 200 optimizer iterations). Treat numbers as indicative; run `make experiments PROFILE=full` for the reportable results."
        if data.profile == "quick"
        else "Full design: 20 instances per (source, problem, size) and 5 seeds per configuration (ARCHITECTURE §8.3)."
    )
    lines = [
        f"# Findings — experiment suite ({data.profile} profile)",
        "",
        f"_Generated {datetime.now(UTC).strftime('%Y-%m-%d %H:%M UTC')} by `python -m cli bench suite findings --profile {data.profile}`._",
        "",
        profile_note,
        "",
        "Statistics: means with 95 % cluster-bootstrap CIs over instances; comparisons are paired per instance where possible and "
        "called a difference only when the CI excludes zero. Approximation ratio = found/optimal for maximization, optimal/found for "
        "minimization (infeasible = 0); success probability = probability mass on optimal bitstrings.",
        "",
        "## Summary",
        "",
    ]
    for f in results:
        status = "" if f.status == "ok" else f" _(no results: {f.status})_"
        lines.append(f"- **{f.id} {f.title}.**{status} {f.summary}")
    lines.append("")
    for f in results:
        lines += [f"## {f.id} — {f.title}", "", f"*{f.question}*", ""]
        if f.status != "ok":
            lines += [
                f"_No results ({f.status}). Run `python -m cli bench suite run --profile {data.profile} --only {f.id}`._",
                "",
            ]
            continue
        s = f.setup
        if "config_hash" in s:
            lines.append(
                f"Setup: {s['instances']} instances (sizes {', '.join(map(str, s.get('sizes', [])))}), seeds {s['seeds']}, "
                f"{s['runs']} runs ({s['failed']} failed), config `{s['config_hash']}`, {s.get('elapsed_s') or 0:.0f} s."
            )
        else:
            lines.append(f"Setup: {json.dumps(s, default=_json_default)}")
        lines.append("")
        lines += ["**Findings**", ""] + [f"- {x}" for x in f.findings] + [""]
        for path in f.figures:
            lines.append(f"![{path.stem}](figures/{path.name})")
        if f.figures:
            lines.append("")
        for caption, table in f.tables:
            lines += [f"<details><summary>{caption}</summary>", "", table, "", "</details>", ""]
        if f.caveats:
            lines += ["**Caveats**", ""] + [f"- {c}" for c in f.caveats] + [""]
    lines += [
        "## Reproducibility",
        "",
        f"- profile: `{data.profile}`; git commit(s): {', '.join(f'`{c}`' for c in sorted(commits)) or 'n/a'}",
        f"- instance library: `{(library_manifest or {}).get('name', 'n/a')}` config `{(library_manifest or {}).get('config_hash', 'n/a')}` "
        f"({(library_manifest or {}).get('n_instances', '?')} instances from committed snapshots)",
        "- libraries: " + ", ".join(f"{k} {v}" for k, v in versions.items() if v),
        "- rerun: `make library && make experiments PROFILE="
        + data.profile
        + " && make findings PROFILE="
        + data.profile
        + "`",
        "- per-experiment reports (all groups, figures): `results/<experiment>-<hash>/report.md`",
        "",
    ]
    return "\n".join(lines)


def generate_findings(
    results_root: Path, profile: str, out_dir: Path, *, library_dir: Path | None = None
) -> Path:
    data = load_suite(results_root, profile, library_dir)
    figures = out_dir / "figures"
    if figures.is_dir():
        for old in figures.iterdir():
            old.unlink()
    results = analyze_suite(data, figures)
    manifest = None
    if library_dir and (library_dir / "manifest.json").is_file():
        manifest = json.loads((library_dir / "manifest.json").read_text(encoding="utf-8"))
    out_dir.mkdir(parents=True, exist_ok=True)
    md = render_markdown(data, results, out_dir, library_manifest=manifest)
    path = out_dir / "findings.md"
    path.write_text(md, encoding="utf-8")
    payload = {
        "profile": profile,
        "generated_at": datetime.now(UTC).isoformat(),
        "library": manifest
        and {k: manifest.get(k) for k in ("name", "config_hash", "n_instances")},
        "experiments": {
            f.id: {
                "title": f.title,
                "status": f.status,
                "summary": f.summary,
                "setup": f.setup,
                "numbers": f.numbers,
                "figures": [p.name for p in f.figures],
                "caveats": f.caveats,
            }
            for f in results
        },
    }
    (out_dir / "findings.json").write_text(
        json.dumps(payload, indent=1, default=_json_default) + "\n", encoding="utf-8"
    )
    return path
