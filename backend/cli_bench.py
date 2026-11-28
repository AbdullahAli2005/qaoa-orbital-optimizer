"""``python -m cli bench ...`` — run, report and export benchmark experiments (K-07).

Examples::

    python -m cli bench run --config ../configs/experiments/smoke.yaml
    python -m cli bench run --config ../configs/experiments/p1_depth_sweep.yaml --workers 8
    python -m cli bench status ../results/p1_depth_sweep-1a2b3c4d
    python -m cli bench report ../results/p1_depth_sweep-1a2b3c4d
    python -m cli bench export ../results/p1_depth_sweep-1a2b3c4d --format csv --out runs.csv
    python -m cli bench list
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from app.config import REPO_ROOT, Settings
from core.benchmark import BenchmarkStore, RunRecord, load_config, plan, run_benchmark
from core.benchmark.config import ExperimentConfig

DEFAULT_RESULTS = REPO_ROOT / "results"


def _store(ref: str, results_root: Path) -> tuple[BenchmarkStore, ExperimentConfig]:
    """A results directory, or a config file whose results directory to use."""
    path = Path(ref)
    if path.is_file() and path.suffix in (".yaml", ".yml"):
        config, _ = load_config(path)
        store = BenchmarkStore.for_config(config, results_root)
    else:
        store = BenchmarkStore(path if path.is_dir() else results_root / ref)
        if not (store.dir / "config.yaml").is_file():
            raise SystemExit(f"error: {store.dir} is not a benchmark results directory")
        config, _ = load_config(store.dir / "config.yaml")
    if not store.dir.is_dir():
        raise SystemExit(f"error: no results yet for {ref} (expected {store.dir})")
    return store, config


def _progress(done: int, total: int, rec: RunRecord) -> None:
    ratio = rec.metrics.get("approx_ratio")
    detail = f"ratio={ratio:.4f}" if isinstance(ratio, float) else (rec.error or "")[:60]
    print(
        f"[{done:>4}/{total}] {rec.status:7s} {rec.solver_label:24s} "
        f"n={rec.instance.get('n_qubits', '?'):>2} seed={rec.seed} {detail}",
        flush=True,
    )


def _run(args: argparse.Namespace, settings: Settings) -> int:
    config, text = load_config(args.config)
    if args.dry_run:
        from core.benchmark.instances import build_instances  # noqa: PLC0415

        instances, warnings = build_instances(
            config, base_dir=REPO_ROOT, default_snapshots=settings.snapshots_dir
        )
        tasks, skipped = plan(config, instances)
        print(
            f"{config.name}: {len(instances)} instances, {len(config.variants())} solver "
            f"variants, {len(tasks)} runs (config hash {config.config_hash()[:8]})"
        )
        for w in warnings + skipped:
            print(f"  note: {w}")
        return 0
    result = run_benchmark(
        config,
        text,
        results_root=args.results_dir,
        base_dir=REPO_ROOT,
        default_snapshots=settings.snapshots_dir,
        workers=args.workers,
        retry_failed=args.retry_failed,
        limit=args.limit,
        only_labels=args.only,
        progress=None if args.quiet else _progress,
    )
    print(
        f"{config.name}: {result.n_instances} instances, {result.n_tasks} runs planned, "
        f"{result.n_skipped_existing} already done, {result.n_executed} executed "
        f"({result.n_ok} ok, {result.n_failed} failed)"
        + (" — INTERRUPTED (resume by re-running)" if result.interrupted else "")
    )
    for note in result.warnings + result.skipped[:10]:
        print(f"  note: {note}")
    print(f"results: {result.store.dir}")
    if args.report and not result.interrupted:
        return _report_store(result.store, config, figures=True)
    return 130 if result.interrupted else 0


def _report_store(
    store: BenchmarkStore,
    config: ExperimentConfig,
    *,
    figures: bool,
    group_by: list[str] | None = None,
) -> int:
    from core.benchmark.aggregate import records_frame, summarize  # noqa: PLC0415
    from core.benchmark.reporting import (  # noqa: PLC0415
        default_figures,
        export,
        render_figure,
        write_report,
        write_summary_json,
    )

    records = store.records()
    if not records:
        print("no runs recorded yet")
        return 1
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
    print(f"summary: {store.dir / 'summary.csv'} ({len(summary)} groups)")
    print(f"figures: {len([p for p in paths if p.suffix == '.png'])} in {store.figures_dir}")
    print(f"report:  {report}")
    return 0


def _report(args: argparse.Namespace) -> int:
    store, config = _store(args.target, args.results_dir)
    return _report_store(store, config, figures=not args.no_figures, group_by=args.group_by)


def _export(args: argparse.Namespace) -> int:
    from core.benchmark.aggregate import records_frame  # noqa: PLC0415
    from core.benchmark.reporting import export  # noqa: PLC0415

    store, _ = _store(args.target, args.results_dir)
    records = store.records()
    if args.raw:
        out = args.out or store.dir / "runs_export.json"
        out.write_text(
            json.dumps([r.model_dump(mode="json") for r in records], indent=1) + "\n",
            encoding="utf-8",
        )
    else:
        out = args.out or store.dir / f"runs.{args.format}"
        export(records_frame(records), out, args.format)
    print(f"wrote {out} ({len(records)} runs)")
    return 0


def _status(args: argparse.Namespace) -> int:
    store, config = _store(args.target, args.results_dir)
    manifest = store.manifest() or {}
    records = store.records()
    by_status: dict[str, int] = {}
    for r in records:
        by_status[r.status] = by_status.get(r.status, 0) + 1
    print(
        f"{config.name} ({store.dir.name}): status {manifest.get('status')}, "
        f"{manifest.get('n_instances')} instances, {manifest.get('n_tasks')} runs planned"
    )
    print(
        f"recorded: {len(records)} " + ", ".join(f"{k}={v}" for k, v in sorted(by_status.items()))
    )
    print(f"updated: {manifest.get('updated_at')}  git: {manifest.get('git_commit')}")
    return 0


def _list(args: argparse.Namespace) -> int:
    root: Path = args.results_dir
    dirs = sorted(p for p in root.glob("*/manifest.json")) if root.is_dir() else []
    for m in dirs:
        data = json.loads(m.read_text(encoding="utf-8"))
        print(
            f"{m.parent.name:40s} {data.get('status', '?'):11s} runs ok={data.get('n_ok', 0)} "
            f"failed={data.get('n_failed', 0)}  updated {str(data.get('updated_at'))[:19]}"
        )
    if not dirs:
        print(f"no benchmark results under {root}")
    return 0


def add_parser(sub: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    bench = sub.add_parser("bench", help="benchmark experiments (run, report, export)")
    cmds = bench.add_subparsers(dest="bench_command", required=True)

    def results(p: argparse.ArgumentParser) -> None:
        p.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)

    run = cmds.add_parser("run", help="run (or resume) an experiment")
    run.add_argument("--config", type=Path, required=True)
    run.add_argument("--workers", type=int, help="override options.workers (0 = in-process)")
    run.add_argument("--retry-failed", action="store_true")
    run.add_argument("--limit", type=int, help="run at most this many pending runs")
    run.add_argument("--only", nargs="+", metavar="LABEL", help="run only these solver labels")
    run.add_argument("--dry-run", action="store_true", help="only plan and count runs")
    run.add_argument("--report", action="store_true", help="write the report when done")
    run.add_argument("--quiet", action="store_true")
    results(run)

    rep = cmds.add_parser("report", help="aggregate runs, write summary, figures, report.md")
    rep.add_argument("target", help="results directory, its name, or the experiment YAML")
    rep.add_argument("--group-by", nargs="+")
    rep.add_argument("--no-figures", action="store_true")
    results(rep)

    exp = cmds.add_parser("export", help="export runs as CSV/JSON")
    exp.add_argument("target")
    exp.add_argument("--format", choices=["csv", "json"], default="csv")
    exp.add_argument("--raw", action="store_true", help="full records incl. solver results")
    exp.add_argument("--out", type=Path)
    results(exp)

    st = cmds.add_parser("status", help="progress of a run directory")
    st.add_argument("target")
    results(st)

    ls = cmds.add_parser("list", help="list benchmark result directories")
    results(ls)


def run(args: argparse.Namespace, settings: Settings) -> int:
    handlers = {"report": _report, "export": _export, "status": _status, "list": _list}
    if args.bench_command == "run":
        return _run(args, settings)
    try:
        return handlers[args.bench_command](args)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
