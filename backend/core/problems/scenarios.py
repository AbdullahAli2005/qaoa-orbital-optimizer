"""Seeded synthetic visiting-vehicle scenarios for P2 (P-06).

Real crew/cargo manifests are not open data, so vehicle arrivals are generated. Everything
produced here is labelled ``synthetic`` and fully determined by ``(config, n, seed)``.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import numpy as np
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

VehicleKind = Literal["crew", "cargo"]


class Port(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    corridor: str
    accepts: tuple[VehicleKind, ...]


class VehicleClassSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    share: float = Field(ge=0, le=1)
    priority: tuple[int, int]
    dwell_slots: tuple[int, int]
    window_slots: tuple[int, int]

    @model_validator(mode="after")
    def _ranges(self) -> VehicleClassSpec:
        for name in ("priority", "dwell_slots", "window_slots"):
            lo, hi = getattr(self, name)
            if lo < 1 or hi < lo:
                raise ValueError(f"{name} must be a range [lo, hi] with 1 <= lo <= hi")
        return self


class ArrivalConstraints(BaseModel):
    model_config = ConfigDict(frozen=True)

    # Rules apply to the first ``arrival_window_minutes`` of a slot (final approach and
    # capture), not the whole slot: a 90-min slot always contains some daylight.
    arrival_window_minutes: float = Field(default=15.0, gt=0)
    min_sunlit_fraction: float = Field(default=0.0, ge=0, le=1)
    require_ground_contact: bool = False


class StationRef(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str = "ISS"
    norad_id: int = 25544


class DockingConfig(BaseModel):
    """Contents of ``configs/docking_ports.yaml``."""

    model_config = ConfigDict(frozen=True)

    station: StationRef = Field(default_factory=StationRef)
    horizon_hours: float = Field(default=48, gt=0)
    slot_minutes: float = Field(default=90, gt=0)
    ports: tuple[Port, ...]
    port_turnaround_slots: int = Field(default=1, ge=0)
    corridor_separation_slots: int = Field(default=1, ge=0)
    arrival_constraints: ArrivalConstraints = Field(default_factory=ArrivalConstraints)
    earliness_bonus: float = Field(default=0.1, ge=0, le=1)
    vehicle_classes: dict[VehicleKind, VehicleClassSpec]

    @property
    def n_slots(self) -> int:
        return int(self.horizon_hours * 60 // self.slot_minutes)

    @model_validator(mode="after")
    def _check(self) -> DockingConfig:
        names = [p.name for p in self.ports]
        if len(set(names)) != len(names):
            raise ValueError("port names must be unique")
        if not self.vehicle_classes:
            raise ValueError("at least one vehicle class is required")
        if sum(c.share for c in self.vehicle_classes.values()) <= 0:
            raise ValueError("vehicle class shares must not all be zero")
        return self


def load_docking_config(path: str | Path) -> DockingConfig:
    return DockingConfig.model_validate(yaml.safe_load(Path(path).read_text(encoding="utf-8")))


class Vehicle(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str
    kind: VehicleKind
    priority: int
    dwell_slots: int
    earliest_slot: int
    latest_slot: int  # inclusive
    synthetic: bool = True


def generate_vehicles(config: DockingConfig, n_vehicles: int, seed: int) -> list[Vehicle]:
    """Seeded arrivals spread over the horizon, each fitting inside it."""
    if n_vehicles < 1:
        raise ValueError("n_vehicles must be >= 1")
    rng = np.random.default_rng(seed)
    kinds = sorted(config.vehicle_classes)
    shares = np.array([config.vehicle_classes[k].share for k in kinds], dtype=np.float64)
    shares /= shares.sum()
    vehicles = []
    for i in range(n_vehicles):
        kind: VehicleKind = kinds[int(rng.choice(len(kinds), p=shares))]
        spec = config.vehicle_classes[kind]
        priority = int(rng.integers(spec.priority[0], spec.priority[1] + 1))
        dwell = int(rng.integers(spec.dwell_slots[0], spec.dwell_slots[1] + 1))
        window = int(rng.integers(spec.window_slots[0], spec.window_slots[1] + 1))
        last_start = config.n_slots - dwell - window
        if last_start < 0:
            raise ValueError(
                f"horizon too short for a {kind} vehicle (dwell {dwell}, window {window})"
            )
        earliest = int(rng.integers(0, last_start + 1))
        vehicles.append(
            Vehicle(
                id=f"{kind[:2].upper()}{i + 1}",
                kind=kind,
                priority=priority,
                dwell_slots=dwell,
                earliest_slot=earliest,
                latest_slot=earliest + window - 1,
            )
        )
    return vehicles
