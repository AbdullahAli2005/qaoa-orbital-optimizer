"""Problem formulations: P1 (vertex cover), P2 (independent set), synthetic controls, QUBO.

Exports are resolved lazily (PEP 562): importing ``core.problems.base`` (as every solver
does) no longer drags in the orbital engine needed only by the P1/P2 builders.
"""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any

_EXPORTS: dict[str, str] = {
    "CostModel": "core.problems.cost_model",
    "DockingConfig": "core.problems.scenarios",
    "Evaluation": "core.problems.base",
    "GraphProblem": "core.problems.base",
    "Ising": "core.problems.qubo",
    "MaxIndependentSetProblem": "core.problems.base",
    "P1Config": "core.problems.collision_avoidance",
    "P2Config": "core.problems.docking",
    "PenaltyReport": "core.problems.penalty",
    "ProblemBuildError": "core.problems.base",
    "Qubo": "core.problems.qubo",
    "SlotAvailability": "core.problems.docking",
    "Vehicle": "core.problems.scenarios",
    "VertexCoverProblem": "core.problems.base",
    "build_collision_avoidance": "core.problems.collision_avoidance",
    "build_docking_schedule": "core.problems.docking",
    "full_assignment": "core.problems.collision_avoidance",
    "generate_candidates": "core.problems.docking",
    "generate_vehicles": "core.problems.scenarios",
    "list_instances": "core.problems.io",
    "load_docking_config": "core.problems.scenarios",
    "load_instance": "core.problems.io",
    "problem_from_dict": "core.problems.base",
    "save_instance": "core.problems.io",
    "schedule": "core.problems.docking",
    "select_nodes": "core.problems.subgraph",
    "select_penalty": "core.problems.penalty",
    "synthetic_problem": "core.problems.synthetic",
    "validate_penalty": "core.problems.penalty",
    "with_penalty": "core.problems.penalty",
}

if TYPE_CHECKING:
    from core.problems.base import (
        Evaluation,
        GraphProblem,
        MaxIndependentSetProblem,
        ProblemBuildError,
        VertexCoverProblem,
        problem_from_dict,
    )
    from core.problems.collision_avoidance import (
        P1Config,
        build_collision_avoidance,
        full_assignment,
    )
    from core.problems.cost_model import (
        CostModel,
    )
    from core.problems.docking import (
        P2Config,
        SlotAvailability,
        build_docking_schedule,
        generate_candidates,
        schedule,
    )
    from core.problems.io import (
        list_instances,
        load_instance,
        save_instance,
    )
    from core.problems.penalty import (
        PenaltyReport,
        select_penalty,
        validate_penalty,
        with_penalty,
    )
    from core.problems.qubo import (
        Ising,
        Qubo,
    )
    from core.problems.scenarios import (
        DockingConfig,
        Vehicle,
        generate_vehicles,
        load_docking_config,
    )
    from core.problems.subgraph import (
        select_nodes,
    )
    from core.problems.synthetic import (
        synthetic_problem,
    )


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(importlib.import_module(module), name)
    globals()[name] = value
    return value


__all__ = [
    "CostModel",
    "DockingConfig",
    "Evaluation",
    "GraphProblem",
    "Ising",
    "MaxIndependentSetProblem",
    "P1Config",
    "P2Config",
    "PenaltyReport",
    "ProblemBuildError",
    "Qubo",
    "SlotAvailability",
    "Vehicle",
    "VertexCoverProblem",
    "build_collision_avoidance",
    "build_docking_schedule",
    "full_assignment",
    "generate_candidates",
    "generate_vehicles",
    "list_instances",
    "load_docking_config",
    "load_instance",
    "problem_from_dict",
    "save_instance",
    "schedule",
    "select_nodes",
    "select_penalty",
    "synthetic_problem",
    "validate_penalty",
    "with_penalty",
]
