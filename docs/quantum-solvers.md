# Quantum solvers (QAOA)

This note covers `backend/core/solvers/quantum/` (Phase 5): how QAOA is implemented,
which backends and variants exist, how correctness was established, and the problems found
on the way.

## Solvers

All three share one engine and the `Solver` interface from Phase 4. They differ only in
config defaults, so any combination is a config away.

| Name | What changes | Reference |
|---|---|---|
| `qaoa` | Vanilla: minimizes ⟨E⟩ | Farhi et al. 2014 |
| `cvar_qaoa` | Minimizes the mean of the best α fraction of outcomes (α = 0.25 by default) | Barkoutsos et al. 2020 |
| `warm_start_qaoa` | Initial state and mixer biased by the LP relaxation (ε = 0.25) | Egger et al. 2021 |

## Engine

1. **Hamiltonian.** The penalty QUBO's Ising form, divided by its largest coefficient, so
   angles live on a problem-independent scale. Reported energies are always in QUBO units.
2. **Initial angles** (`init`):
   - `linear_ramp` (TQA, the default): γ_k = s_k·Δt and **β_k = −(1−s_k)·Δt** (see "Issues"
     for why β is negative);
   - `random`;
   - `interp`: layer-by-layer parameter transfer (Zhou et al. 2020), optimizing p = 1, 2, …
     and starting each depth from the previous optimum;
   - `fixed`: user-supplied angles.
3. **Optimizers:** COBYLA (default), L-BFGS-B (exact objectives), and SPSA (shot-noise and
   hardware robust; seeded, with Spall's gains). The best *evaluated* point is returned.
4. **Restarts and seeding:** `n_restarts` independent runs. One base seed fans out to
   initialization, each restart's optimizer, simulator, transpiler and final sampling, so
   runs reproduce bit for bit.
5. **Extraction:** `final_shots` samples are drawn from the final distribution. The
   solution is the best *feasible* sample; also reported are the most probable bitstring
   and the success probability (mass on ground states).
6. **Recorded per run:** feasible probability, ⟨E⟩, CVaR, the top-k distribution, the trace
   of every objective evaluation, and the optimal angles.

## Backends (`backend`)

| Backend | Execution | Used for |
|---|---|---|
| `statevector` | NumPy simulator, exact probabilities | Depth/variant/optimizer/scaling studies (E1-E5, E8) |
| `aer` | Qiskit Aer, ideal shots | Shot-noise effects |
| `aer_noisy` | Aer + depolarizing (`p1`, `p2`) + readout noise | Noise study (E6) |
| `fake_backend` | Aer + an IBM device's calibrated noise model, on its coupling map | Realistic device simulation |
| `ibm_runtime` | Qiskit Runtime sampler on IBM hardware; a `fake_*` device name runs the same code path locally | Hardware check (E7) |

`optimize_on="statevector"` optimizes the angles exactly and only samples the final circuit
on the chosen backend. This is the default for `ibm_runtime`, so a hardware run is a single
job. IBM credentials come from `IBM_QUANTUM_TOKEN` and are handed to the solver object,
never stored in its recorded config.

**Why a NumPy simulator?** For a diagonal cost Hamiltonian, QAOA needs no general circuit
simulation. The cost layer is an elementwise phase on the precomputed energy vector, and
the mixer is a 2×2 rotation along each qubit axis: O(p·n·2ⁿ) per evaluation, with no
circuit construction or transpilation inside the optimizer loop. The Qiskit circuit is
still built: for resource metrics and for every sampling backend.

**Resource metrics (Q-08)**, reported for every run:

- *logical* compilation (all-to-all, `{rz, sx, x, cx}`): each RZZ is 2 CX, so 2·|E|·p
  two-qubit gates;
- *target* compilation (device native gates + routing SWAPs). For example, a 7-qubit
  instance at p = 2 needs 28 CX logically but 46 ECR on FakeBrisbane's heavy-hex layout
  (depth 121).

Also recorded: function evaluations and total shots.

## Validation (Q-10)

| Check | Result |
|---|---|
| p = 1 expectation vs the closed-form MaxCut formula (Wang et al. 2018, with triangle terms) on C6, K4, Petersen, G(9, 0.4) | Agree to ≤ 1e-10 (5e-15 observed) |
| NumPy simulator vs Qiskit `Statevector` on our circuits, standard and warm-start mixers, p = 1 and 3 | Agree to ≤ 1e-12 |
| Warm start with all θ = π/2 | Identical to standard QAOA |
| Brute-force optimal bitstrings vs QAOA distribution (full 256-state distribution) | Probability mass matches the reported success probability exactly, confirming bit order end to end |
| QAOA vs random guessing (3 MIS instances, p = 1) | Lower ⟨E⟩ than the uniform mean, and higher success probability than random |
| Depth p = 1 → 4 | ⟨E⟩ decreases monotonically; success probability rises (0.024 → 0.102) |
| Aer (20k shots) vs exact | ⟨E⟩ within 3 %, feasible probability within 0.02 |
| Noise (same optimized angles) | ⟨E⟩ rises toward the uniform mean; feasible and success probabilities drop |
| Determinism | Same seed gives an identical distribution (statevector and the IBM local mode) |

## Issues found and fixed

1. **Linear-ramp β had the wrong sign.** With this project's mixer `exp(−iβΣX)`, the
   adiabatic path starting from `H_M = −ΣX` (whose ground state is |+⟩ⁿ) gives β < 0. With
   positive β, COBYLA started in the wrong basin: on a test instance p = 3 converged to
   ⟨E⟩ = 45.9, worse than p = 1 (37.0). After the fix ⟨E⟩ falls monotonically with depth
   on every instance tested. A regression test guards this. Random initialization now also
   samples both β signs.
2. **qiskit-ibm-runtime 0.50 deprecated `SamplerV2`.** Migrated to the client-side
   `executor_sampler.Sampler`, which supports the same local fake-device mode (with a
   fallback for older versions).
3. **Importing the solvers pulled in the orbital engine** (~4 s) through
   `core.problems.__init__`. Package exports are now resolved lazily (PEP 562), which
   matters for benchmark worker start-up.
4. **Exact distributions materialized all basis states** (400 MB at 24 qubits). States are
   now implicit in the index; only top-k and sampled rows are built.

## Hardware / E7 workflow (Q-12)

```bash
python scripts/ibm_run.py                                   # dry run on fake_brisbane (offline)
python scripts/ibm_run.py --real --device ibm_brisbane      # one job on hardware
```

The script optimizes on the exact simulator, then samples the same circuit on three
targets:

- the ideal distribution;
- the device's noisy Aer model;
- the device itself (or its local twin).

It reports approximation ratio, success and feasible probabilities, circuit resources, and
the total-variation distance between distributions. In the dry run, the noisy simulation
and the "device" agree to TV 0.004 (same noise model), and both are TV 0.11 from ideal.

## Limits

- The statevector backend is capped at 22 qubits by default (`max_qubits`, ≤ 26). Memory
  is about 32·2ⁿ bytes.
- Success probability needs the ground-state energy, which comes from full enumeration
  (n ≤ 24).
- L-BFGS-B uses finite differences: use it with exact objectives, not shots.
- The default `maxiter=200` is per optimization run. COBYLA reaches it at p ≥ 2, so depth
  studies should raise it.
