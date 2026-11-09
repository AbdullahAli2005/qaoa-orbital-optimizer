"""P1: conjunction graph → weighted vertex cover (P-02).

Steps (ARCHITECTURE §6.1):

1. **Conjunction graph**: one node per object involved in a screened event, one edge per
   conjunction pair (aggregated over repeated encounters: event count, closest miss, max Pc).
2. **Costs** from :mod:`core.problems.cost_model`; non-maneuverable objects get ``∞``.
3. **Forced variables** (pre-solve, saves qubits):
   - a pair where *neither* object can maneuver is *unresolvable* — recorded and dropped;
   - every maneuverable partner of a non-maneuverable object is forced to ``x = 1``; its
     cost goes into ``constant`` and all its edges are covered;
   - objects with no remaining edges are forced to ``x = 0``.
4. **Extraction** (optional) to a target qubit count (:mod:`core.problems.subgraph`).
5. Relabel to ``0..n-1`` with NORAD id / name / cost in node attributes.

The remaining decision problem is a vertex cover over maneuverable satellites only, and the
full maneuver plan is ``forced ∪ selected`` (see :func:`full_assignment`).
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

import networkx as nx
import numpy as np
from pydantic import BaseModel, ConfigDict, Field

from core.ingestion.catalog import Catalog
from core.orbital.conjunction import ConjunctionEvent, ScreeningResult
from core.problems.base import DEFAULT_PENALTY_MULTIPLIER, ProblemBuildError, VertexCoverProblem
from core.problems.cost_model import CostModel
from core.problems.qubo import bits_to_array
from core.problems.subgraph import Strategy, select_nodes


class P1Config(BaseModel):
    model_config = ConfigDict(frozen=True)

    cost_model: CostModel = Field(default_factory=CostModel)
    max_miss_km: float | None = Field(
        default=None, gt=0, description="ignore events with a larger miss distance"
    )
    min_pc: float | None = Field(default=None, ge=0, description="ignore events with lower Pc")
    target_qubits: int | None = Field(default=None, ge=1)
    extraction: Strategy = "bfs"
    extraction_seed: int | None = None
    penalty_multiplier: float = Field(default=DEFAULT_PENALTY_MULTIPLIER, gt=1)


def conjunction_graph(events: Iterable[ConjunctionEvent]) -> nx.Graph:
    """Graph keyed by NORAD id; repeated encounters of one pair are aggregated on the edge."""
    g = nx.Graph()
    for e in events:
        for norad, name in (
            (e.primary_norad, e.primary_name),
            (e.secondary_norad, e.secondary_name),
        ):
            g.add_node(norad, name=name)
        a, b = e.pair
        if g.has_edge(a, b):
            d = g.edges[a, b]
            d["n_events"] += 1
            d["min_miss_km"] = min(d["min_miss_km"], e.miss_distance_km)
            d["max_pc"] = max(d["max_pc"], e.pc)
            d["max_risk_score"] = max(d["max_risk_score"], e.risk_score)
            d["first_tca"] = min(d["first_tca"], e.tca.isoformat())
        else:
            g.add_edge(
                a,
                b,
                n_events=1,
                min_miss_km=e.miss_distance_km,
                max_pc=e.pc,
                max_risk_score=e.risk_score,
                first_tca=e.tca.isoformat(),
            )
    return g


def build_collision_avoidance(
    screening: ScreeningResult,
    catalog: Catalog,
    config: P1Config | None = None,
    *,
    snapshot_id: str | None = None,
) -> VertexCoverProblem:
    config = config or P1Config()
    events = [
        e
        for e in screening.events
        if (config.max_miss_km is None or e.miss_distance_km <= config.max_miss_km)
        and (config.min_pc is None or e.pc >= config.min_pc)
    ]
    g = conjunction_graph(events)
    if g.number_of_edges() == 0:
        raise ProblemBuildError("no conjunction events to build a problem from")

    costs = {}
    for norad in g.nodes:
        obj = catalog.get(norad)
        if obj is None:
            raise ProblemBuildError(f"NORAD {norad} from the screening is not in the catalog")
        costs[norad] = config.cost_model.evaluate(obj)
        g.nodes[norad].update(costs[norad].model_dump(exclude={"norad_id"}))
        g.nodes[norad]["object_type"] = obj.object_type.value

    inert = {n for n in g.nodes if not costs[n].maneuverable}
    unresolvable = sorted((min(a, b), max(a, b)) for a, b in g.edges if a in inert and b in inert)
    forced_one = sorted({nbr for n in inert for nbr in g.neighbors(n) if nbr not in inert})
    constant = float(sum(costs[n].cost for n in forced_one))

    free = nx.Graph(g)
    free.remove_nodes_from(inert | set(forced_one))
    isolated = sorted(nx.isolates(free))
    free.remove_nodes_from(isolated)
    if free.number_of_nodes() == 0:
        raise ProblemBuildError(
            f"no decision variables remain: {len(forced_one)} forced maneuvers, "
            f"{len(inert)} non-maneuverable objects, {len(unresolvable)} unresolvable pairs"
        )

    n_free_edges = free.number_of_edges()
    extraction: dict[str, Any] | None = None
    order = sorted(free.nodes)
    if config.target_qubits is not None and config.target_qubits < len(order):
        index = {norad: i for i, norad in enumerate(order)}
        tmp = nx.relabel_nodes(free, index)
        keep = select_nodes(tmp, config.target_qubits, config.extraction, config.extraction_seed)
        order = [order[i] for i in keep]
        free = nx.Graph(free.subgraph(order))
        extraction = {
            "strategy": config.extraction,
            "seed": config.extraction_seed,
            "target_qubits": config.target_qubits,
            "nodes_before": len(index),
            "edges_before": n_free_edges,
            "edges_dropped": n_free_edges - free.number_of_edges(),
        }
        # Extraction can isolate nodes; they would be forced to 0 anyway.
        dangling = sorted(nx.isolates(free))
        free.remove_nodes_from(dangling)
        isolated += dangling
        order = sorted(free.nodes)
        if not order:
            raise ProblemBuildError("extraction left no edges; try another strategy or seed")

    index = {norad: i for i, norad in enumerate(order)}
    graph = nx.relabel_nodes(nx.Graph(free.subgraph(order)), index)
    for norad, i in index.items():
        graph.nodes[i]["norad_id"] = norad
        graph.nodes[i]["label"] = g.nodes[norad]["name"]

    weights = [costs[norad].cost for norad in order]
    metadata: dict[str, Any] = {
        "source": "real",
        "problem": "P1 collision-avoidance maneuver selection",
        "snapshot_id": snapshot_id or catalog.snapshot_id,
        "screening": {
            "start": screening.config.start.isoformat(),
            "duration_hours": screening.config.duration_hours,
            "threshold_km": screening.config.threshold_km,
            "step_s": screening.config.step_s,
            "n_events_used": len(events),
        },
        "cost_model": config.cost_model.model_dump(mode="json"),
        "forced_maneuvers": forced_one,
        "non_maneuverable": sorted(inert),
        "unresolvable_pairs": [list(p) for p in unresolvable],
        "forced_idle": isolated,
        "variables": order,
        "extraction": extraction,
    }
    tag = f"-k{len(order)}" if extraction else ""
    return VertexCoverProblem(
        graph,
        weights,
        penalty_multiplier=config.penalty_multiplier,
        constant=constant,
        name=f"p1-{(snapshot_id or catalog.snapshot_id or 'adhoc')}{tag}",
        metadata=metadata,
    )


def full_assignment(problem: VertexCoverProblem, x: str | Sequence[int]) -> dict[int, int]:
    """NORAD id → maneuver (1) / no maneuver (0), including forced variables."""
    bits = bits_to_array(x) if isinstance(x, str) else np.asarray(x)
    meta = problem.metadata
    plan = {int(n): 1 for n in meta.get("forced_maneuvers", [])}
    plan |= {int(n): 0 for n in meta.get("forced_idle", [])}
    plan |= {int(n): 0 for n in meta.get("non_maneuverable", [])}
    plan |= {int(norad): int(bits[i]) for i, norad in enumerate(meta["variables"])}
    return plan
