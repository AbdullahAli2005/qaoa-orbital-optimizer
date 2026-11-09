import networkx as nx
import numpy as np
import pytest

from core.problems.base import MaxIndependentSetProblem, VertexCoverProblem
from core.problems.qubo import (
    Qubo,
    array_to_bits,
    basis_states,
    bits_to_array,
    bits_to_index,
    from_qiskit_bitstring,
    index_to_bits,
    to_qiskit_bitstring,
)

G = nx.cycle_graph(5)
G.add_edge(0, 2)
W = [1.0, 2.0, 3.0, 1.5, 2.5]


@pytest.fixture(params=[VertexCoverProblem, MaxIndependentSetProblem])
def problem(request: pytest.FixtureRequest):  # type: ignore[no-untyped-def]
    return request.param(G, W)


# --------------------------------------------------------------------------- conventions


def test_bitstring_conventions() -> None:
    x = bits_to_array("1101")
    assert x.tolist() == [1, 1, 0, 1] and array_to_bits(x) == "1101"
    assert bits_to_index(x) == 0b1011  # x_i is bit i
    assert index_to_bits(0b1011, 4).tolist() == [1, 1, 0, 1]
    assert from_qiskit_bitstring("1011") == "1101" and to_qiskit_bitstring("1101") == "1011"
    assert from_qiskit_bitstring("10 11") == "1101"  # Qiskit register separators
    states = basis_states(3)
    assert [bits_to_index(s) for s in states] == list(range(8))
    with pytest.raises(ValueError):
        bits_to_array("10a")
    with pytest.raises(ValueError):
        bits_to_array([0, 2])


def test_qubo_from_terms_folds_diagonal_and_orders_pairs() -> None:
    q = Qubo.from_terms(3, {0: 1.0}, {(1, 1): 2.0, (2, 0): 3.0, (0, 2): 1.0}, offset=0.5)
    assert q.linear.tolist() == [1.0, 2.0, 0.0]
    assert q.quadratic[0, 2] == 4.0 and q.quadratic[2, 0] == 0.0
    assert q.energy("101") == pytest.approx(0.5 + 1 + 4)
    sym = q.symmetric_matrix()
    for x in basis_states(3):
        assert q.energy(x) == pytest.approx(q.offset + x @ sym @ x)
    with pytest.raises(ValueError):
        Qubo(np.zeros(2), np.array([[0.0, 0.0], [1.0, 0.0]]))


def test_ising_matches_qubo_everywhere(problem) -> None:  # type: ignore[no-untyped-def]
    energies = problem.qubo.all_energies()
    np.testing.assert_allclose(problem.ising.diagonal(), energies, atol=1e-9)
    for x in basis_states(problem.n_qubits)[::7]:
        assert problem.ising.energy(x) == pytest.approx(problem.qubo.energy(x))


def test_sparse_pauli_op_qubit_ordering(problem) -> None:  # type: ignore[no-untyped-def]
    op, offset = problem.to_ising()
    diag = np.real(np.diag(op.to_matrix())) + offset
    np.testing.assert_allclose(diag, problem.qubo.all_energies(), atol=1e-9)


def test_matches_qiskit_optimization_converter(problem) -> None:  # type: ignore[no-untyped-def]
    """qiskit-optimization's own penalty conversion yields the identical operator."""
    from qiskit_optimization.converters import QuadraticProgramToQubo

    ref = QuadraticProgramToQubo(penalty=problem.penalty).convert(problem.to_quadratic_program())
    assert ref.get_num_vars() == problem.n_qubits  # slack-free on their side too
    ref_op, ref_offset = ref.to_ising()
    ours, offset = problem.to_ising()
    assert (ours - ref_op).simplify(atol=1e-9).coeffs.tolist() == [0]
    assert offset == pytest.approx(ref_offset)


def test_quadratic_programs(problem) -> None:  # type: ignore[no-untyped-def]
    qp = problem.to_quadratic_program()
    assert qp.get_num_vars() == problem.n_qubits
    assert qp.get_num_linear_constraints() == problem.n_edges
    qubo_qp = problem.to_qubo_program()
    assert qubo_qp.get_num_linear_constraints() == 0
    for x in basis_states(problem.n_qubits)[::5]:
        assert qubo_qp.objective.evaluate(x.tolist()) == pytest.approx(problem.qubo.energy(x))
        assert qp.objective.evaluate(x.tolist()) == pytest.approx(problem.objective(x))
        assert qp.is_feasible(x.tolist()) == problem.is_feasible(x)


def test_energies_batch_and_chunked_enumeration() -> None:
    p = VertexCoverProblem(nx.path_graph(9), np.arange(1, 10, dtype=float))
    chunks = list(p.qubo.iter_energies(chunk_qubits=4))
    assert len(chunks) == 2**5 and chunks[1][0] == 16
    np.testing.assert_allclose(np.concatenate([e for _, e in chunks]), p.qubo.all_energies())


def test_enumeration_guard() -> None:
    q = Qubo(np.zeros(27), np.zeros((27, 27)))
    with pytest.raises(ValueError):
        next(q.iter_energies())
    with pytest.raises(ValueError):
        q.to_ising().diagonal()
