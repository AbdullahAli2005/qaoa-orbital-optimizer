"""IBM hardware run and dry run for experiment E7 (Q-12).

Optimizes QAOA angles on the exact simulator, then samples the *same* optimized circuit on:

1. the ideal statevector distribution (reference),
2. an Aer simulation of the device (its calibrated noise model + coupling map),
3. the device itself through Qiskit Runtime ``SamplerV2`` — or, by default, the device's
   local fake twin through the identical code path (a dry run: no account, no network).

and reports success/feasible probabilities, the solution found, circuit resources and the
total-variation distance between the noisy-simulation and device distributions.

Run from ``backend/``::

    python scripts/ibm_run.py                          # dry run on fake_brisbane (offline)
    python scripts/ibm_run.py --device fake_torino --p 2 --shots 8000
    python scripts/ibm_run.py --real --device ibm_brisbane   # needs IBM_QUANTUM_TOKEN
    python scripts/ibm_run.py --instance <id-or-path> --out e7.json

Real runs consume IBM Quantum time: only the final sampling job is sent to the device.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from cli_solve import make_solver
from core.benchmark.hardware import hardware_check
from core.problems import GraphProblem, P1Config, build_collision_avoidance, load_instance


def default_instance() -> GraphProblem:
    """A 6-qubit P1 instance from the committed Starlink fixture (fits any IBM device)."""
    from core.ingestion import Catalog, SnapshotStore
    from core.orbital import ScreeningConfig, screen
    from tests import fixtures as fx

    catalog = Catalog.from_snapshot(SnapshotStore(fx.SNAPSHOTS_DIR), fx.STARLINK_SAMPLE)
    assert catalog.reference_epoch is not None
    screening = screen(
        catalog,
        ScreeningConfig(start=catalog.reference_epoch.replace(microsecond=0), duration_hours=24),
    )
    return build_collision_avoidance(
        screening, catalog, P1Config(target_qubits=6, extraction="dense")
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--instance", help="instance id or path (default: 6-qubit P1 fixture)")
    parser.add_argument("--device", default="fake_brisbane", help="IBM device or fake_* twin")
    parser.add_argument("--real", action="store_true", help="send the final job to IBM hardware")
    parser.add_argument("--p", type=int, default=2)
    parser.add_argument("--shots", type=int, default=4000)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args(argv)

    settings = get_settings()
    if args.instance:
        path = Path(args.instance)
        if not path.is_file():
            path = settings.instances_dir / f"{args.instance}.json"
        problem = load_instance(path)
    else:
        problem = default_instance()

    try:
        report = hardware_check(
            problem,
            device=args.device,
            real=args.real,
            p=args.p,
            shots=args.shots,
            seed=args.seed,
            device_solver=lambda name, cfg: make_solver(name, cfg, settings),
        )
    except ValueError as exc:
        parser.error(str(exc))
    text = json.dumps(report, indent=2, default=str)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")
        print(f"wrote {args.out}")
    else:
        print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
