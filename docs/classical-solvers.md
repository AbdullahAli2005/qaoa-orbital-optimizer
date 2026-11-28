# Classical solvers

This note covers `backend/core/solvers/` (Phase 4): the common solver interface, the six
classical baselines, how they were validated, and the backend problems found along the way.

## Interface

Every solver, classical now and quantum in Phase 5, is used the same way:

```python
from core.solvers import get_solver
result = get_solver("cpsat", {"time_limit_s": 30}).solve(problem, seed=7)
```

`SolveResult` is scored by the problem itself, so results are comparable across solvers.
It records:

- the bitstring, objective, feasibility, QUBO energy and number of violated constraints;
- the status (`optimal` / `feasible` / `timeout` / `infeasible`), `proven_optimal`, and the
  best proven `bound`;
- wall time, seed and the full config;
- an optimizer `trace`, and a sample `distribution` for samplers.

A run is deterministic given (instance, config, seed). Unknown config keys are rejected.
Each solver publishes a JSON schema for its config (`python -m cli solvers --json`), so the
frontend can build parameter forms from it. A solver that returns an infeasible answer
while claiming optimality is automatically downgraded to `infeasible`.

Objectives are on the *reduced* problem: P1's forced-maneuver constant is excluded, because
that is what every solver optimizes.

Approximation ratio (ARCHITECTURE §8.1): `C*/C` when minimizing, `C/C*` when maximizing,
0 if infeasible.

## The solvers

| Name | Family | Method | Notes |
|---|---|---|---|
| `brute_force` | exact | Vectorized enumeration of all 2ⁿ states | Ground truth for n ≤ 22 (cap 26). Also reports how many optimal solutions exist and lists them, which success-probability metrics need. |
| `cpsat` | exact | OR-Tools CP-SAT | Primary baseline. 1 worker (deterministic) with `linearization_level=2`. Weights are scaled ×10⁶ to integers; the objective is re-scored on the original float weights. |
| `pulp_cbc` | exact | PuLP 3.x + bundled COIN-OR CBC 2.10.3 | Branch-and-cut, a different algorithm family from CP-SAT, which makes agreement a real cross-check. |
| `gurobi` | exact | Gurobi MIP | Optional: `uv sync --extra gurobi` plus `GUROBI_ENABLED=true`. The pip wheel's size-limited license is enough for this project. |
| `greedy` | heuristic | Chvátal ratio greedy (VC), GWMIN (MIS) | Microseconds. Proven guarantees: H(Δ) for VC, Σ w/(deg+1) for MIS. Ties broken deterministically or by seed. |
| `simulated_annealing` | heuristic | Metropolis single-flip annealing on the penalty QUBO | Same energy landscape QAOA sees. Reports a sample distribution and the feasible fraction. `numpy` backend by default; `dwave` (C++) backend is 3-14× faster. |

## Issues found and fixed

1. **PuLP 4.0 removed the bundled CBC binary.** After the dependency update, PuLP could
   only see CP-SAT. PuLP 4.3's replacement, `pulp[cbc]` → `cbcbox`, ships a CBC that
   reports itself as "Devel (unstable)", and PuLP 4 also rewrote its result API. For
   reproducible baselines the project pins `pulp>=2.8,<4` (stable CBC 2.10.3 inside the
   wheel) and silences the 3.3 deprecation notices.
2. **Bundled CBC 2.10.3 hangs or crashes with `-threads 1`.** On an 80-node independent set
   it ignored a 10 s time limit for more than 3 minutes and then crashed. The same model
   solves to proven optimality in about 1 s without the flag. CBC is single-threaded by
   default, so `threads` is now only passed when explicitly set above 1. A regression test
   covers this.
3. **CP-SAT with one worker was weak by default.** With the default linearization level it
   timed out on 100-150-node instances and missed the optimum (476 vs 468). With
   `linearization_level=2` it proves every tested instance up to 300 nodes in under 0.6 s
   and stays deterministic. A regression test covers this.

## Validation

| Check | Result |
|---|---|
| CP-SAT, CBC vs brute force on 9 synthetic instances (both kinds; ER/regular/BA; integer and float weights) | Identical optima, all proven optimal |
| Hypothesis: CP-SAT vs enumeration (60 random graphs) and CBC vs enumeration (20) | Agree (CP-SAT within its documented rounding bound) |
| All solvers on real fixture instances (P1 Starlink 16-qubit, P2 docking) | Exact solvers agree with brute force; heuristics feasible with ratio ≤ 1 |
| Simulated annealing on small instances (n ≤ 16) | Reaches the optimum on all of them |
| Greedy | VC solutions are minimal; MIS solutions are maximal; the GWMIN bound holds on 5 random graphs |
| Gurobi (with the optional extra installed) | Matches CP-SAT/CBC: 468 (150-node VC), 175 (80-node MIS) |
| Time-limited runs | Report `timeout` (not proven) with valid bounds |
| Determinism | CP-SAT, seeded greedy and annealing reproduce bit-for-bit |

## Scale reference (single core, dev laptop)

| Instance | CP-SAT | CBC | Gurobi | Greedy | SA (numpy) |
|---|---|---|---|---|---|
| VC, ER n=150 | 468 proven, 0.2 s | 468 proven, 0.6 s | 468 proven, 0.1 s | 481 | 490 |
| VC, BA n=300 | 740 proven, 0.1 s | 740 proven, 0.4 s | — | — | — |
| MIS, ER n=80 | 175 proven, 0.1 s | 175 proven, 1.8 s | 175 proven, 0.2 s | 160 | 175 |
| MIS, ER n=200 (hard) | 373, bound 429 (30 s) | 368 (30 s) | 373, bound 392 (10 s) | — | — |

QAOA instances are at most ~24 qubits, where every exact solver proves optimality in
milliseconds. So the comparison measures solution quality and resource use, not whether a
classical optimum is available.

## CLI

```bash
python -m cli solvers [--json]
python -m cli solve <instance> --solver cpsat --set time_limit_s=10
python -m cli solve <instance> --compare [--solvers brute_force cpsat greedy] [--seed 3] [--out cmp.json]
```
