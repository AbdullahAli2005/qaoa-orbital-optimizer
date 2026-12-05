"""Exports, figures and a Markdown report (K-08).

Figures are rendered with matplotlib's headless ``Agg`` backend as PNG (for the report)
and SVG (for papers/slides):

- ``line``: mean of ``y`` vs ``x`` per ``hue`` with 95 % cluster-bootstrap CI bands
  (e.g. approximation ratio vs QAOA depth, wall time vs problem size);
- ``box``: distribution of ``y`` per ``hue`` (optionally split by ``x``);
- ``bar``: mean of ``y`` per ``hue`` with CI error bars.

Without explicit figure specs, a default set is chosen from the data: metrics vs ``p`` when
a QAOA depth grid exists, metrics vs ``n_qubits`` when several sizes exist, and a box plot
of the approximation ratio per solver.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import numpy as np
import pandas as pd

from core.benchmark.aggregate import cluster_bootstrap_ci
from core.benchmark.config import ExperimentConfig, FigureSpec

LABELS = {
    "approx_ratio": "approximation ratio",
    "is_optimal": "fraction optimal",
    "success_probability": "success probability",
    "feasibility_rate": "feasibility rate",
    "energy_gap": "normalized energy gap",
    "wall_time_s": "wall time (s)",
    "n_qubits": "qubits",
    "p": "QAOA depth p",
    "two_qubit_gates": "2-qubit gates",
    "n_evals": "objective evaluations",
    "solver_label": "solver",
    "source": "instance source",
    "penalty_multiplier": "penalty / max weight",
}


def export(df: pd.DataFrame, path: Path, fmt: Literal["csv", "json"]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "csv":
        df.to_csv(path, index=False)
    else:
        path.write_text(
            df.to_json(orient="records", indent=1, default_handler=str) + "\n", encoding="utf-8"
        )
    return path


def default_figures(df: pd.DataFrame) -> list[FigureSpec]:
    figs: list[FigureSpec] = []
    if "p" in df.columns and df["p"].nunique(dropna=True) > 1:
        for y in ("approx_ratio", "success_probability", "energy_gap"):
            figs.append(FigureSpec(name=f"{y}_vs_p", x="p", y=y, hue="source"))
    if df["n_qubits"].nunique() > 1:
        figs.append(FigureSpec(name="approx_ratio_vs_n", x="n_qubits", y="approx_ratio"))
        figs.append(FigureSpec(name="success_vs_n", x="n_qubits", y="success_probability"))
        figs.append(FigureSpec(name="time_vs_n", x="n_qubits", y="wall_time_s", logy=True))
    figs.append(
        FigureSpec(
            name="approx_ratio_box",
            kind="box",
            x="solver_label",
            y="approx_ratio",
            hue="solver_label",
        )
    )
    return figs


def _filtered(df: pd.DataFrame, spec: FigureSpec) -> pd.DataFrame:
    out = df[df["status"] == "ok"]
    for col, value in spec.where.items():
        if col in out.columns:
            out = out[out[col].isin(value if isinstance(value, list) else [value])]
    return out


def render_figure(
    df: pd.DataFrame, spec: FigureSpec, out_dir: Path, *, n_boot: int = 1000
) -> list[Path]:
    import matplotlib  # noqa: PLC0415

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt  # noqa: PLC0415

    data = _filtered(df, spec)
    if data.empty or spec.y not in data.columns or spec.x not in data.columns:
        return []
    data = data.assign(**{spec.y: pd.to_numeric(data[spec.y], errors="coerce")}).dropna(
        subset=[spec.y]
    )
    if data.empty:
        return []
    hue = spec.hue if spec.hue in data.columns else None
    fig, ax = plt.subplots(figsize=(7, 4.2), dpi=120)

    if spec.kind == "line":
        for name, group in (data.groupby(hue, sort=True) if hue else [("all", data)]):
            xs, means, los, his = [], [], [], []
            for x, sub in group.groupby(spec.x, sort=True):
                lo, hi = cluster_bootstrap_ci(sub[spec.y], sub["instance_id"], n_boot=n_boot)
                xs.append(x)
                means.append(sub[spec.y].mean())
                los.append(lo)
                his.append(hi)
            ax.plot(xs, means, marker="o", label=str(name))
            ax.fill_between(xs, los, his, alpha=0.18)
    elif spec.kind == "box":
        groups = [(str(k), g[spec.y].to_numpy()) for k, g in data.groupby(spec.x, sort=True)]
        ax.boxplot([g for _, g in groups], tick_labels=[k for k, _ in groups], showmeans=True)
        ax.tick_params(axis="x", rotation=30)
    else:  # bar
        names, means, errs = [], [], []
        for name, group in data.groupby(hue or spec.x, sort=True):
            lo, hi = cluster_bootstrap_ci(group[spec.y], group["instance_id"], n_boot=n_boot)
            mean = group[spec.y].mean()
            names.append(str(name))
            means.append(mean)
            errs.append([[mean - lo], [hi - mean]])
        ax.bar(names, means, yerr=np.hstack(errs) if errs else None, capsize=4)
        ax.tick_params(axis="x", rotation=30)

    xs = pd.to_numeric(data[spec.x], errors="coerce").dropna()
    if spec.kind == "line" and len(xs) and np.allclose(xs % 1, 0):  # discrete axis (p, n)
        from matplotlib.ticker import MaxNLocator  # noqa: PLC0415

        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    ax.set_xlabel(LABELS.get(spec.x, spec.x))
    ax.set_ylabel(LABELS.get(spec.y, spec.y))
    if spec.logy:
        ax.set_yscale("log")
    ax.set_title(spec.title or f"{LABELS.get(spec.y, spec.y)} vs {LABELS.get(spec.x, spec.x)}")
    ax.grid(alpha=0.3)
    if spec.kind == "line" and hue:
        ax.legend(fontsize=8, loc="best")
    fig.tight_layout()
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for ext in ("png", "svg"):
        path = out_dir / f"{spec.name}.{ext}"
        fig.savefig(path)
        paths.append(path)
    plt.close(fig)
    return paths


def _table(df: pd.DataFrame, columns: list[str]) -> str:
    cols = [c for c in columns if c in df.columns]
    if not cols or df.empty:
        return "_no data_"

    def fmt(v: Any) -> str:
        if isinstance(v, float):
            return "" if np.isnan(v) else f"{v:.4g}"
        return str(v)

    lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
    lines += [
        "| " + " | ".join(fmt(v) for v in row) + " |" for row in df[cols].itertuples(index=False)
    ]
    return "\n".join(lines)


def write_report(
    path: Path,
    config: ExperimentConfig,
    manifest: dict[str, Any],
    df: pd.DataFrame,
    summary: pd.DataFrame,
    figures: list[Path],
) -> Path:
    group_cols = [c for c in config.report.group_by if c in summary.columns]
    metric_cols = []
    for m in (
        "approx_ratio",
        "is_optimal",
        "success_probability",
        "feasibility_rate",
        "wall_time_s",
    ):
        if f"{m}_mean" in summary.columns:
            metric_cols += [f"{m}_mean", f"{m}_ci_low", f"{m}_ci_high"]
    failed = df[df["status"] != "ok"] if not df.empty else df
    versions = manifest.get("library_versions", {})
    lines = [
        f"# Benchmark report: {config.name}",
        "",
        config.description or "",
        "",
        f"- config hash: `{manifest.get('config_hash')}`",
        f"- git commit: `{manifest.get('git_commit')}`",
        f"- runs: {len(df)} ({int((df['status'] == 'ok').sum()) if not df.empty else 0} ok, "
        f"{len(failed)} failed), instances: {df['instance_id'].nunique() if not df.empty else 0}",
        "- libraries: " + ", ".join(f"{k} {v}" for k, v in versions.items() if v),
        "",
        "Confidence intervals: 95 %, cluster bootstrap over instances.",
        "",
        "## Summary",
        "",
        _table(summary, [*group_cols, "n_instances", "n_ok", *metric_cols]),
        "",
    ]
    if figures:
        lines += ["## Figures", ""]
        lines += [f"![{p.stem}](figures/{p.name})" for p in figures if p.suffix == ".png"]
        lines.append("")
    if not failed.empty:
        lines += [
            "## Failed runs",
            "",
            _table(failed, ["solver_label", "instance_id", "seed", "status", "error"]),
            "",
        ]
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_summary_json(path: Path, summary: pd.DataFrame) -> Path:
    path.write_text(
        json.dumps(json.loads(summary.to_json(orient="records")), indent=1) + "\n", encoding="utf-8"
    )
    return path


def report_store(
    store: Any,
    config: ExperimentConfig,
    *,
    figures: bool = True,
    group_by: list[str] | None = None,
) -> dict[str, Any] | None:
    """Summary CSV/JSON, figures and report.md for a results directory (None if no runs)."""
    from core.benchmark.aggregate import records_frame, summarize  # noqa: PLC0415

    records = store.records()
    if not records:
        return None
    df = records_frame(records)
    summary = summarize(
        df,
        group_by or config.report.group_by,
        config.report.metrics,
        n_boot=config.report.bootstrap_samples,
    )
    export(summary, store.dir / "summary.csv", "csv")
    write_summary_json(store.dir / "summary.json", summary)
    paths: list[Path] = []
    if figures:
        for spec in config.report.figures or default_figures(df):
            paths += render_figure(df, spec, store.figures_dir)
    report = write_report(
        store.dir / "report.md", config, store.manifest() or {}, df, summary, paths
    )
    return {
        "summary": store.dir / "summary.csv",
        "n_groups": len(summary),
        "figures": [p for p in paths if p.suffix == ".png"],
        "report": report,
    }
