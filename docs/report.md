# QAOA for orbital scheduling: a benchmark on real conjunction data

*Project report (R-06). Results section: quick profile (preliminary); see §5 for scope.*

## Abstract

We turn real orbital data into two discrete scheduling problems: collision-avoidance
maneuver selection, formulated as weighted minimum vertex cover, and docking port and
time-slot assignment, formulated as weighted maximum independent set. We then benchmark the
Quantum Approximate Optimization Algorithm (QAOA) and two variants (CVaR-QAOA and warm-start
QAOA) against exact and heuristic classical solvers. Conflict graphs come from SGP4
propagation and conjunction screening of public CelesTrak element sets. Each instance is
encoded as a QUBO / Ising Hamiltonian with a validated penalty and solved on an exact
state-vector simulator, on noisy simulators and on fake IBM device models. We report quality
(approximation ratios, probability of sampling an optimal solution), cost and noise
sensitivity across eight experiments, with instance-level bootstrap confidence intervals.

**Preliminary results (quick profile: 4,896 runs, ≤ 14 qubits, 8 instances per size, 3
seeds).** QAOA quality rises steadily with depth: the expected approximation ratio of a
sample goes from 0.43 at p = 1 to 0.69 at p = 5. Warm-start QAOA beats vanilla QAOA on both
success probability and expected ratio. CVaR-QAOA trades expected ratio for success
probability. Exact solvers return proven optima in milliseconds at every size studied.
QAOA's simulation cost grows about 1.2× per qubit. Real conjunction graphs are more
clustered than random controls, but QAOA is not clearly better or worse on them. Noise
halves the success probability at 2–5 % two-qubit error, and a QUBO penalty just at the
feasibility bound maximizes QAOA's success probability at the cost of feasibility.

## 1. Problems

**P1 — collision-avoidance maneuver selection.** Screening a catalogue over a time window
gives conjunction events between pairs of objects. Each object is a vertex; each conjunction
pair is an edge. Choosing which satellites maneuver so that every conjunction is resolved
(at least one party moves), at minimum total cost, is a **weighted minimum vertex cover**:

  min Σᵢ wᵢ xᵢ  subject to  xᵢ + xⱼ ≥ 1 for every edge (i, j),  x ∈ {0, 1}ⁿ.

A vertex's weight is its maneuver cost. The synthetic but structured cost model multiplies a
mass class (station 20, visiting vehicle 8, payload 3, constellation satellite 1), an
altitude factor from the mean motion, and a seeded ±20 % fuel jitter. Non-maneuverable
objects (debris) force their counterpart to move.

**P2 — docking port and time-slot scheduling.** Each candidate (vehicle, port, start slot)
is a vertex weighted by priority and earliness. Edges join options that cannot coexist: the
same vehicle twice, the same port with overlapping occupancy plus turnaround, or corridor
separation conflicts. Arrival slots must satisfy lighting and ground-contact windows
computed from the real ISS orbit. Picking the best compatible set is a **weighted maximum
independent set**.

**QUBO encoding.** Constraints become quadratic penalties, for example P·(1 − xᵢ)(1 − xⱼ)
per edge for vertex cover. Every QUBO minimizer is feasible exactly when the penalty P
exceeds the largest weight, so P = k · maxᵢ wᵢ with k = 2 by default. Experiment E8 sweeps
k from 0.5 to 8. The QUBO maps to an Ising Hamiltonian H_C = Σ hᵢ Zᵢ + Σ Jᵢⱼ ZᵢZⱼ + c.

## 2. Data and instances

Element sets come from CelesTrak's GP API and are stored as immutable, hashed, dated
snapshots. Propagation uses vectorized SGP4. Screening runs on a 30 s grid with an altitude
pre-filter and TCA refinement. Collision probability uses an assumed covariance (1 km plus
1 km/day). Persistent co-orbiting pairs within a constellation shell are excluded.

All experiments draw from one **instance library** (`configs/library.yaml`) built only from
committed snapshots:

- **P1:** BFS subgraphs of the conflict graph of a 120-satellite Starlink shell sample
  (72 h window, 25 km threshold), 24 per size, n = 6–24.
- **P2:** 2–5 synthetic visiting vehicles with ISS lighting, n = 8–20.
- **Controls:** Erdős–Rényi (p = 0.3), 3-regular and Barabási–Albert (m = 2) vertex-cover
  graphs at the P1 sizes, and Erdős–Rényi independent-set graphs.

## 3. Solvers

| Family | Solver | Notes |
|---|---|---|
| Exact | CP-SAT (OR-Tools) | ground truth; cross-checked by brute force up to 16 qubits |
| Exact | CBC (PuLP) | second exact baseline |
| Heuristic | greedy | degree/weight ratio, local polish |
| Heuristic | simulated annealing | 100 reads × 1,000 sweeps |
| Quantum | QAOA | p layers; COBYLA by default; linear-ramp (TQA) initialization |
| Quantum | CVaR-QAOA | optimizes the mean of the best α fraction of outcomes (α ∈ {0.1, 0.25, 0.5}) |
| Quantum | warm-start QAOA | initial state and mixer from the LP relaxation (Egger et al. 2021) |

QAOA prepares |γ, β⟩ = Πₖ U_M(βₖ) U_C(γₖ) |ψ₀⟩. It is simulated exactly in NumPy: the cost
unitary is a phase on the precomputed energy vector, and the mixer is applied one qubit at a
time, at O(n·2ⁿ) per layer. It has also been checked against Qiskit circuits. Noisy runs use
Qiskit Aer with depolarizing and readout noise, or with fake IBM device models (calibrated
noise, coupling map, routing). The reported solution is the best feasible bitstring among
the final samples.

## 4. Metrics and statistics

- **Approximation ratio** r = C*/C (minimization) or C/C* (maximization); infeasible results
  score 0. C* comes from CP-SAT.
- **Best-of-shots ratio** is r of the reported solution. At simulable sizes the 4,096 final
  shots cover the low-energy states, so this saturates at 1.
- **Expected ratio** is E_x~|ψ|²[r(x)], the quality of *one* sample, computed exactly over the
  state. This is the main QAOA quality measure.
- **Success probability:** the probability mass on constrained-optimal bitstrings.
- **Feasibility rate:** the probability mass on feasible bitstrings.
- **Energy gap:** (⟨H⟩ − E₀)/(Ē − E₀), where 0 is the ground state and 1 is a uniform guess.
- **Cost:** objective evaluations, two-qubit gates and depth, plus wall time. QAOA wall time
  is simulation time.

Means are reported with 95 % **cluster-bootstrap** CIs over instances, since seeds of one
instance are correlated. Comparisons use **paired per-instance differences** where the same
instances were used, and an unpaired bootstrap otherwise. A difference is called a
difference only when its CI excludes 0. Every number below is generated from stored results
by `core/benchmark/findings.py` (§7).

## 5. Experiments

| ID | Question | Design (full profile) |
|---|---|---|
| E1 | Depth | QAOA p = 1..5 on 20 P1 instances × sizes 8/10/12 × 5 seeds |
| E2 | Variants | vanilla vs CVaR (3 α) vs warm start at p = 2, 3; P1 (10, 12) + P2 (12) |
| E3 | Scaling | all solvers, P1 sizes 6–24 (QAOA ≤ 20) and P2 sizes 8–20 |
| E4 | Optimizer | COBYLA / SPSA / L-BFGS-B × linear-ramp / random / INTERP, p = 3 |
| E5 | Structure | real P1 vs ER / regular / BA at equal sizes, p = 1..3 |
| E6 | Noise | two-qubit error 0–5 % (SPSA, 2,000 shots) vs ideal and the FakeBrisbane model |
| E7 | Hardware | one optimized circuit sampled ideal vs noisy sim vs device |
| E8 | Penalty | k ∈ {0.5, 0.9, 1.1, 1.5, 2, 4, 8} on P1 and ER independent set |

**Scope of the numbers below.** The numbers in §6 come from the **quick** profile (`docs/findings/quick/`): 4,896 runs,
at most 8 instances per size, 3 seeds, sizes up to 14 qubits, ≤ 200 optimizer iterations.
They are preliminary. The full profile (20 instances × 5 seeds, up to 20 qubits for QAOA,
about 110 CPU-hours) runs with `make experiments PROFILE=full`; regenerate the findings and
update this section from `docs/findings/full/findings.json`. E7 is a dry run on fake
devices unless a hardware run was made.

## 6. Results

All intervals are 95 % cluster-bootstrap CIs over instances. Δ is a paired per-instance
difference. Figures are in `docs/findings/quick/figures/`.

### 6.1 Depth (E1)

![E1](findings/quick/figures/e1_expected_ratio_vs_p.png)

| p | 1 | 2 | 3 | 4 | 5 |
|---|---|---|---|---|---|
| expected ratio (all sizes) | 0.429 | 0.569 | 0.618 | 0.651 | 0.686 |

From p = 1 to 5, the expected ratio improves by **+0.257 [+0.233, +0.281]** and success
probability by **+7.0 pp [+4.9, +9.5]**, on 100 % of instances. Each layer adds about 40
two-qubit gates. The *best-of-shots* ratio is 1.000 at every depth: 4,096 shots cover the
low-energy states of a ≤ 12-qubit problem, so that metric cannot separate depths. This is
why the expected ratio is the headline QAOA metric (§4).

### 6.2 Variants (E2)

![E2](findings/quick/figures/e2_success_probability_by_variant.png)

| vs vanilla at equal p | Δ success | Δ expected ratio |
|---|---|---|
| warm start, p = 2 | **+3.2 pp** | **+0.055** |
| warm start, p = 3 | **+4.5 pp** | **+0.067** |
| CVaR α = 0.25, p = 3 | **+2.2 pp** | **−0.075** |
| CVaR α = 0.5, p = 3 | **+2.0 pp** | **−0.031** |
| CVaR α = 0.1, p = 3 | +0.9 pp (n.s.) | **−0.150** |

(Bold: CI excludes 0.) **Warm start is the only variant that improves both metrics.** CVaR
moves probability onto the very best outcomes, so success rises, but the average sample
gets worse, and more so the smaller α is. The best variant overall is warm start at p = 3
(success 10.0 % [6.7, 13.3]).

### 6.3 Scaling (E3)

![E3](findings/quick/figures/e3_wall_time_s_vs_n.png)

Up to 14 qubits CP-SAT and CBC are always optimal, in milliseconds (CP-SAT about 7 ms at
n = 14). Simulated annealing and greedy also reach ratio ≈ 1.0. At n = 14 QAOA's expected
ratio is 0.53 (vanilla, p = 3) and 0.63 (warm start) on P1, and 0.55 / 0.56 on P2.
Simulated QAOA time grows about 1.2× per added qubit (6.9 s per run at n = 14), the
exponential cost of the state vector. Classical times are flat at these sizes. P2 docking
instances behave like P1.

### 6.4 Optimizer and initialization (E4)

L-BFGS-B with the linear-ramp (TQA) initialization is best (success 1.6 % [1.0, 2.3],
expected ratio 0.61 [0.57, 0.65] at p = 3, n = 10–12). L-BFGS-B with any initialization,
and COBYLA with INTERP, beat COBYLA with linear ramp. SPSA, built for noisy objectives, is
lowest with the structured initializations (0.7 % with linear ramp or INTERP). With random
initialization it is on par with COBYLA (1.1 % vs 0.9 %), so its weakness here is mostly in
refining a good starting point.

### 6.5 Real vs random structure (E5)

![E5](findings/quick/figures/e5_expected_ratio_by_source.png)

Real P1 conflict graphs are more clustered (0.58) than Erdős–Rényi (0.24), 3-regular (0.20)
and Barabási–Albert (0.51) graphs of the same size. Success probability is **not clearly
different** from any control. The expected ratio is higher than on BA graphs (+0.063
[+0.025, +0.105]) and lower than on 3-regular graphs (−0.045 [−0.076, −0.015]). Real
instances also have near-uniform costs (weight CV 0.12 vs 0.48), a confounder the structure
table reports. Nothing here suggests that real conjunction structure is especially easy or
hard for QAOA.

### 6.6 Noise (E6)

![E6](findings/quick/figures/e6_success_probability_vs_noise.png)

At p = 2 the ideal success probability is 8.0 % (6 qubits) and 2.7 % (8 qubits). With
SPSA on sampled energies it halves at 5 % two-qubit error (n = 6) and at 2 % (n = 8): larger
instances degrade faster because their circuits have more two-qubit gates. The calibrated
FakeBrisbane model (angles optimized ideally, sampled on the device model) keeps 6.3 % and
1.7 %.

### 6.7 Hardware check (E7, dry run)

The same optimized circuits were sampled on fake Eagle (`fake_brisbane`) and Heron
(`fake_torino`) devices. The 6-qubit P1 circuits route to 33–53 two-qubit gates and keep
about 80 % of the ideal success probability. The 8-qubit P2 circuit routes to about 250
two-qubit gates and keeps only 42 % (Brisbane) to 54 % (Torino). This is a dry run: the
"device" shares the noisy simulator's model. The real-hardware comparison is one command
away (`make experiments-hardware`).

### 6.8 Penalty (E8)

![E8](findings/quick/figures/e8_success_probability_vs_penalty.png)

| multiplier k | 0.5 | 0.9 | 1.1 | 1.5 | 2 | 4 | 8 |
|---|---|---|---|---|---|---|---|
| QAOA success | 11.2 % | **12.7 %** | 10.1 % | 5.9 % | 3.2 % | 1.0 % | 0.6 % |
| QAOA feasible mass | 18.5 % | 59.0 % | 72.1 % | 83.0 % | 89.6 % | 95.1 % | 96.7 % |
| SA returns feasible | 37.5 % | 95.8 % | 100 % | 100 % | 100 % | 100 % | 100 % |

The penalty is a real trade-off for QAOA. Larger k concentrates the state on feasible
assignments but compresses the objective differences between them, so success probability
falls 20-fold from k = 0.9 to 8. Just below the bound (k = 0.9) success peaks while 41 % of
the probability mass is infeasible. Simulated annealing instead fails abruptly below the
bound (37.5 % feasible at k = 0.5). The common default k = 2 costs QAOA about three quarters
of its success probability compared with k ≈ 1.

## 7. Discussion

- **Where QAOA stands.** On these instances (≤ 14 qubits here, ≤ 20 in the full profile)
  classical exact solvers are optimal and orders of magnitude faster. That is expected:
  vertex cover and independent set of this size are easy for modern MIP and CP solvers. The
  study measures how QAOA's *solution quality* depends on depth, variant, optimizer,
  structure, noise and encoding, not whether it wins.
- **What helps QAOA.** Depth (monotone gains to p = 5), warm starts from the LP relaxation
  (the only variant better on both metrics), gradient-based optimization with an
  annealing-like initialization, and a penalty close to the feasibility bound.
- **What hurts.** Two-qubit error and routing overhead. Success probability halves at a few
  percent two-qubit error, and an 8-qubit docking circuit already needs about 250 two-qubit
  gates on heavy-hex hardware. Large default penalties flatten the landscape.
- **Measurement matters.** Best-of-N sampling hides all of this at small sizes, because
  every configuration "finds the optimum". Distribution-level metrics (expected ratio,
  success probability) are needed to compare QAOA settings honestly.
- **Real data.** Real conjunction graphs differ structurally from random graphs (clustered
  co-orbital groups), but at these sizes that does not change QAOA's difficulty in a
  consistent direction. Their near-uniform costs make them closer to unweighted vertex cover.

## 8. Limitations

The main caveats are listed here; see [limitations.md](limitations.md) for the full list.

- Public TLEs give conflict graphs, not operational decisions, and Pc is illustrative.
- The P2 port model is illustrative and its vehicles are synthetic.
- Simulations stop at 20 qubits, where CP-SAT is instantaneous; no advantage claim is possible
  or intended.
- QAOA results depend on fixed optimizer budgets and simple initializations.
- Instances of one size overlap (subgraphs of one conflict graph), so CIs are somewhat
  optimistic.

## 9. Reproducibility

```bash
make library && make experiments PROFILE=full && make findings PROFILE=full
```

The library is verified by its committed `index.json` of content ids. Every result directory
stores its config hash, library versions, platform and git commit. See
[reproduce.md](reproduce.md).

## References

- E. Farhi, J. Goldstone, S. Gutmann, *A Quantum Approximate Optimization Algorithm*, arXiv:1411.4028 (2014).
- P. Kl. Barkoutsos et al., *Improving Variational Quantum Optimization using CVaR*, Quantum 4, 256 (2020).
- D. J. Egger, J. Mareček, S. Woerner, *Warm-starting quantum optimization*, Quantum 5, 479 (2021).
- L. Zhou et al., *Quantum Approximate Optimization Algorithm: Performance, Mechanism, and Implementation on Near-Term Devices*, PRX 10, 021067 (2020).
- S. H. Sack, M. Serbyn, *Quantum annealing initialization of the QAOA*, Quantum 5, 491 (2021).
- A. Lucas, *Ising formulations of many NP problems*, Front. Phys. 2, 5 (2014).
- D. A. Vallado, P. Crawford, R. Hujsak, T. S. Kelso, *Revisiting Spacetrack Report #3*, AIAA 2006-6753.
