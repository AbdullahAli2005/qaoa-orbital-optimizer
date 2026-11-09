"""Maneuver cost model ``mass_altitude_v1`` (P-03) — illustrative, documented assumptions.

TLE catalogs carry neither mass nor propellant state nor maneuverability, so the model
uses transparent proxies:

``cost = class_weight × (n / n_ref) × fuel_factor``

- **class_weight** (mass/operational proxy from the object name): space stations are the
  most expensive to move (large mass, crew, microgravity science), visiting crew/cargo
  vehicles next, generic payloads in the middle, and mass-produced constellation smallsats
  (electric propulsion, automated avoidance) the cheapest.
- **n / n_ref** (altitude proxy): the Δv for a given along-track miss-distance change over a
  fixed lead time scales with the mean motion ``n``, so lower orbits cost slightly more.
  ``n_ref`` = 15.2 rev/day (~500 km).
- **fuel_factor**: unknown per-satellite propellant reserves, simulated as a seeded
  ``1 ± jitter`` factor derived from the NORAD id (stable across instances).

**Maneuverability:** only payloads are maneuverable. Debris, rocket bodies and unknown
objects are not (``cost = ∞``); the P1 builder forces their conjunction partners to move.
Explicit overrides are supported for payloads known to lack propulsion.
"""

from __future__ import annotations

import math
import re
from typing import Literal

import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.ingestion.catalog import CatalogObject, ObjectType
from core.utils.seeding import derive_seed

MassClass = Literal["station", "visiting_vehicle", "constellation", "payload", "inert"]

_STATION = re.compile(r"\b(ISS|ZARYA|ZVEZDA|NAUKA|POISK|CSS|TIANHE|WENTIAN|MENGTIAN|TIANGONG)\b")
_VISITING = re.compile(
    r"\b(SOYUZ|PROGRESS|DRAGON|CYGNUS|SHENZHOU|TIANZHOU|STARLINER|HTV|DREAM CHASER)"
)
_CONSTELLATION = re.compile(r"^(STARLINK|ONEWEB|KUIPER|QIANFAN|GUOWANG|LYNK|IRIDIUM)\b")


class NodeCost(BaseModel):
    model_config = ConfigDict(frozen=True)

    norad_id: int
    mass_class: MassClass
    maneuverable: bool
    class_weight: float
    altitude_factor: float
    fuel_factor: float
    cost: float  # math.inf when not maneuverable


class CostModel(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: Literal["mass_altitude_v1"] = "mass_altitude_v1"
    class_weights: dict[str, float] = Field(
        default_factory=lambda: {
            "station": 20.0,
            "visiting_vehicle": 8.0,
            "payload": 3.0,
            "constellation": 1.0,
        }
    )
    reference_mean_motion: float = Field(default=15.2, gt=0)
    fuel_jitter: float = Field(default=0.2, ge=0, lt=1)
    seed: int = 0
    non_maneuverable_ids: frozenset[int] = frozenset()

    def mass_class(self, obj: CatalogObject) -> MassClass:
        if obj.object_type is not ObjectType.PAYLOAD or obj.norad_id in self.non_maneuverable_ids:
            return "inert"
        name = obj.name.upper()
        if _STATION.search(name):
            return "station"
        if _VISITING.search(name):
            return "visiting_vehicle"
        if _CONSTELLATION.search(name):
            return "constellation"
        return "payload"

    def fuel_factor(self, norad_id: int) -> float:
        if self.fuel_jitter == 0:
            return 1.0
        rng = np.random.default_rng(derive_seed(self.seed, "fuel", norad_id))
        return float(1.0 + self.fuel_jitter * rng.uniform(-1.0, 1.0))

    def evaluate(self, obj: CatalogObject) -> NodeCost:
        cls = self.mass_class(obj)
        altitude = obj.tle.mean_motion_rev_per_day / self.reference_mean_motion
        if cls == "inert":
            return NodeCost(
                norad_id=obj.norad_id,
                mass_class=cls,
                maneuverable=False,
                class_weight=math.inf,
                altitude_factor=altitude,
                fuel_factor=1.0,
                cost=math.inf,
            )
        weight = self.class_weights[cls]
        fuel = self.fuel_factor(obj.norad_id)
        return NodeCost(
            norad_id=obj.norad_id,
            mass_class=cls,
            maneuverable=True,
            class_weight=weight,
            altitude_factor=altitude,
            fuel_factor=fuel,
            cost=round(weight * altitude * fuel, 6),
        )
