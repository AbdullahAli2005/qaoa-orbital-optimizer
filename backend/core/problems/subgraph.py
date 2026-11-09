"""Subgraph extraction to hit a target qubit count (P-09).

Real conjunction or conflict graphs are usually larger than what a statevector simulator
can handle (~20-26 qubits). These strategies pick an **induced** subgraph of ``k`` nodes;
an induced subgraph of a vertex-cover / independent-set instance is itself a valid instance
of the same problem (edges leaving the subgraph are dropped, which the instance metadata
records).

- ``component``: the largest connected component with at most ``k`` nodes (ties → denser).
  A natural, self-contained sub-problem (no edges dropped), but often smaller than ``k``;
  falls back to ``bfs`` when every component is larger than ``k``.
- ``bfs``: grow a connected region breadth-first from a seed node (highest degree, or a
  seeded random node), visiting higher-degree neighbours first. Exact size, connected.
- ``dense``: greedy peeling (repeatedly delete a minimum-degree node) inside the largest
  component; keeps the most interconnected core. Exact size, densest-first.
"""

from __future__ import annotations

from collections import deque
from typing import Literal

import networkx as nx
import numpy as np

Strategy = Literal["component", "bfs", "dense"]


def _component_pick(graph: nx.Graph, k: int) -> set[int] | None:
    comps = [set(c) for c in nx.connected_components(graph) if len(c) <= k]
    if not comps:
        return None
    return max(comps, key=lambda c: (len(c), graph.subgraph(c).number_of_edges(), -min(c)))


def _bfs_pick(graph: nx.Graph, k: int, rng: np.random.Generator | None) -> set[int]:
    nodes = sorted(graph.nodes)
    if rng is None:
        start = max(nodes, key=lambda v: (graph.degree[v], -v))
    else:
        start = nodes[int(rng.integers(len(nodes)))]
    picked: set[int] = set()
    queue: deque[int] = deque([start])
    remaining = set(nodes)
    while len(picked) < k:
        if not queue:  # component exhausted: restart from the best unvisited node
            rest = remaining - picked
            if not rest:
                break
            queue.append(max(rest, key=lambda v: (graph.degree[v], -v)))
        v = queue.popleft()
        if v in picked:
            continue
        picked.add(v)
        nbrs = sorted(
            (u for u in graph.neighbors(v) if u not in picked), key=lambda u: (-graph.degree[u], u)
        )
        queue.extend(nbrs)
    return picked


def _dense_pick(graph: nx.Graph, k: int) -> set[int]:
    largest = max(nx.connected_components(graph), key=lambda c: (len(c), -min(c)))
    sub = nx.Graph(graph.subgraph(largest))
    if sub.number_of_nodes() < k:
        # Not enough in one component: add the next-largest components whole.
        extra = sorted(
            (c for c in nx.connected_components(graph) if c is not largest),
            key=lambda c: (-len(c), min(c)),
        )
        picked = set(sub.nodes)
        for comp in extra:
            if len(picked) >= k:
                break
            picked |= set(sorted(comp)[: k - len(picked)])
        return picked
    while sub.number_of_nodes() > k:
        v = min(sub.nodes, key=lambda u: (sub.degree[u], -u))
        sub.remove_node(v)
    return set(sub.nodes)


def select_nodes(
    graph: nx.Graph, k: int, strategy: Strategy = "bfs", seed: int | None = None
) -> list[int]:
    """Choose at most ``k`` nodes (exactly ``min(k, n)`` except for ``component``).

    Deterministic for a given ``seed``.
    """
    if k < 1:
        raise ValueError("target size must be >= 1")
    if k >= graph.number_of_nodes():
        return sorted(graph.nodes)
    if strategy == "component":
        picked = _component_pick(graph, k) or _bfs_pick(graph, k, None)
    elif strategy == "bfs":
        picked = _bfs_pick(graph, k, np.random.default_rng(seed) if seed is not None else None)
    elif strategy == "dense":
        picked = _dense_pick(graph, k)
    else:
        raise ValueError(f"unknown strategy {strategy!r}")
    return sorted(picked)


def induced_subgraph(graph: nx.Graph, nodes: list[int]) -> tuple[nx.Graph, dict[int, int]]:
    """Induced subgraph relabelled to ``0..k-1`` plus ``{new: old}`` mapping."""
    order = sorted(nodes)
    mapping = {old: new for new, old in enumerate(order)}
    sub = nx.relabel_nodes(nx.Graph(graph.subgraph(order)), mapping, copy=True)
    return sub, {new: old for old, new in mapping.items()}
