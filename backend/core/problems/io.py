"""Instance persistence: one JSON file per problem, named by its content id."""

from __future__ import annotations

import json
from pathlib import Path

from core.problems.base import GraphProblem, problem_from_dict


def save_instance(problem: GraphProblem, directory: str | Path) -> Path:
    """Write ``<directory>/<id>.json`` (idempotent: same content → same file)."""
    out = Path(directory)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{problem.id}.json"
    path.write_text(json.dumps(problem.to_dict(), indent=1, default=str) + "\n", encoding="utf-8")
    return path


def load_instance(path: str | Path) -> GraphProblem:
    """Load and re-validate an instance (the stored id must match the content)."""
    return problem_from_dict(json.loads(Path(path).read_text(encoding="utf-8")))


def list_instances(directory: str | Path) -> list[Path]:
    d = Path(directory)
    return sorted(d.glob("inst_*.json")) if d.is_dir() else []
