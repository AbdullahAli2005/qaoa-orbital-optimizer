"""Classical solvers (exact and heuristic). Importing this package registers them."""

from core.solvers.classical.annealing import SimulatedAnnealingSolver
from core.solvers.classical.brute_force import BruteForceSolver
from core.solvers.classical.cpsat import CpSatSolver
from core.solvers.classical.greedy import GreedySolver
from core.solvers.classical.gurobi import GurobiSolver
from core.solvers.classical.pulp_cbc import PulpCbcSolver

__all__ = [
    "BruteForceSolver",
    "CpSatSolver",
    "GreedySolver",
    "GurobiSolver",
    "PulpCbcSolver",
    "SimulatedAnnealingSolver",
]
