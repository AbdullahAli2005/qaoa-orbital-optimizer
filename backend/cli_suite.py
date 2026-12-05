"""``python -m cli bench library|suite ...`` — instance library and the Phase 9 suite.

Examples::

    python -m cli bench library build configs/library.yaml      # X-01 (data/library/v1)
    python -m cli bench library show
    python -m cli bench suite plan --profile full               # runs + CPU-hour estimate
    python -m cli bench suite run --profile quick --workers 4   # E1-E8 (resumable)
    python -m cli bench suite run --profile full --only E1 E5
    python -m cli bench suite findings --profile quick          # docs/findings/quick/
    python -m cli bench suite notebook --profile quick          # notebooks/findings.ipynb
    python -m cli bench suite hardware --device ibm_brisbane    # E7 on real hardware
    python -m cli bench suite seed-demo --profile quick         # demo DB from results
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from app.config import REPO_ROOT, Settings

DEFAULT_LIBRARY = REPO_ROOT / "data" / "library" / "v1"
DEFAULT_RESULTS = REPO_ROOT / "results"


def _say(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _library(args: argparse.Namespace, settings: Settings) -> int:
    from core.benchmark.library import build_library, load_library_config  # noqa: PLC0415

    if args.library_command == "build":
        config = load_library_config(args.config)
        out = args.out or REPO_ROOT / "data" / "library" / config.name
        _say(f"building library {config.name} -> {out}")
        manifest = build_library(
            config, out, base_dir=REPO_ROOT, default_snapshots=settings.snapshots_dir
        )
        print(f"{manifest['n_instances']} instances in {len(manifest['groups'])} groups")
        for group, count in manifest["groups_short_of_target"].items():
            print(f"  below target ({config.per_group}): {group} = {count}")
        return 0
    path = args.path / "manifest.json"
    if not path.is_file():
        print(f"error: no library at {args.path}; build it first", file=sys.stderr)
        return 1
    manifest = json.loads(path.read_text(encoding="utf-8"))
    print(f"{manifest['name']} ({manifest['config_hash']}), {manifest['n_instances']} instances")
    for group, count in manifest["groups"].items():
        print(f"  {group:48s} {count}")
    return 0


def _suite(args: argparse.Namespace, settings: Settings) -> int:
    from core.benchmark import suite  # noqa: PLC0415

    cmd = args.suite_command
    if cmd == "plan":
        rows = suite.plan_suite(
            args.profile, repo=REPO_ROOT, default_snapshots=settings.snapshots_dir, only=args.only
        )
        print(f"{'id':5} {'instances':>9} {'runs':>7} {'CPU-h':>8}  solvers")
        for r in rows:
            solvers = ", ".join(f"{k}:{v}" for k, v in r["by_solver"].items())
            print(
                f"{r['id']:5} {r['instances']:>9} {r['runs']:>7} {r['cpu_hours']:>8.2f}  {solvers}"
            )
        total = sum(r["cpu_hours"] for r in rows)
        print(
            f"total: {sum(r['runs'] for r in rows)} runs, ~{total:.1f} CPU-hours (rough estimate)"
        )
        return 0
    if cmd == "run":
        if not (args.library / "index.json").is_file():
            print("error: instance library missing — run `make library` first", file=sys.stderr)
            return 1
        result = suite.run_suite(
            args.profile,
            repo=REPO_ROOT,
            results_root=args.results_dir,
            default_snapshots=settings.snapshots_dir,
            library_dir=args.library,
            only=args.only,
            workers=args.workers,
            progress=_say,
        )
        print(f"suite index: {result.index_path}")
        interrupted = [k for k, v in result.experiments.items() if v.get("status") == "interrupted"]
        return 130 if interrupted else 0
    if cmd == "findings":
        from core.benchmark.findings import generate_findings  # noqa: PLC0415

        out = args.out or REPO_ROOT / "docs" / "findings" / args.profile
        path = generate_findings(args.results_dir, args.profile, out, library_dir=args.library)
        print(f"findings: {path}")
        return 0
    if cmd == "notebook":
        from core.benchmark.notebook import write_notebook  # noqa: PLC0415

        path = write_notebook(
            args.out or REPO_ROOT / "notebooks" / "findings.ipynb",
            profile=args.profile,
            execute=not args.no_execute,
        )
        print(f"notebook: {path}")
        return 0
    if cmd == "seed-demo":
        from app.services.context import build_context  # noqa: PLC0415

        index_path = suite.suite_dir(args.results_dir, args.profile) / "suite.json"
        if not index_path.is_file():
            print(f"error: no suite results at {index_path}", file=sys.stderr)
            return 1
        index = json.loads(index_path.read_text(encoding="utf-8"))
        ctx = build_context(settings)
        try:
            for exp_id, rec in index.get("experiments", {}).items():
                if rec.get("kind") != "benchmark":
                    continue
                row = ctx.benchmarks.import_store(
                    suite.resolve_result_dir(args.results_dir, rec["dir"])
                )
                _say(f"{exp_id}: {row.name} -> {row.id} ({row.n_completed} runs)")
        finally:
            ctx.close()
        print(f"database: {settings.database_url}")
        return 0
    if cmd == "hardware":
        from app.services.solver_factory import make_solver  # noqa: PLC0415

        out_dir = args.results_dir / f"suite-{args.profile}" / "e7"
        paths = suite.run_hardware_check(
            args.profile,
            out_dir,
            library_dir=args.library,
            real_device=args.device,
            device_solver=lambda name, cfg: make_solver(name, cfg, settings),
            progress=_say,
        )
        print(f"{len(paths)} reports in {out_dir}")
        return 0
    raise AssertionError(cmd)


def add_parsers(cmds: argparse._SubParsersAction[argparse.ArgumentParser]) -> None:
    lib = cmds.add_parser("library", help="build or inspect the instance library (X-01)")
    lib_cmds = lib.add_subparsers(dest="library_command", required=True)
    build = lib_cmds.add_parser("build", help="generate the library from a YAML spec")
    build.add_argument(
        "config", type=Path, nargs="?", default=REPO_ROOT / "configs" / "library.yaml"
    )
    build.add_argument("--out", type=Path, help="default: data/library/<name>")
    show = lib_cmds.add_parser("show", help="print the library manifest")
    show.add_argument("--path", type=Path, default=DEFAULT_LIBRARY)

    st = cmds.add_parser("suite", help="the E1-E8 experiment suite (plan, run, findings)")
    st_cmds = st.add_subparsers(dest="suite_command", required=True)

    def common(p: argparse.ArgumentParser, *, only: bool = True) -> None:
        p.add_argument("--profile", choices=["quick", "full"], default="quick")
        p.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS)
        p.add_argument("--library", type=Path, default=DEFAULT_LIBRARY)
        if only:
            p.add_argument("--only", nargs="+", metavar="ID", help="experiment ids, e.g. E1 E5")

    common(st_cmds.add_parser("plan", help="count runs and estimate CPU time"))
    run = st_cmds.add_parser("run", help="run the suite (resumes finished runs)")
    common(run)
    run.add_argument("--workers", type=int, help="override options.workers")
    fnd = st_cmds.add_parser("findings", help="write findings.md, findings.json and figures")
    common(fnd, only=False)
    fnd.add_argument("--out", type=Path, help="default: docs/findings/<profile>")
    nb = st_cmds.add_parser("notebook", help="write (and execute) notebooks/findings.ipynb")
    common(nb, only=False)
    nb.add_argument("--out", type=Path)
    nb.add_argument("--no-execute", action="store_true")
    seed = st_cmds.add_parser(
        "seed-demo", help="import suite results into the database (read-only demo, R-04)"
    )
    common(seed, only=False)
    hw = st_cmds.add_parser("hardware", help="E7 on a real IBM device (needs IBM_QUANTUM_TOKEN)")
    common(hw, only=False)
    hw.add_argument("--device", required=True, help="e.g. ibm_brisbane")


def run(args: argparse.Namespace, settings: Settings) -> int:
    if args.bench_command == "library":
        return _library(args, settings)
    return _suite(args, settings)
