"""Graph-problem protocol, evaluation and QUBO construction (P-01).

Both project problems are graph problems with one binary variable per node and one
pairwise constraint per edge, so their QUBOs need **no slack variables** (qubits = nodes):

==========================  ===========================  =====================================
Problem                     Constrained form             Penalty QUBO (minimize)
==========================  ===========================  =====================================
Weighted vertex cover (P1)  min Σ c_i x_i,               Σ c_i x_i + P Σ_(i,j) (1−x_i)(1−x_j)
                            x_i + x_j ≥ 1 ∀(i,j)
Weighted max ind. set (P2)  max Σ w_a x_a,               −Σ w_a x_a + P Σ_(a,b) x_a x_b
                            x_a + x_b ≤ 1 ∀(a,b)
==========================  ===========================  =====================================

For both, any ``P > max weight`` makes every QUBO minimizer feasible (see
:mod:`core.problems.penalty`), so the QUBO optimum equals the constrained optimum.

Nodes are always ``0..n-1``; human-facing identity (NORAD id, vehicle/port/slot, ...) lives
in node attributes, and ``label`` is a short display name.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from functools import cached_property
from typing import Any, ClassVar, Literal

import networkx as nx
import numpy as np
from numpy.typing import NDArray
from pydantic import BaseModel, ConfigDict

from core.problems.qubo import BitArray, FloatArray, Ising, Qubo, array_to_bits, bits_to_array
from core.utils.hashing import config_hash

ProblemKind = Literal["vertex_cover", "max_independent_set"]
Sense = Literal["minimize", "maximize"]
DEFAULT_PENALTY_MULTIPLIER = 2.0


class ProblemBuildError(ValueError):
    """The inputs leave no decision variables (e.g. no events, or everything forced)."""


class Evaluation(BaseModel):
    """Everything a solver result needs to be scored."""

    model_config = ConfigDict(frozen=True)

    bitstring: str
    objective: float  # original (constrained) objective of the reduced problem
    total_objective: float  # objective + constant from fixed variables (P1 preprocessing)
    qubo_energy: float
    feasible: bool
    n_violations: int
    selected: list[int]


class GraphProblem(ABC):
    """A node-weighted graph problem with edge constraints and a slack-free penalty QUBO."""

    kind: ClassVar[ProblemKind]
    sense: ClassVar[Sense]

    def __init__(
        self,
        graph: nx.Graph,
        weights: Mapping[int, float] | Sequence[float] | FloatArray | None = None,
        *,
        penalty: float | None = None,
        penalty_multiplier: float = DEFAULT_PENALTY_MULTIPLIER,
        name: str = "",
        metadata: Mapping[str, Any] | None = None,
        constant: float = 0.0,
    ):
        n = graph.number_of_nodes()
        if n == 0:
            raise ValueError("problem graph has no nodes")
        if set(graph.nodes) != set(range(n)):
            raise ValueError("graph nodes must be 0..n-1 (use relabel_to_integers)")
        if nx.number_of_selfloops(graph):
            raise ValueError("self-loops are not allowed")
        if weights is None:
            w = np.array([float(graph.nodes[i].get("weight", 1.0)) for i in range(n)])
        elif isinstance(weights, Mapping):
            w = np.array([float(weights[i]) for i in range(n)])
        else:
            w = np.asarray(weights, dtype=np.float64)
        if w.shape != (n,) or not np.all(np.isfinite(w)) or np.any(w <= 0):
            raise ValueError("weights must be finite and positive, one per node")

        self.graph = nx.Graph(graph)
        for i in range(n):
            self.graph.nodes[i]["weight"] = float(w[i])
        self.weights: FloatArray = w
        self.penalty_multiplier = float(penalty_multiplier)
        self.penalty = (
            float(penalty) if penalty is not None else self.penalty_multiplier * float(w.max())
        )
        if self.penalty <= 0:
            raise ValueError("penalty must be positive")
        self.name = name or self.kind
        self.metadata: dict[str, Any] = dict(metadata or {})
        self.constant = float(constant)

    # ------------------------------------------------------------------ structure

    @property
    def n_qubits(self) -> int:
        return int(self.weights.shape[0])

    @cached_property
    def edges(self) -> NDArray[np.int64]:
        e = np.array(sorted(tuple(sorted(edge)) for edge in self.graph.edges), dtype=np.int64)
        return e.reshape(-1, 2)

    @property
    def n_edges(self) -> int:
        return int(self.edges.shape[0])

    def labels(self) -> list[str]:
        return [str(self.graph.nodes[i].get("label", i)) for i in range(self.n_qubits)]

    @property
    def id(self) -> str:
        """Content hash: same graph, weights, penalty and kind → same id."""
        return "inst_" + config_hash(
            {
                "kind": self.kind,
                "edges": self.edges.tolist(),
                "weights": self.weights.round(12).tolist(),
                "penalty": round(self.penalty, 12),
                "constant": round(self.constant, 12),
            },
            length=12,
        )

    def penalty_lower_bound(self) -> float:
        """Smallest penalty strictly above which every QUBO minimizer is feasible."""
        return float(np.max(self.weights))

    # ------------------------------------------------------------------ evaluation

    def _batch(self, x: Any) -> NDArray[np.int8]:
        if isinstance(x, str):
            x = bits_to_array(x)
        arr = np.atleast_2d(np.asarray(x, dtype=np.int8))
        if arr.shape[1] != self.n_qubits:
            raise ValueError(f"expected {self.n_qubits} variables, got {arr.shape[1]}")
        return arr

    def objective(self, x: Any) -> FloatArray | float:
        """Original objective Σ w_i x_i (batch-aware)."""
        values = self._batch(x) @ self.weights
        return values if np.ndim(x) == 2 else float(values[0])

    @abstractmethod
    def _violated(self, xs: NDArray[np.int8]) -> NDArray[np.bool_]:
        """``(k, m)``: is edge ``e`` violated by solution ``k``?"""

    def violations(self, x: Any) -> NDArray[np.int64] | int:
        counts = self._violated(self._batch(x)).sum(axis=1)
        return counts if np.ndim(x) == 2 else int(counts[0])

    def is_feasible(self, x: Any) -> NDArray[np.bool_] | bool:
        ok = ~self._violated(self._batch(x)).any(axis=1)
        return ok if np.ndim(x) == 2 else bool(ok[0])

    def evaluate(self, x: str | Sequence[int] | BitArray) -> Evaluation:
        arr = self._batch(x)[0]
        obj = float(arr @ self.weights)
        n_viol = int(self._violated(arr[None])[0].sum())
        return Evaluation(
            bitstring=array_to_bits(arr),
            objective=obj,
            total_objective=obj + self.constant,
            qubo_energy=self.qubo.energy(arr),
            feasible=n_viol == 0,
            n_violations=n_viol,
            selected=[int(i) for i in np.flatnonzero(arr)],
        )

    def better(self, a: float, b: float) -> bool:
        """Is objective ``a`` strictly better than ``b`` for this problem's sense?"""
        return a < b if self.sense == "minimize" else a > b

    @abstractmethod
    def repair(self, x: Any) -> BitArray:
        """Greedy, deterministic repair of an infeasible solution into a feasible one."""

    # ------------------------------------------------------------------ formulations

    @abstractmethod
    def _qubo_terms(self) -> Qubo:
        """Slack-free penalty QUBO."""

    @cached_property
    def qubo(self) -> Qubo:
        return self._qubo_terms()

    @cached_property
    def ising(self) -> Ising:
        return self.qubo.to_ising()

    def var_name(self, i: int) -> str:
        return f"x{i}"

    def to_quadratic_program(self):  # type: ignore[no-untyped-def]
        """Constrained ``qiskit_optimization.QuadraticProgram`` (objective + edge constraints)."""
        from qiskit_optimization import QuadraticProgram  # noqa: PLC0415 - heavy import

        qp = QuadraticProgram(self.name)
        for i in range(self.n_qubits):
            qp.binary_var(self.var_name(i))
        linear = {self.var_name(i): float(w) for i, w in enumerate(self.weights)}
        if self.sense == "minimize":
            qp.minimize(linear=linear, constant=self.constant)
        else:
            qp.maximize(linear=linear, constant=self.constant)
        sense, rhs = (">=", 1) if self.kind == "vertex_cover" else ("<=", 1)
        for a, b in self.edges.tolist():
            qp.linear_constraint(
                {self.var_name(a): 1, self.var_name(b): 1}, sense, rhs, name=f"e_{a}_{b}"
            )
        return qp

    def to_qubo_program(self):  # type: ignore[no-untyped-def]
        """The penalty QUBO as an unconstrained ``QuadraticProgram`` (minimize)."""
        from qiskit_optimization import QuadraticProgram  # noqa: PLC0415

        q = self.qubo
        qp = QuadraticProgram(f"{self.name}_qubo")
        for i in range(self.n_qubits):
            qp.binary_var(self.var_name(i))
        rows, cols = np.nonzero(q.quadratic)
        qp.minimize(
            constant=q.offset,
            linear={self.var_name(i): float(v) for i, v in enumerate(q.linear) if v != 0},
            quadratic={
                (self.var_name(int(a)), self.var_name(int(b))): float(q.quadratic[a, b])
                for a, b in zip(rows, cols, strict=True)
            },
        )
        return qp

    def to_ising(self):  # type: ignore[no-untyped-def]
        """``(SparsePauliOp, offset)`` of the penalty QUBO."""
        return self.ising.to_sparse_pauli_op()

    # ------------------------------------------------------------------ serialization

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "n_qubits": self.n_qubits,
            "n_edges": self.n_edges,
            "penalty": self.penalty,
            "penalty_multiplier": self.penalty_multiplier,
            "constant": self.constant,
            "graph": nx.node_link_data(self.graph, edges="edges"),
            "metadata": self.metadata,
        }

    def summary(self) -> dict[str, Any]:
        degrees = [d for _, d in self.graph.degree()]
        return {
            "id": self.id,
            "kind": self.kind,
            "name": self.name,
            "n_qubits": self.n_qubits,
            "n_edges": self.n_edges,
            "density": nx.density(self.graph),
            "max_degree": max(degrees),
            "components": nx.number_connected_components(self.graph),
            "weight_min": float(np.min(self.weights)),
            "weight_max": float(np.max(self.weights)),
            "penalty": self.penalty,
            "constant": self.constant,
        }

    def __repr__(self) -> str:
        return (
            f"{type(self).__name__}(n={self.n_qubits}, m={self.n_edges}, "
            f"P={self.penalty:g}, id={self.id})"
        )


class VertexCoverProblem(GraphProblem):
    """P1 structure: choose maneuvering satellites so every conjunction is resolved."""

    kind = "vertex_cover"
    sense = "minimize"

    def _violated(self, xs: NDArray[np.int8]) -> NDArray[np.bool_]:
        e = self.edges
        return np.asarray((xs[:, e[:, 0]] == 0) & (xs[:, e[:, 1]] == 0))

    def _qubo_terms(self) -> Qubo:
        p = self.penalty
        linear = {i: float(w) for i, w in enumerate(self.weights)}
        quadratic: dict[tuple[int, int], float] = {}
        # P (1 - x_a)(1 - x_b) = P - P x_a - P x_b + P x_a x_b
        for a, b in self.edges.tolist():
            linear[a] -= p
            linear[b] -= p
            quadratic[(a, b)] = quadratic.get((a, b), 0.0) + p
        return Qubo.from_terms(self.n_qubits, linear, quadratic, offset=p * self.n_edges)

    def repair(self, x: Any) -> BitArray:
        """Cover each uncovered edge with its cheaper endpoint, then drop redundant nodes."""
        sol = self._batch(x)[0].copy()
        for a, b in self.edges.tolist():
            if not (sol[a] or sol[b]):
                sol[a if self.weights[a] <= self.weights[b] else b] = 1
        # Prune: remove the most expensive selected nodes whose edges stay covered.
        for i in sorted(np.flatnonzero(sol).tolist(), key=lambda k: -self.weights[k]):
            if all(sol[j] for j in self.graph.neighbors(i)):
                sol[i] = 0
        return np.asarray(sol, dtype=np.int8)


class MaxIndependentSetProblem(GraphProblem):
    """P2 structure: choose non-conflicting (vehicle, port, slot) assignments."""

    kind = "max_independent_set"
    sense = "maximize"

    def _violated(self, xs: NDArray[np.int8]) -> NDArray[np.bool_]:
        e = self.edges
        return np.asarray((xs[:, e[:, 0]] == 1) & (xs[:, e[:, 1]] == 1))

    def _qubo_terms(self) -> Qubo:
        p = self.penalty
        linear = {i: -float(w) for i, w in enumerate(self.weights)}
        quadratic = {(a, b): p for a, b in self.edges.tolist()}
        return Qubo.from_terms(self.n_qubits, linear, quadratic)

    def repair(self, x: Any) -> BitArray:
        """Drop the lighter endpoint of each conflict, then greedily add free heavy nodes."""
        sol = self._batch(x)[0].copy()
        for a, b in self.edges.tolist():
            if sol[a] and sol[b]:
                sol[b if self.weights[a] >= self.weights[b] else a] = 0
        for i in sorted(range(self.n_qubits), key=lambda k: -self.weights[k]):
            if not sol[i] and not any(sol[j] for j in self.graph.neighbors(i)):
                sol[i] = 1
        return np.asarray(sol, dtype=np.int8)


PROBLEM_CLASSES: dict[str, type[GraphProblem]] = {
    "vertex_cover": VertexCoverProblem,
    "max_independent_set": MaxIndependentSetProblem,
}


def relabel_to_integers(graph: nx.Graph, key: str = "key") -> nx.Graph:
    """Relabel nodes to ``0..n-1`` (sorted by original label), keeping it in ``key``."""
    mapping = {node: i for i, node in enumerate(sorted(graph.nodes, key=str))}
    out = nx.relabel_nodes(graph, mapping, copy=True)
    for node, i in mapping.items():
        out.nodes[i].setdefault(key, node)
    return out


def problem_from_dict(data: Mapping[str, Any]) -> GraphProblem:
    cls = PROBLEM_CLASSES[data["kind"]]
    graph = nx.node_link_graph(data["graph"], edges="edges")
    graph = nx.relabel_nodes(graph, {n: int(n) for n in graph.nodes})
    problem = cls(
        graph,
        penalty=data["penalty"],
        penalty_multiplier=data.get("penalty_multiplier", DEFAULT_PENALTY_MULTIPLIER),
        name=data.get("name", ""),
        metadata=data.get("metadata", {}),
        constant=data.get("constant", 0.0),
    )
    if "id" in data and data["id"] != problem.id:
        raise ValueError(f"instance id mismatch: file says {data['id']}, content is {problem.id}")
    return problem
