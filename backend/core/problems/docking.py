"""P2: docking port / time-slot scheduling → weighted maximum independent set (P-04, P-05).

1. **Slot availability** (real data): the station's sunlit fraction and ground-station
   contact during each slot's *arrival window* (its first ``arrival_window_minutes``), from
   its element set via :mod:`core.orbital.windows`. Slots (90 min) are slightly shorter
   than an ISS orbit (~93 min), so the lit phase drifts across slots.
2. **Candidates** ``a = (vehicle, port, start_slot)``: port must accept the vehicle class,
   the arrival must lie in the vehicle's window, the stay must fit in the horizon, and the
   arrival slot must meet the lighting / ground-contact rules. Weight =
   ``priority × (1 + earliness_bonus × lateness_left)``.
3. **Conflicts** (edges): same vehicle twice; same port with overlapping occupancy
   ``[start, start + dwell + turnaround)``; arrivals of different vehicles on the same
   approach corridor closer than ``corridor_separation_slots``.

An independent set is a conflict-free schedule; the MIS maximizes total priority. The port
model is illustrative (see ``configs/docking_ports.yaml``).
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import datetime, timedelta
from itertools import combinations
from typing import Any

import networkx as nx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.ingestion.tle import TLE
from core.orbital.windows import (
    GroundStation,
    ground_station_passes,
    lighting_windows,
    slot_coverage,
)
from core.problems.base import (
    DEFAULT_PENALTY_MULTIPLIER,
    MaxIndependentSetProblem,
    ProblemBuildError,
)
from core.problems.qubo import bits_to_array
from core.problems.scenarios import DockingConfig, Vehicle
from core.problems.subgraph import Strategy, induced_subgraph, select_nodes


class SlotAvailability(BaseModel):
    """Per-slot arrival-window environment from the station's orbit (or all-available)."""

    model_config = ConfigDict(frozen=True)

    start: datetime
    slot_minutes: float
    sunlit_fraction: tuple[float, ...]
    ground_contact_fraction: tuple[float, ...]
    source: str = "none"  # "orbit" when computed from an element set

    @property
    def n_slots(self) -> int:
        return len(self.sunlit_fraction)

    def slot_start(self, k: int) -> datetime:
        return self.start + timedelta(minutes=self.slot_minutes * k)

    @classmethod
    def unconstrained(cls, config: DockingConfig, start: datetime) -> SlotAvailability:
        ones = (1.0,) * config.n_slots
        return cls(
            start=start,
            slot_minutes=config.slot_minutes,
            sunlit_fraction=ones,
            ground_contact_fraction=ones,
        )

    @classmethod
    def from_orbit(
        cls,
        config: DockingConfig,
        tle: TLE,
        start: datetime,
        stations: Sequence[GroundStation] = (),
    ) -> SlotAvailability:
        n = config.n_slots
        slot_s = config.slot_minutes * 60
        window_s = min(config.arrival_constraints.arrival_window_minutes * 60, slot_s)
        stop = start + timedelta(seconds=slot_s * n)
        starts = [start + timedelta(seconds=slot_s * k) for k in range(n)]
        sunlit = [w for w in lighting_windows(tle, start, stop) if w.kind == "sunlit"]
        passes = [p for st in stations for p in ground_station_passes(tle, st, start, stop)]
        ground = slot_coverage(passes, starts, window_s) if stations else np.zeros(n)
        return cls(
            start=start,
            slot_minutes=config.slot_minutes,
            sunlit_fraction=tuple(float(v) for v in slot_coverage(sunlit, starts, window_s)),
            ground_contact_fraction=tuple(float(v) for v in ground),
            source="orbit",
        )


class Candidate(BaseModel):
    model_config = ConfigDict(frozen=True)

    vehicle: str
    kind: str
    port: str
    corridor: str
    start_slot: int
    end_slot: int  # exclusive: departure slot
    priority: int
    weight: float

    @property
    def label(self) -> str:
        return f"{self.vehicle}@{self.port}:t{self.start_slot}"


def generate_candidates(
    config: DockingConfig, vehicles: Sequence[Vehicle], availability: SlotAvailability
) -> tuple[list[Candidate], dict[str, int]]:
    """All admissible assignments plus counts of rejections by reason."""
    if availability.n_slots < config.n_slots:
        raise ValueError("availability covers fewer slots than the horizon")
    rules = config.arrival_constraints
    rejected: Counter[str] = Counter()
    out: list[Candidate] = []
    for v in vehicles:
        span = max(1, v.latest_slot - v.earliest_slot)
        for port in config.ports:
            if v.kind not in port.accepts:
                rejected["port_incompatible"] += v.latest_slot - v.earliest_slot + 1
                continue
            for t in range(v.earliest_slot, v.latest_slot + 1):
                if t + v.dwell_slots > config.n_slots:
                    rejected["beyond_horizon"] += 1
                elif availability.sunlit_fraction[t] < rules.min_sunlit_fraction:
                    rejected["lighting"] += 1
                elif rules.require_ground_contact and availability.ground_contact_fraction[t] <= 0:
                    rejected["no_ground_contact"] += 1
                else:
                    bonus = config.earliness_bonus * (v.latest_slot - t) / span
                    out.append(
                        Candidate(
                            vehicle=v.id,
                            kind=v.kind,
                            port=port.name,
                            corridor=port.corridor,
                            start_slot=t,
                            end_slot=t + v.dwell_slots,
                            priority=v.priority,
                            weight=round(v.priority * (1.0 + bonus), 9),
                        )
                    )
    return out, dict(rejected)


def conflict_reason(a: Candidate, b: Candidate, config: DockingConfig) -> str | None:
    if a.vehicle == b.vehicle:
        return "same_vehicle"
    if a.port == b.port:
        gap = config.port_turnaround_slots
        if a.start_slot < b.end_slot + gap and b.start_slot < a.end_slot + gap:
            return "port_overlap"
    if (
        a.corridor == b.corridor
        and abs(a.start_slot - b.start_slot) < config.corridor_separation_slots
    ):
        return "corridor"
    return None


def conflict_graph(candidates: Sequence[Candidate], config: DockingConfig) -> nx.Graph:
    g = nx.Graph()
    for i, c in enumerate(candidates):
        g.add_node(i, **c.model_dump(), label=c.label)
    for i, j in combinations(range(len(candidates)), 2):
        reason = conflict_reason(candidates[i], candidates[j], config)
        if reason:
            g.add_edge(i, j, reason=reason)
    return g


class P2Config(BaseModel):
    model_config = ConfigDict(frozen=True)

    target_qubits: int | None = Field(default=None, ge=1)
    extraction: Strategy = "bfs"
    extraction_seed: int | None = None
    penalty_multiplier: float = Field(default=DEFAULT_PENALTY_MULTIPLIER, gt=1)


def build_docking_schedule(
    config: DockingConfig,
    vehicles: Sequence[Vehicle],
    availability: SlotAvailability,
    p2: P2Config | None = None,
    *,
    provenance: dict[str, Any] | None = None,
) -> MaxIndependentSetProblem:
    p2 = p2 or P2Config()
    candidates, rejected = generate_candidates(config, vehicles, availability)
    if not candidates:
        raise ProblemBuildError(f"no admissible candidates (rejections: {rejected})")
    g = conflict_graph(candidates, config)

    extraction = None
    if p2.target_qubits is not None and p2.target_qubits < g.number_of_nodes():
        keep = select_nodes(g, p2.target_qubits, p2.extraction, p2.extraction_seed)
        extraction = {
            "strategy": p2.extraction,
            "seed": p2.extraction_seed,
            "target_qubits": p2.target_qubits,
            "nodes_before": g.number_of_nodes(),
            "edges_before": g.number_of_edges(),
        }
        g, _ = induced_subgraph(g, keep)
        extraction["edges_dropped"] = extraction["edges_before"] - g.number_of_edges()

    weights = [g.nodes[i]["weight"] for i in range(g.number_of_nodes())]
    reasons = Counter(d["reason"] for _, _, d in g.edges(data=True))
    metadata = {
        "source": "real+synthetic" if availability.source == "orbit" else "synthetic",
        "problem": "P2 docking port / time-slot scheduling",
        "illustrative_port_model": True,
        "station": config.station.model_dump(),
        "horizon": {
            "start": availability.start.isoformat(),
            "n_slots": config.n_slots,
            "slot_minutes": config.slot_minutes,
        },
        "availability": availability.model_dump(mode="json"),
        "vehicles": [v.model_dump() for v in vehicles],
        "ports": [p.model_dump() for p in config.ports],
        "rules": {
            "port_turnaround_slots": config.port_turnaround_slots,
            "corridor_separation_slots": config.corridor_separation_slots,
            **config.arrival_constraints.model_dump(),
        },
        "n_candidates": len(candidates),
        "rejected_candidates": rejected,
        "conflicts_by_reason": dict(reasons),
        "extraction": extraction,
        **(provenance or {}),
    }
    return MaxIndependentSetProblem(
        g,
        weights,
        penalty_multiplier=p2.penalty_multiplier,
        name=f"p2-{len(vehicles)}v-{g.number_of_nodes()}q",
        metadata=metadata,
    )


def schedule(problem: MaxIndependentSetProblem, x: str | Sequence[int]) -> list[dict[str, Any]]:
    """Selected assignments as rows (vehicle, port, arrival/departure slots), by arrival."""
    bits = bits_to_array(x) if isinstance(x, str) else np.asarray(x)
    rows = [
        {
            k: problem.graph.nodes[i][k]
            for k in ("vehicle", "kind", "port", "start_slot", "end_slot", "priority", "weight")
        }
        for i in np.flatnonzero(bits).tolist()
    ]
    return sorted(rows, key=lambda r: (r["start_slot"], r["port"]))
