"""Synthetic control instances on random graphs (ARCHITECTURE §6.3).

Used to compare QAOA on real-structure graphs (P1/P2) against random graphs of the same
size (experiment E5). Every generator is fully determined by its seed.
"""

from __future__ import annotations

from typing import Literal

import networkx as nx
import numpy as np

from core.problems.base import (
    GraphProblem,
    MaxIndependentSetProblem,
    ProblemKind,
    VertexCoverProblem,
)

GraphFamily = Literal["erdos_renyi", "regular", "barabasi_albert"]
WeightScheme = Literal["uniform_int", "uniform", "unit"]


def random_graph(
    family: GraphFamily, n: int, *, seed: int, p: float = 0.3, d: int = 3, m: int = 2
) -> nx.Graph:
    if n < 2:
        raise ValueError("n must be >= 2")
    if family == "erdos_renyi":
        g = nx.gnp_random_graph(n, p, seed=seed)
    elif family == "regular":
        if d >= n or (n * d) % 2:
            raise ValueError(f"no {d}-regular graph on {n} nodes")
        g = nx.random_regular_graph(d, n, seed=seed)
    elif family == "barabasi_albert":
        g = nx.barabasi_albert_graph(n, min(m, n - 1), seed=seed)
    else:
        raise ValueError(f"unknown graph family {family!r}")
    return nx.convert_node_labels_to_integers(g)


def random_weights(
    n: int, scheme: WeightScheme, rng: np.random.Generator, low: float = 1.0, high: float = 10.0
) -> np.ndarray:
    if scheme == "unit":
        return np.ones(n)
    if scheme == "uniform_int":
        return rng.integers(int(low), int(high) + 1, size=n).astype(np.float64)
    return rng.uniform(low, high, size=n)


def synthetic_problem(
    kind: ProblemKind,
    family: GraphFamily,
    n: int,
    *,
    seed: int,
    weights: WeightScheme = "uniform_int",
    penalty_multiplier: float = 2.0,
    **graph_kwargs: float,
) -> GraphProblem:
    """A seeded random instance; graph and weights use independent RNG streams."""
    g = random_graph(family, n, seed=seed, **graph_kwargs)  # type: ignore[arg-type]
    w = random_weights(n, weights, np.random.default_rng([seed, 1]))
    for i in g.nodes:
        g.nodes[i]["label"] = f"v{i}"
    cls = VertexCoverProblem if kind == "vertex_cover" else MaxIndependentSetProblem
    return cls(
        g,
        w,
        penalty_multiplier=penalty_multiplier,
        name=f"{kind}-{family}-n{n}-s{seed}",
        metadata={
            "source": "synthetic",
            "family": family,
            "n": n,
            "seed": seed,
            "weights": weights,
            "graph_params": graph_kwargs,
        },
    )
