"""Warm-start QAOA solver (Q-06). The method is described in :mod:`.relaxation`."""

from __future__ import annotations

from pydantic import Field

from core.solvers.base import register
from core.solvers.quantum.qaoa import QAOAConfig, QAOASolverBase
from core.solvers.quantum.relaxation import lp_relaxation, warm_start_angles

__all__ = ["WarmStartConfig", "WarmStartQAOASolver", "lp_relaxation", "warm_start_angles"]


class WarmStartConfig(QAOAConfig):
    warm_start: bool = True
    epsilon: float = Field(default=0.25, gt=0, lt=0.5)


@register
class WarmStartQAOASolver(QAOASolverBase):
    name = "warm_start_qaoa"
    description = "Warm-start QAOA: LP-relaxation initial state and matching mixer."
    Config = WarmStartConfig
