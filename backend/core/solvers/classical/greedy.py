"""Greedy heuristics — fast, deterministic baselines (C-06).

- **Vertex cover, ``ratio``** (Chvátal): repeatedly take the node with the most still-
  uncovered edges per unit cost. Guarantees an ``H(Δ) ≈ ln Δ`` approximation. A final
  pruning pass drops nodes whose edges are all covered by others.
- **Independent set, ``ratio``** (GWMIN, Sakai et al. 2003): repeatedly take the node with the
  largest ``w / (remaining degree + 1)`` and delete it with its neighbours. Guarantees
  ``≥ Σ_v w_v / (deg_v + 1)``.
- ``degree``: the unweighted variants (max degree for VC, min degree for MIS) — a weaker
  baseline that shows how much the weights matter.

Ties go to the lowest index, or to a seeded random choice with ``randomized_ties``.
"""

from __future__ import annotations

from typing import Literal

import networkx as nx
import numpy as np
from pydantic import Field

from core.problems.base import GraphProblem
from core.solvers.base import RawSolution, Solver, SolverConfig, TracePoint, register
from core.utils.seeding import derive_seed
from core.utils.timing import Timer


class GreedyConfig(SolverConfig):
    strategy: Literal["ratio", "degree"] = "ratio"
    randomized_ties: bool = False
    polish: bool = Field(default=True, description="prune (VC) / fill (MIS) after the greedy pass")


def _pick(scores: dict[int, float], rng: np.random.Generator | None, maximize: bool = True) -> int:
    target = max(scores.values()) if maximize else min(scores.values())
    ties = sorted(v for v, s in scores.items() if abs(s - target) <= 1e-12)
    return ties[int(rng.integers(len(ties)))] if rng is not None and len(ties) > 1 else ties[0]


@register
class GreedySolver(Solver[GreedyConfig]):
    name = "greedy"
    family = "heuristic"
    description = "Greedy weight/degree ratio heuristic (Chvatal for VC, GWMIN for MIS)."
    Config = GreedyConfig

    def _solve(self, problem: GraphProblem, seed: int) -> RawSolution:
        cfg: GreedyConfig = self.config  # type: ignore[assignment]
        rng = np.random.default_rng(derive_seed(seed, "greedy")) if cfg.randomized_ties else None
        w = problem.weights
        g = nx.Graph(problem.graph)
        x = np.zeros(problem.n_qubits, dtype=np.int8)
        trace: list[TracePoint] = []
        with Timer() as timer:
            if problem.kind == "vertex_cover":
                while g.number_of_edges():
                    if cfg.strategy == "ratio":
                        scores = {v: g.degree[v] / w[v] for v in g.nodes if g.degree[v] > 0}
                    else:
                        scores = {v: float(g.degree[v]) for v in g.nodes if g.degree[v] > 0}
                    v = _pick(scores, rng)
                    x[v] = 1
                    g.remove_node(v)
                    trace.append(
                        TracePoint(
                            iteration=len(trace), value=float(x @ w), elapsed_s=timer.elapsed_s
                        )
                    )
            else:
                while g.number_of_nodes():
                    if cfg.strategy == "ratio":
                        scores = {v: w[v] / (g.degree[v] + 1) for v in g.nodes}
                        v = _pick(scores, rng)
                    else:
                        v = _pick({u: float(g.degree[u]) for u in g.nodes}, rng, maximize=False)
                    x[v] = 1
                    g.remove_nodes_from([v, *g.neighbors(v)])
                    trace.append(
                        TracePoint(
                            iteration=len(trace), value=float(x @ w), elapsed_s=timer.elapsed_s
                        )
                    )
        if cfg.polish:
            x = problem.repair(x)  # VC: drop redundant nodes; MIS: add free nodes
        return RawSolution(x=x, status="feasible", trace=trace, extras={"greedy_steps": len(trace)})
