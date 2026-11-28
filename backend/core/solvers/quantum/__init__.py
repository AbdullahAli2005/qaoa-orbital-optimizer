"""Quantum solvers (QAOA variants). Importing this package registers them.

Qiskit, Aer and IBM Runtime are imported lazily (only when a circuit is built or run), so
importing the solver registry stays fast.
"""

from core.solvers.quantum.cvar_qaoa import CVaRQAOASolver
from core.solvers.quantum.qaoa import QAOAConfig, QAOASolver, QAOASolverBase
from core.solvers.quantum.warm_start import WarmStartQAOASolver

__all__ = ["CVaRQAOASolver", "QAOAConfig", "QAOASolver", "QAOASolverBase", "WarmStartQAOASolver"]
