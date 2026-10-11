"""Command-line entrypoint: ``python -m cli <command>`` (run from ``backend/``).

Phase 0 skeleton. ``bench run|report|export`` is implemented in K-07.
"""

from __future__ import annotations

import argparse
import json
import sys

from core.utils import library_versions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="qaoa-orbital")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("versions", help="print tracked library versions")

    bench = sub.add_parser("bench", help="benchmark runner (K-07)")
    bench.add_argument("action", choices=["run", "report", "export"])
    bench.add_argument("--config", required=True)

    args = parser.parse_args(argv)
    if args.command == "versions":
        print(json.dumps(library_versions(), indent=2))
        return 0
    print(f"'bench {args.action}' is not implemented yet (K-07)", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
