"""CVaR-QAOA (Q-05; Barkoutsos et al., Quantum 4, 256, 2020).

Instead of the mean energy, the optimizer minimizes the conditional value at risk: the mean
energy of the best ``alpha`` fraction of the distribution (exact on statevectors, from the
sampled shots otherwise). Rewarding the low-energy tail rather than the average typically
concentrates probability on good solutions faster. ``alpha = 1`` is vanilla QAOA.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from core.solvers.base import register
from core.solvers.quantum.qaoa import QAOAConfig, QAOASolverBase


class CVaRConfig(QAOAConfig):
    objective: Literal["expectation", "cvar"] = "cvar"
    alpha: float = Field(default=0.25, gt=0, le=1, description="CVaR tail fraction")


@register
class CVaRQAOASolver(QAOASolverBase):
    name = "cvar_qaoa"
    description = "CVaR-QAOA: optimizes the mean of the best alpha-fraction of outcomes."
    Config = CVaRConfig
