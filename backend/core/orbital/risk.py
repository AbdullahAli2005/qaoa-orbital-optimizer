"""Event risk proxy (O-07) — a documented simplification, not operational Pc.

Real conjunction assessment uses CDM covariances. TLEs carry no covariance, so we assume:

- each object's position uncertainty is **isotropic Gaussian** with standard deviation
  ``σ = σ₀ + growth · |age|`` where *age* is the time between the element-set epoch and
  the TCA (TLE accuracy is ~1 km at epoch and degrades by roughly 1-3 km/day in LEO);
- the combined uncertainty is ``σ_c = √(σ₁² + σ₂²)``;
- the objects are spheres with a combined **hard-body radius** ``HBR`` (default 20 m).

At TCA the miss vector lies in the encounter plane (it is ⟂ to the relative velocity), so
for an isotropic covariance the 2-D probability of collision is exactly the probability that
a 2-D Gaussian offset by the miss distance ``d`` falls inside a disk of radius ``HBR``:

    Pc = P(|X| ≤ HBR),  X ~ N(d, σ_c² I₂)  =  ncx2.cdf((HBR/σ_c)², df=2, nc=(d/σ_c)²)

``risk_score`` maps ``log10(Pc)`` from [-10, -3] onto [0, 1] for use as a graph edge
weight; ``risk_level`` uses the common 1e-4 (maneuver) and 1e-6 (watch) thresholds.
"""

from __future__ import annotations

import math
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field
from scipy.stats import ncx2

RiskLevel = Literal["high", "medium", "low"]
PC_FLOOR = 1e-30


class RiskModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    hard_body_radius_km: float = Field(default=0.020, gt=0)
    sigma0_km: float = Field(default=1.0, gt=0)
    sigma_growth_km_per_day: float = Field(default=1.0, ge=0)
    high_pc: float = 1e-4
    medium_pc: float = 1e-6

    def sigma_km(self, age_days: float) -> float:
        return self.sigma0_km + self.sigma_growth_km_per_day * abs(age_days)

    def combined_sigma_km(self, age1_days: float, age2_days: float) -> float:
        return math.hypot(self.sigma_km(age1_days), self.sigma_km(age2_days))

    def probability(self, miss_km: float, sigma_km: float) -> float:
        """2-D isotropic probability of collision (see module docstring)."""
        if sigma_km <= 0:
            raise ValueError("sigma must be positive")
        value = float(
            ncx2.cdf((self.hard_body_radius_km / sigma_km) ** 2, df=2, nc=(miss_km / sigma_km) ** 2)
        )
        return max(value, 0.0)

    def score(self, pc: float) -> float:
        """``log10(Pc)`` in [-10, -3] → [0, 1]."""
        return min(1.0, max(0.0, (math.log10(max(pc, PC_FLOOR)) + 10.0) / 7.0))

    def level(self, pc: float) -> RiskLevel:
        if pc >= self.high_pc:
            return "high"
        if pc >= self.medium_pc:
            return "medium"
        return "low"

    def assess(
        self, miss_km: float, age1_days: float, age2_days: float
    ) -> tuple[float, float, float, RiskLevel]:
        """``(sigma_c, pc, score, level)`` for one event."""
        sigma = self.combined_sigma_km(age1_days, age2_days)
        pc = self.probability(miss_km, sigma)
        return sigma, pc, self.score(pc), self.level(pc)
