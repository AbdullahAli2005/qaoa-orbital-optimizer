"""Problem formulations: P1 (vertex cover), P2 (independent set), synthetic controls, QUBO."""

from core.problems.base import (
    Evaluation,
    GraphProblem,
    MaxIndependentSetProblem,
    ProblemBuildError,
    VertexCoverProblem,
    problem_from_dict,
)
from core.problems.collision_avoidance import P1Config, build_collision_avoidance, full_assignment
from core.problems.cost_model import CostModel
from core.problems.docking import (
    P2Config,
    SlotAvailability,
    build_docking_schedule,
    generate_candidates,
    schedule,
)
from core.problems.io import list_instances, load_instance, save_instance
from core.problems.penalty import PenaltyReport, select_penalty, validate_penalty, with_penalty
from core.problems.qubo import Ising, Qubo
from core.problems.scenarios import DockingConfig, Vehicle, generate_vehicles, load_docking_config
from core.problems.subgraph import select_nodes
from core.problems.synthetic import synthetic_problem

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
