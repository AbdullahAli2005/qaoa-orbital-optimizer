# Findings — experiment suite (quick profile)

_Generated 2026-12-05 13:11 UTC by `python -m cli bench suite findings --profile quick`._

**Preliminary.** The `quick` profile subsamples the full design (at most 8 instances per size, 3 seeds, up to 14 qubits, at most 200 optimizer iterations). Treat numbers as indicative; run `make experiments PROFILE=full` for the reportable results.

Statistics: means with 95 % cluster-bootstrap CIs over instances; comparisons are paired per instance where possible and called a difference only when the CI excludes zero. Approximation ratio = found/optimal for maximization, optimal/found for minimization (infeasible = 0); success probability = probability mass on optimal bitstrings.

## Summary

- **E1 Depth sweep.** Deeper QAOA helps: expected approximation ratio p=1->5 +0.257 [+0.233, +0.281], success probability +7.00 pp [+4.87, +9.51] (best p: 5 for ratio, 5 for success).
- **E2 Variant comparison.** Best variant by success probability: warm-p3 (10.0% [6.7%, 13.3%]). Significantly above vanilla at equal depth: cvar0.25-p2, cvar0.5-p2, warm-p2, cvar0.25-p3, cvar0.5-p3, warm-p3; below: none.
- **E3 Scaling (P1).** Up to 14 qubits the exact solvers stay optimal and fast; QAOA's expected ratio is 0.531 (qaoa-p3, n=14), 0.626 (warm-p3, n=14) while its simulation cost grows exponentially.
- **E3b Scaling (P2).** Up to 14 qubits the exact solvers stay optimal and fast; QAOA's expected ratio is 0.550 (qaoa-p3, n=14), 0.560 (warm-p3, n=14) while its simulation cost grows exponentially.
- **E4 Optimizer and initialization.** Best combination: L-BFGS-B-linear_ramp (success 1.6% [1.0%, 2.3%]); significantly better than COBYLA-linear_ramp: COBYLA-interp, L-BFGS-B-interp, L-BFGS-B-linear_ramp, L-BFGS-B-random.
- **E5 Real vs random structure.** Real vs random graphs at equal size - success probability: not clearly different from any control; expected approximation ratio: real is higher than barabasi-albert and lower than regular (others not clearly different). Real conflict graphs are more clustered (clustering 0.58 vs 0.20-0.51 for the controls).
- **E6 Noise.** Noise: n=6: ideal success 8.0%; halved at two-qubit error 0.05; FakeBrisbane model 6.3%. n=8: ideal success 2.7%; halved at two-qubit error 0.02; FakeBrisbane model 1.7%.
- **E7 Hardware sanity check.** Dry run on local fake devices: the device keeps 69.8% of the ideal success probability on average; total-variation distance noisy-sim vs device 0.000, ideal vs device 0.212.
- **E8 Penalty sensitivity.** QAOA success probability peaks at multiplier 0.9 (12.7% [10.1%, 15.9%]). QAOA's feasible probability mass rises with the multiplier, from 18.5% at x0.5 to 96.7% at x8.

## E1 — Depth sweep

*How do approximation ratio and success probability change with QAOA depth p = 1..5?*

Setup: 24 instances (sizes 8, 10, 12), seeds [0, 1, 2], 384 runs (0 failed), config `25d31a11194fc31a`, 14 s.

**Findings**

- Mean expected approximation ratio goes from 0.429 [0.408, 0.449] at p=1 to 0.686 [0.655, 0.716] at p=5; paired per instance the change is +0.257 [+0.233, +0.281] (an improvement, better on 100.0% of instances). Best depth on average: p=5.
- Mean success probability goes from 0.8% [0.5%, 1.0%] at p=1 to 7.8% [5.4%, 10.5%] at p=5; paired per instance the change is +7.00 pp [+4.87, +9.51] (an improvement, better on 100.0% of instances). Best depth on average: p=5.
- Circuit cost grows linearly with depth: about 40 more two-qubit gates per layer (mean over sizes).
- The best-of-shots approximation ratio (best feasible of the final samples) is 1.000 at p=1, 1.000 at p=2, 1.000 at p=3, 1.000 at p=4, 1.000 at p=5: at these sizes the shots cover the low-energy states, so it cannot discriminate depths; the expected ratio and success probability measure the quantum state itself.

![e1_expected_ratio_vs_p](figures/e1_expected_ratio_vs_p.png)
![e1_success_probability_vs_p](figures/e1_success_probability_vs_p.png)
![e1_gates_vs_p](figures/e1_gates_vs_p.png)

<details><summary>Expected approximation ratio by depth and size</summary>

| p | n_qubits | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| 1 | 8 | 0.471 [0.453, 0.493] | 8 |
| 1 | 10 | 0.428 [0.407, 0.451] | 8 |
| 1 | 12 | 0.387 [0.355, 0.423] | 8 |
| 2 | 8 | 0.616 [0.593, 0.643] | 8 |
| 2 | 10 | 0.566 [0.527, 0.604] | 8 |
| 2 | 12 | 0.526 [0.470, 0.584] | 8 |
| 3 | 8 | 0.667 [0.638, 0.698] | 8 |
| 3 | 10 | 0.614 [0.571, 0.655] | 8 |
| 3 | 12 | 0.571 [0.514, 0.633] | 8 |
| 4 | 8 | 0.712 [0.664, 0.759] | 8 |
| 4 | 10 | 0.650 [0.610, 0.691] | 8 |
| 4 | 12 | 0.591 [0.547, 0.640] | 8 |
| 5 | 8 | 0.745 [0.701, 0.791] | 8 |
| 5 | 10 | 0.681 [0.645, 0.717] | 8 |
| 5 | 12 | 0.631 [0.592, 0.674] | 8 |

</details>

<details><summary>Success probability by depth and size</summary>

| p | n_qubits | success probability (95% CI) | instances |
|---|---|---|---|
| 1 | 8 | 1.6% [1.4%, 1.9%] | 8 |
| 1 | 10 | 0.5% [0.4%, 0.6%] | 8 |
| 1 | 12 | 0.2% [0.1%, 0.2%] | 8 |
| 2 | 8 | 2.7% [2.1%, 3.3%] | 8 |
| 2 | 10 | 0.8% [0.6%, 1.1%] | 8 |
| 2 | 12 | 0.3% [0.2%, 0.4%] | 8 |
| 3 | 8 | 5.0% [2.9%, 7.5%] | 8 |
| 3 | 10 | 1.8% [1.1%, 2.6%] | 8 |
| 3 | 12 | 0.5% [0.3%, 0.8%] | 8 |
| 4 | 8 | 9.4% [5.9%, 13.7%] | 8 |
| 4 | 10 | 4.0% [2.9%, 5.1%] | 8 |
| 4 | 12 | 1.5% [1.0%, 2.1%] | 8 |
| 5 | 8 | 13.9% [9.5%, 19.1%] | 8 |
| 5 | 10 | 6.6% [5.0%, 8.1%] | 8 |
| 5 | 12 | 2.8% [1.9%, 4.0%] | 8 |

</details>

**Caveats**

- Each depth is optimized from its own initialization with a fixed iteration budget; deeper circuits have more parameters for the same budget.

## E2 — Variant comparison

*Do CVaR-QAOA or warm-start QAOA beat vanilla QAOA at equal depth?*

Setup: 24 instances (sizes 10, 12), seeds [0, 1, 2], 744 runs (0 failed), config `b1e7b9c89d13c024`, 7 s.

**Findings**

- Best variant by success probability: warm-p3 (10.0% [6.7%, 13.3%]). Significantly above vanilla at equal depth: cvar0.25-p2, cvar0.5-p2, warm-p2, cvar0.25-p3, cvar0.5-p3, warm-p3; below: none.

![e2_success_probability_by_variant](figures/e2_success_probability_by_variant.png)
![e2_expected_ratio_by_variant](figures/e2_expected_ratio_by_variant.png)

<details><summary>Success probability by variant (all instances)</summary>

| solver_label | success probability (95% CI) | instances |
|---|---|---|
| cvar0.1-p2 | 4.1% [2.4%, 5.9%] | 24 |
| cvar0.25-p2 | 5.2% [2.6%, 8.1%] | 24 |
| cvar0.5-p2 | 5.1% [2.5%, 8.0%] | 24 |
| vanilla-p2 | 4.8% [2.2%, 7.7%] | 24 |
| warm-p2 | 7.9% [5.2%, 10.7%] | 24 |
| cvar0.1-p3 | 6.3% [4.7%, 8.2%] | 24 |
| cvar0.25-p3 | 7.6% [5.2%, 10.3%] | 24 |
| cvar0.5-p3 | 7.4% [4.7%, 10.4%] | 24 |
| vanilla-p3 | 5.4% [2.8%, 8.4%] | 24 |
| warm-p3 | 10.0% [6.7%, 13.3%] | 24 |

</details>

<details><summary>Expected approximation ratio by variant (all instances)</summary>

| solver_label | expected approximation ratio (95% CI) | instances |
|---|---|---|
| cvar0.1-p2 | 0.438 [0.404, 0.472] | 24 |
| cvar0.25-p2 | 0.519 [0.491, 0.546] | 24 |
| cvar0.5-p2 | 0.541 [0.510, 0.569] | 24 |
| vanilla-p2 | 0.544 [0.519, 0.570] | 24 |
| warm-p2 | 0.599 [0.572, 0.627] | 24 |
| cvar0.1-p3 | 0.436 [0.402, 0.476] | 24 |
| cvar0.25-p3 | 0.512 [0.473, 0.550] | 24 |
| cvar0.5-p3 | 0.556 [0.524, 0.590] | 24 |
| vanilla-p3 | 0.587 [0.561, 0.614] | 24 |
| warm-p3 | 0.654 [0.619, 0.688] | 24 |

</details>

<details><summary>Success probability by source and variant</summary>

| source | solver_label | success probability (95% CI) | instances |
|---|---|---|---|
| p1 | cvar0.1-p2 | 1.3% [0.9%, 1.8%] | 16 |
| p1 | cvar0.1-p3 | 4.2% [3.0%, 5.6%] | 16 |
| p1 | cvar0.25-p2 | 1.0% [0.7%, 1.4%] | 16 |
| p1 | cvar0.25-p3 | 4.1% [2.9%, 5.4%] | 16 |
| p1 | cvar0.5-p2 | 0.8% [0.5%, 1.2%] | 16 |
| p1 | cvar0.5-p3 | 3.4% [2.5%, 4.4%] | 16 |
| p1 | vanilla-p2 | 0.6% [0.4%, 0.8%] | 16 |
| p1 | vanilla-p3 | 1.2% [0.7%, 1.7%] | 16 |
| p1 | warm-p2 | 5.3% [2.6%, 8.5%] | 16 |
| p1 | warm-p3 | 8.0% [4.1%, 12.6%] | 16 |
| p2 | cvar0.1-p2 | 9.7% [7.3%, 11.6%] | 8 |
| p2 | cvar0.1-p3 | 10.5% [7.4%, 13.3%] | 8 |
| p2 | cvar0.25-p2 | 13.6% [9.3%, 17.6%] | 8 |
| p2 | cvar0.25-p3 | 14.7% [10.1%, 18.6%] | 8 |
| p2 | cvar0.5-p2 | 13.6% [9.3%, 17.5%] | 8 |
| p2 | cvar0.5-p3 | 15.5% [10.5%, 19.8%] | 8 |
| p2 | vanilla-p2 | 13.2% [8.9%, 17.2%] | 8 |
| p2 | vanilla-p3 | 13.9% [9.4%, 18.1%] | 8 |
| p2 | warm-p2 | 13.2% [8.9%, 17.2%] | 8 |
| p2 | warm-p3 | 13.9% [9.4%, 18.1%] | 8 |

</details>

<details><summary>Paired difference vs vanilla QAOA at the same depth (per instance, 95% CI)</summary>

| variant | baseline | Δ success |  | Δ ratio |  |
|---|---|---|---|---|---|
| cvar0.1-p2 | vanilla-p2 | -0.68 pp [-1.91, +0.35] | not clearly different | -0.106 [-0.133, -0.080] | lower |
| cvar0.25-p2 | vanilla-p2 | +0.43 pp [+0.30, +0.59] | higher | -0.025 [-0.041, -0.010] | lower |
| cvar0.5-p2 | vanilla-p2 | +0.31 pp [+0.19, +0.47] | higher | -0.003 [-0.018, +0.008] | not clearly different |
| warm-p2 | vanilla-p2 | +3.17 pp [+1.19, +5.44] | higher | +0.055 [+0.025, +0.089] | higher |
| cvar0.1-p3 | vanilla-p3 | +0.89 pp [-0.78, +2.45] | not clearly different | -0.150 [-0.175, -0.120] | lower |
| cvar0.25-p3 | vanilla-p3 | +2.21 pp [+1.49, +3.05] | higher | -0.075 [-0.108, -0.043] | lower |
| cvar0.5-p3 | vanilla-p3 | +2.01 pp [+1.53, +2.50] | higher | -0.031 [-0.059, -0.001] | lower |
| warm-p3 | vanilla-p3 | +4.54 pp [+1.72, +7.81] | higher | +0.067 [+0.031, +0.107] | higher |

</details>

**Caveats**

- CVaR-QAOA optimizes the best alpha-fraction of outcomes, not the expectation; compare it on success probability rather than expected energy.

## E3 — Scaling (P1)

*How do quality and cost scale with problem size, quantum vs classical?*

Setup: 40 instances (sizes 6, 8, 10, 12, 14), seeds [0, 1, 2], 480 runs (0 failed), config `a431f01935bd6918`, 10 s.

**Findings**

- Expected approximation ratio (one sample; deterministic solvers: their solution) at the largest size each solver ran: cpsat 1.000 (n=14), greedy 0.997 (n=14), pulp_cbc 1.000 (n=14), qaoa-p3 0.531 (n=14), simulated_annealing 1.000 (n=14), warm-p3 0.626 (n=14).
- Simulated QAOA time grows about 1.22x (qaoa-p3), 1.19x (warm-p3) per added qubit (exponential state-vector cost), versus 0.97x (cpsat), 1.00x (greedy), 0.84x (pulp_cbc), 1.11x (simulated_annealing) for the classical solvers at these sizes.

![e3_expected_ratio_vs_n](figures/e3_expected_ratio_vs_n.png)
![e3_success_probability_vs_n](figures/e3_success_probability_vs_n.png)
![e3_wall_time_s_vs_n](figures/e3_wall_time_s_vs_n.png)

<details><summary>Expected approximation ratio by solver and size</summary>

| solver_label | n_qubits | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| cpsat | 6 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 8 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 10 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 12 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 14 | 1.000 [1.000, 1.000] | 8 |
| greedy | 6 | 1.000 [1.000, 1.000] | 8 |
| greedy | 8 | 0.998 [0.994, 1.000] | 8 |
| greedy | 10 | 1.000 [1.000, 1.000] | 8 |
| greedy | 12 | 0.997 [0.990, 1.000] | 8 |
| greedy | 14 | 0.997 [0.990, 1.000] | 8 |
| pulp_cbc | 6 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 8 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 10 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 12 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 14 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 6 | 0.733 [0.675, 0.790] | 8 |
| qaoa-p3 | 8 | 0.667 [0.638, 0.698] | 8 |
| qaoa-p3 | 10 | 0.614 [0.571, 0.655] | 8 |
| qaoa-p3 | 12 | 0.571 [0.514, 0.633] | 8 |
| qaoa-p3 | 14 | 0.531 [0.491, 0.567] | 8 |
| simulated_annealing | 6 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 8 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 10 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 12 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 14 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 6 | 0.837 [0.802, 0.874] | 8 |
| warm-p3 | 8 | 0.757 [0.690, 0.824] | 8 |
| warm-p3 | 10 | 0.696 [0.647, 0.745] | 8 |
| warm-p3 | 12 | 0.691 [0.638, 0.733] | 8 |
| warm-p3 | 14 | 0.626 [0.575, 0.678] | 8 |

</details>

<details><summary>Success probability by solver and size</summary>

| solver_label | n_qubits | success probability (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 6 | 12.5% [10.0%, 15.3%] | 8 |
| qaoa-p3 | 8 | 5.0% [2.9%, 7.5%] | 8 |
| qaoa-p3 | 10 | 1.8% [1.1%, 2.6%] | 8 |
| qaoa-p3 | 12 | 0.5% [0.3%, 0.8%] | 8 |
| qaoa-p3 | 14 | 0.2% [0.1%, 0.3%] | 8 |
| simulated_annealing | 6 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 8 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 10 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 12 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 14 | 99.9% [99.7%, 100.0%] | 8 |
| warm-p3 | 6 | 36.5% [16.7%, 54.8%] | 8 |
| warm-p3 | 8 | 21.0% [7.7%, 37.7%] | 8 |
| warm-p3 | 10 | 8.8% [3.0%, 15.3%] | 8 |
| warm-p3 | 12 | 7.1% [2.4%, 11.8%] | 8 |
| warm-p3 | 14 | 3.0% [0.5%, 6.2%] | 8 |

</details>

<details><summary>Wall-time growth (log-linear fit of mean time vs size)</summary>

| solver | sizes | x per qubit | time at largest size |
|---|---|---|---|
| cpsat | 6-14 | 0.972 | 7 ms |
| greedy | 6-14 | 1.004 | 2 ms |
| pulp_cbc | 6-14 | 0.841 | 120 ms |
| qaoa-p3 | 6-14 | 1.221 | 6.9 s |
| simulated_annealing | 6-14 | 1.110 | 1.3 s |
| warm-p3 | 6-14 | 1.187 | 5.5 s |

</details>

<details><summary>Best-of-shots approximation ratio (the reported solution) by solver and size</summary>

| solver_label | n_qubits | best-of-shots approximation ratio (95% CI) | instances |
|---|---|---|---|
| cpsat | 6 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 8 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 10 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 12 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 14 | 1.000 [1.000, 1.000] | 8 |
| greedy | 6 | 1.000 [1.000, 1.000] | 8 |
| greedy | 8 | 0.998 [0.994, 1.000] | 8 |
| greedy | 10 | 1.000 [1.000, 1.000] | 8 |
| greedy | 12 | 0.997 [0.990, 1.000] | 8 |
| greedy | 14 | 0.997 [0.990, 1.000] | 8 |
| pulp_cbc | 6 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 8 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 10 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 12 | 1.000 [1.000, 1.000] | 8 |
| pulp_cbc | 14 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 6 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 8 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 10 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 12 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 14 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 6 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 8 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 10 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 12 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 14 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 6 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 8 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 10 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 12 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 14 | 1.000 [1.000, 1.000] | 8 |

</details>

**Caveats**

- QAOA wall time is classical simulation time, not quantum-hardware time; it measures the cost of this study, not of a quantum computer.

## E3b — Scaling (P2)

*Does the docking problem scale like the collision-avoidance problem?*

Setup: 32 instances (sizes 8, 10, 12, 14), seeds [0, 1, 2], 352 runs (0 failed), config `0def9ad3fcc16924`, 94 s.

**Findings**

- Expected approximation ratio (one sample; deterministic solvers: their solution) at the largest size each solver ran: cpsat 1.000 (n=14), greedy 1.000 (n=14), qaoa-p3 0.550 (n=14), simulated_annealing 1.000 (n=14), warm-p3 0.560 (n=14).
- Simulated QAOA time grows about 1.23x (qaoa-p3), 1.25x (warm-p3) per added qubit (exponential state-vector cost), versus 1.17x (cpsat), 1.19x (greedy), 1.11x (simulated_annealing) for the classical solvers at these sizes.

![e3b_expected_ratio_vs_n](figures/e3b_expected_ratio_vs_n.png)
![e3b_success_probability_vs_n](figures/e3b_success_probability_vs_n.png)
![e3b_wall_time_s_vs_n](figures/e3b_wall_time_s_vs_n.png)

<details><summary>Expected approximation ratio by solver and size</summary>

| solver_label | n_qubits | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| cpsat | 8 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 10 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 12 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 14 | 1.000 [1.000, 1.000] | 8 |
| greedy | 8 | 1.000 [1.000, 1.000] | 8 |
| greedy | 10 | 1.000 [1.000, 1.000] | 8 |
| greedy | 12 | 1.000 [1.000, 1.000] | 8 |
| greedy | 14 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 8 | 0.633 [0.632, 0.635] | 8 |
| qaoa-p3 | 10 | 0.593 [0.571, 0.606] | 8 |
| qaoa-p3 | 12 | 0.574 [0.559, 0.584] | 8 |
| qaoa-p3 | 14 | 0.550 [0.519, 0.576] | 8 |
| simulated_annealing | 8 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 10 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 12 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 14 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 8 | 0.633 [0.632, 0.635] | 8 |
| warm-p3 | 10 | 0.597 [0.573, 0.613] | 8 |
| warm-p3 | 12 | 0.574 [0.558, 0.583] | 8 |
| warm-p3 | 14 | 0.560 [0.529, 0.578] | 8 |

</details>

<details><summary>Success probability by solver and size</summary>

| solver_label | n_qubits | success probability (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 8 | 18.1% [17.0%, 20.2%] | 8 |
| qaoa-p3 | 10 | 16.4% [10.6%, 21.7%] | 8 |
| qaoa-p3 | 12 | 13.9% [9.4%, 18.1%] | 8 |
| qaoa-p3 | 14 | 12.3% [8.4%, 15.9%] | 8 |
| simulated_annealing | 8 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 10 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 12 | 100.0% [100.0%, 100.0%] | 8 |
| simulated_annealing | 14 | 100.0% [100.0%, 100.0%] | 8 |
| warm-p3 | 8 | 18.1% [17.0%, 20.2%] | 8 |
| warm-p3 | 10 | 17.1% [12.1%, 21.7%] | 8 |
| warm-p3 | 12 | 13.9% [9.4%, 18.1%] | 8 |
| warm-p3 | 14 | 13.2% [9.6%, 16.4%] | 8 |

</details>

<details><summary>Wall-time growth (log-linear fit of mean time vs size)</summary>

| solver | sizes | x per qubit | time at largest size |
|---|---|---|---|
| cpsat | 8-14 | 1.172 | 10 ms |
| greedy | 8-14 | 1.191 | 2 ms |
| qaoa-p3 | 8-14 | 1.229 | 8.5 s |
| simulated_annealing | 8-14 | 1.110 | 1.5 s |
| warm-p3 | 8-14 | 1.246 | 6.7 s |

</details>

<details><summary>Best-of-shots approximation ratio (the reported solution) by solver and size</summary>

| solver_label | n_qubits | best-of-shots approximation ratio (95% CI) | instances |
|---|---|---|---|
| cpsat | 8 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 10 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 12 | 1.000 [1.000, 1.000] | 8 |
| cpsat | 14 | 1.000 [1.000, 1.000] | 8 |
| greedy | 8 | 1.000 [1.000, 1.000] | 8 |
| greedy | 10 | 1.000 [1.000, 1.000] | 8 |
| greedy | 12 | 1.000 [1.000, 1.000] | 8 |
| greedy | 14 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 8 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 10 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 12 | 1.000 [1.000, 1.000] | 8 |
| qaoa-p3 | 14 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 8 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 10 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 12 | 1.000 [1.000, 1.000] | 8 |
| simulated_annealing | 14 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 8 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 10 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 12 | 1.000 [1.000, 1.000] | 8 |
| warm-p3 | 14 | 1.000 [1.000, 1.000] | 8 |

</details>

**Caveats**

- QAOA wall time is classical simulation time, not quantum-hardware time; it measures the cost of this study, not of a quantum computer.

## E4 — Optimizer and initialization

*Which classical optimizer and parameter initialization work best for QAOA?*

Setup: 16 instances (sizes 10, 12), seeds [0, 1, 2], 448 runs (0 failed), config `aed8ea3da7dc1b8d`, 595 s.

**Findings**

- Best combination: L-BFGS-B-linear_ramp (success 1.6% [1.0%, 2.3%]); significantly better than COBYLA-linear_ramp: COBYLA-interp, L-BFGS-B-interp, L-BFGS-B-linear_ramp, L-BFGS-B-random.

![e4_success_probability](figures/e4_success_probability.png)
![e4_expected_ratio](figures/e4_expected_ratio.png)
![e4_n_evals](figures/e4_n_evals.png)

<details><summary>Success probability: optimizer x initialization</summary>

| optimizer | init | success probability (95% CI) | instances |
|---|---|---|---|
| COBYLA | interp | 1.3% [0.8%, 1.9%] | 16 |
| COBYLA | linear_ramp | 1.2% [0.7%, 1.7%] | 16 |
| COBYLA | random | 0.9% [0.6%, 1.3%] | 16 |
| L-BFGS-B | interp | 1.6% [1.0%, 2.3%] | 16 |
| L-BFGS-B | linear_ramp | 1.6% [1.0%, 2.3%] | 16 |
| L-BFGS-B | random | 1.4% [0.9%, 2.0%] | 16 |
| SPSA | interp | 0.7% [0.5%, 1.1%] | 16 |
| SPSA | linear_ramp | 0.7% [0.5%, 1.0%] | 16 |
| SPSA | random | 1.1% [0.8%, 1.4%] | 16 |

</details>

<details><summary>Objective evaluations per run by optimizer</summary>

| optimizer | objective evaluations (95% CI) | instances |
|---|---|---|
| COBYLA | 284 [282, 284] | 16 |
| L-BFGS-B | 265 [242, 291] | 16 |
| SPSA | 685 [685, 685] | 16 |

</details>

<details><summary>Paired difference in success probability vs COBYLA-linear_ramp</summary>

| optimizer-init | Δ success |  |
|---|---|---|
| COBYLA-interp | +0.15 pp [+0.04, +0.30] | higher |
| COBYLA-random | -0.21 pp [-0.45, -0.01] | lower |
| L-BFGS-B-interp | +0.41 pp [+0.20, +0.68] | higher |
| L-BFGS-B-linear_ramp | +0.41 pp [+0.20, +0.68] | higher |
| L-BFGS-B-random | +0.27 pp [+0.02, +0.60] | higher |
| SPSA-interp | -0.41 pp [-0.66, -0.20] | lower |
| SPSA-linear_ramp | -0.41 pp [-0.72, -0.14] | lower |
| SPSA-random | -0.03 pp [-0.39, +0.31] | not clearly different |

</details>

**Caveats**

- SPSA is designed for noisy objectives; on the exact simulator gradient-free COBYLA and gradient-based L-BFGS-B are expected to do well.

## E5 — Real vs random structure

*Are real conjunction graphs easier or harder for QAOA than random graphs?*

Setup: 96 instances (sizes 8, 10, 12), seeds [0, 1, 2], 960 runs (0 failed), config `5ba89bb77be83b33`, 413 s.

**Findings**

- Real vs random graphs at equal size - success probability: not clearly different from any control; expected approximation ratio: real is higher than barabasi-albert and lower than regular (others not clearly different). Real conflict graphs are more clustered (clustering 0.58 vs 0.20-0.51 for the controls).

![e5_success_probability_by_source](figures/e5_success_probability_by_source.png)
![e5_expected_ratio_by_source](figures/e5_expected_ratio_by_source.png)

<details><summary>Success probability by graph source and depth</summary>

| source | p | success probability (95% CI) | instances |
|---|---|---|---|
| p1 | 1 | 0.8% [0.5%, 1.0%] | 24 |
| p1 | 2 | 1.3% [0.8%, 1.8%] | 24 |
| p1 | 3 | 2.4% [1.4%, 3.6%] | 24 |
| synthetic:barabasi_albert | 1 | 0.6% [0.4%, 0.9%] | 24 |
| synthetic:barabasi_albert | 2 | 0.9% [0.6%, 1.2%] | 24 |
| synthetic:barabasi_albert | 3 | 1.7% [1.2%, 2.3%] | 24 |
| synthetic:erdos_renyi | 1 | 0.9% [0.6%, 1.3%] | 24 |
| synthetic:erdos_renyi | 2 | 1.8% [1.0%, 2.9%] | 24 |
| synthetic:erdos_renyi | 3 | 4.7% [2.1%, 8.9%] | 24 |
| synthetic:regular | 1 | 1.0% [0.7%, 1.4%] | 24 |
| synthetic:regular | 2 | 1.3% [0.9%, 1.8%] | 24 |
| synthetic:regular | 3 | 1.7% [1.1%, 2.3%] | 24 |

</details>

<details><summary>Expected approximation ratio by graph source and depth</summary>

| source | p | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| p1 | 1 | 0.429 [0.408, 0.449] | 24 |
| p1 | 2 | 0.569 [0.540, 0.597] | 24 |
| p1 | 3 | 0.618 [0.586, 0.647] | 24 |
| synthetic:barabasi_albert | 1 | 0.388 [0.361, 0.416] | 24 |
| synthetic:barabasi_albert | 2 | 0.495 [0.461, 0.528] | 24 |
| synthetic:barabasi_albert | 3 | 0.542 [0.512, 0.573] | 24 |
| synthetic:erdos_renyi | 1 | 0.415 [0.391, 0.437] | 24 |
| synthetic:erdos_renyi | 2 | 0.539 [0.512, 0.563] | 24 |
| synthetic:erdos_renyi | 3 | 0.606 [0.588, 0.622] | 24 |
| synthetic:regular | 1 | 0.488 [0.475, 0.502] | 24 |
| synthetic:regular | 2 | 0.617 [0.597, 0.635] | 24 |
| synthetic:regular | 3 | 0.646 [0.625, 0.666] | 24 |

</details>

<details><summary>Real P1 minus random control (instance means, all depths pooled; unpaired bootstrap)</summary>

| control | metric | real - control | real is |
|---|---|---|---|
| synthetic:barabasi_albert | success probability | +0.41 pp [-0.24, +1.16] | not clearly different |
| synthetic:barabasi_albert | expected approximation ratio | +0.063 [+0.025, +0.105] | higher |
| synthetic:erdos_renyi | success probability | -1.00 pp [-3.00, +0.45] | not clearly different |
| synthetic:erdos_renyi | expected approximation ratio | +0.019 [-0.013, +0.053] | not clearly different |
| synthetic:regular | success probability | +0.16 pp [-0.56, +0.96] | not clearly different |
| synthetic:regular | expected approximation ratio | -0.045 [-0.076, -0.015] | lower |

</details>

<details><summary>Graph structure of the instances (means)</summary>

| source | density | mean_degree | degree_cv | clustering | components | weight_cv |
|---|---|---|---|---|---|---|
| p1 | 0.446 | 3.931 | 0.446 | 0.584 | 1.000 | 0.120 |
| synthetic:barabasi_albert | 0.362 | 3.178 | 0.523 | 0.515 | 1.000 | 0.479 |
| synthetic:erdos_renyi | 0.291 | 2.600 | 0.446 | 0.235 | 1.458 | 0.479 |
| synthetic:regular | 0.345 | 3.000 | 0.000 | 0.196 | 1.000 | 0.479 |

</details>

**Caveats**

- Real instances differ from the controls in more than topology: P1 costs are near-uniform (low weight variation) while the controls use uniform random weights; see the structure table.

## E6 — Noise

*How fast does QAOA degrade with two-qubit error rate and on a device model?*

Setup: 16 instances (sizes 6, 8), seeds [0, 1, 2], 352 runs (0 failed), config `a582f77defbb1fb1`, 2441 s.

**Findings**

- n=6: ideal success 8.0%; halved at two-qubit error 0.05; FakeBrisbane model 6.3%.
- n=8: ideal success 2.7%; halved at two-qubit error 0.02; FakeBrisbane model 1.7%.

![e6_success_probability_vs_noise](figures/e6_success_probability_vs_noise.png)
![e6_feasibility_rate_vs_noise](figures/e6_feasibility_rate_vs_noise.png)
![e6_expected_ratio_vs_noise](figures/e6_expected_ratio_vs_noise.png)

<details><summary>Success probability vs two-qubit error rate</summary>

| p2 | n_qubits | success probability (95% CI) | instances |
|---|---|---|---|
| 0.0 | 6 | 6.6% [6.0%, 7.2%] | 8 |
| 0.0 | 8 | 2.1% [1.7%, 2.6%] | 8 |
| 0.005 | 6 | 6.1% [5.5%, 6.7%] | 8 |
| 0.005 | 8 | 1.9% [1.5%, 2.3%] | 8 |
| 0.01 | 6 | 5.7% [5.1%, 6.4%] | 8 |
| 0.01 | 8 | 1.6% [1.3%, 2.1%] | 8 |
| 0.02 | 6 | 4.9% [4.3%, 5.6%] | 8 |
| 0.02 | 8 | 1.3% [0.9%, 1.7%] | 8 |
| 0.05 | 6 | 3.5% [2.9%, 4.1%] | 8 |
| 0.05 | 8 | 0.8% [0.5%, 1.0%] | 8 |

</details>

<details><summary>Feasible probability mass vs two-qubit error rate</summary>

| p2 | n_qubits | feasible probability mass (95% CI) | instances |
|---|---|---|---|
| 0.0 | 6 | 83.7% [82.0%, 85.3%] | 8 |
| 0.0 | 8 | 76.2% [73.3%, 79.2%] | 8 |
| 0.005 | 6 | 77.8% [76.0%, 79.6%] | 8 |
| 0.005 | 8 | 69.8% [67.4%, 72.7%] | 8 |
| 0.01 | 6 | 74.0% [71.7%, 76.2%] | 8 |
| 0.01 | 8 | 62.9% [59.2%, 66.7%] | 8 |
| 0.02 | 6 | 64.0% [60.7%, 67.1%] | 8 |
| 0.02 | 8 | 52.1% [48.2%, 56.2%] | 8 |
| 0.05 | 6 | 47.9% [42.1%, 53.4%] | 8 |
| 0.05 | 8 | 32.4% [26.7%, 38.0%] | 8 |

</details>

<details><summary>Expected approximation ratio vs two-qubit error rate</summary>

| p2 | n_qubits | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| 0.0 | 6 | 0.605 [0.547, 0.658] | 8 |
| 0.0 | 8 | 0.529 [0.505, 0.557] | 8 |
| 0.005 | 6 | 0.562 [0.512, 0.609] | 8 |
| 0.005 | 8 | 0.483 [0.456, 0.511] | 8 |
| 0.01 | 6 | 0.531 [0.486, 0.574] | 8 |
| 0.01 | 8 | 0.434 [0.405, 0.464] | 8 |
| 0.02 | 6 | 0.460 [0.421, 0.495] | 8 |
| 0.02 | 8 | 0.358 [0.326, 0.390] | 8 |
| 0.05 | 6 | 0.338 [0.306, 0.377] | 8 |
| 0.05 | 8 | 0.222 [0.184, 0.261] | 8 |

</details>

**Caveats**

- Noisy runs optimize with SPSA on sampled energies (2000 shots) and a smaller iteration budget than the ideal reference, so part of the gap is optimizer noise, not only state degradation.

## E7 — Hardware sanity check

*Does a device (or its calibrated twin) reproduce the noisy simulation?*

Setup: {"runs": 18, "instances": 3, "devices": ["fake_brisbane", "fake_torino"], "mode": ["dry run"]}

**Findings**

- Dry run on local fake devices: the device keeps 69.8% of the ideal success probability on average; total-variation distance noisy-sim vs device 0.000, ideal vs device 0.212.

![e7_success_by_backend](figures/e7_success_by_backend.png)

<details><summary>Ideal vs noisy simulation vs device (success probability = mass on optimal bitstrings)</summary>

| source | n | device | mode | ideal | noisy sim | device | device ratio | TV(sim, device) | TV(ideal, device) | 2q gates |
|---|---|---|---|---|---|---|---|---|---|---|
| p1 | 6 | fake_brisbane | dry run | 8.0% | 6.7% | 6.7% | 1.000 | 0.000 | 0.144 | 50 |
| p1 | 6 | fake_torino | dry run | 8.0% | 6.6% | 6.6% | 1.000 | 0.000 | 0.137 | 53 |
| p1 | 6 | fake_brisbane | dry run | 12.3% | 9.5% | 9.5% | 1.000 | 0.000 | 0.119 | 33 |
| p1 | 6 | fake_torino | dry run | 12.3% | 9.8% | 9.8% | 1.000 | 0.000 | 0.128 | 33 |
| p2 | 8 | fake_brisbane | dry run | 15.8% | 6.6% | 6.6% | 1.000 | 0.000 | 0.420 | 247 |
| p2 | 8 | fake_torino | dry run | 15.8% | 8.6% | 8.6% | 1.000 | 0.000 | 0.324 | 250 |

</details>

**Caveats**

- Dry run: the 'device' is the local fake twin with the same noise model as the noisy simulation, so TV(sim, device) only measures shot noise. Run `python scripts/ibm_run.py --real --device ibm_brisbane` (or `make experiments-hardware`) with IBM_QUANTUM_TOKEN set for the real comparison.

## E8 — Penalty sensitivity

*How does the QUBO penalty multiplier affect feasibility and quality?*

Setup: 168 instances (sizes 8, 10), seeds [0, 1, 2], 1176 runs (0 failed), config `245308516567e641`, 324 s.

**Findings**

- QAOA success probability peaks at multiplier 0.9 (12.7% [10.1%, 15.9%]).
- Below the feasibility bound (multiplier < 1) returned solutions are feasible in 100.0% (qaoa-p3, x0.5), 100.0% (qaoa-p3, x0.9), 37.5% (simulated_annealing, x0.5), 95.8% (simulated_annealing, x0.9) of runs.
- QAOA's feasible probability mass rises with the multiplier, from 18.5% at x0.5 to 96.7% at x8, so a larger penalty buys feasibility at the cost of resolving the objective (the success-probability peak sits near the bound). QAOA's *reported* solutions stay feasible below the bound only because the best feasible sample is reported.

![e8_feasible_vs_penalty](figures/e8_feasible_vs_penalty.png)
![e8_success_probability_vs_penalty](figures/e8_success_probability_vs_penalty.png)
![e8_feasibility_rate_vs_penalty](figures/e8_feasibility_rate_vs_penalty.png)
![e8_expected_ratio_vs_penalty](figures/e8_expected_ratio_vs_penalty.png)

<details><summary>Feasible-solution rate vs penalty multiplier</summary>

| solver_label | mult | feasible-solution rate (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 0.5 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 0.9 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 1.1 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 1.5 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 2.0 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 4.0 | 100.0% [100.0%, 100.0%] | 24 |
| qaoa-p3 | 8.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 0.5 | 37.5% [20.8%, 58.3%] | 24 |
| simulated_annealing | 0.9 | 95.8% [87.5%, 100.0%] | 24 |
| simulated_annealing | 1.1 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 1.5 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 2.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 4.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 8.0 | 100.0% [100.0%, 100.0%] | 24 |

</details>

<details><summary>Success probability vs penalty multiplier</summary>

| solver_label | mult | success probability (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 0.5 | 11.2% [7.5%, 15.3%] | 24 |
| qaoa-p3 | 0.9 | 12.7% [10.1%, 15.9%] | 24 |
| qaoa-p3 | 1.1 | 10.1% [7.7%, 12.9%] | 24 |
| qaoa-p3 | 1.5 | 5.9% [4.2%, 7.9%] | 24 |
| qaoa-p3 | 2.0 | 3.2% [2.2%, 4.4%] | 24 |
| qaoa-p3 | 4.0 | 1.0% [0.7%, 1.4%] | 24 |
| qaoa-p3 | 8.0 | 0.6% [0.4%, 0.8%] | 24 |
| simulated_annealing | 0.5 | 37.5% [20.8%, 58.3%] | 24 |
| simulated_annealing | 0.9 | 95.8% [87.5%, 100.0%] | 24 |
| simulated_annealing | 1.1 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 1.5 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 2.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 4.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 8.0 | 100.0% [100.0%, 100.0%] | 24 |

</details>

<details><summary>Feasible probability mass vs penalty multiplier</summary>

| solver_label | mult | feasible probability mass (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 0.5 | 18.5% [13.8%, 23.2%] | 24 |
| qaoa-p3 | 0.9 | 59.0% [53.5%, 63.7%] | 24 |
| qaoa-p3 | 1.1 | 72.1% [68.3%, 75.9%] | 24 |
| qaoa-p3 | 1.5 | 83.0% [81.0%, 85.1%] | 24 |
| qaoa-p3 | 2.0 | 89.6% [87.9%, 91.2%] | 24 |
| qaoa-p3 | 4.0 | 95.1% [94.2%, 95.9%] | 24 |
| qaoa-p3 | 8.0 | 96.7% [96.1%, 97.4%] | 24 |
| simulated_annealing | 0.5 | 37.5% [20.8%, 58.3%] | 24 |
| simulated_annealing | 0.9 | 95.8% [87.5%, 100.0%] | 24 |
| simulated_annealing | 1.1 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 1.5 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 2.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 4.0 | 100.0% [100.0%, 100.0%] | 24 |
| simulated_annealing | 8.0 | 100.0% [100.0%, 100.0%] | 24 |

</details>

<details><summary>Expected approximation ratio vs penalty multiplier</summary>

| solver_label | mult | expected approximation ratio (95% CI) | instances |
|---|---|---|---|
| qaoa-p3 | 0.5 | 0.175 [0.131, 0.221] | 24 |
| qaoa-p3 | 0.9 | 0.498 [0.459, 0.534] | 24 |
| qaoa-p3 | 1.1 | 0.578 [0.553, 0.606] | 24 |
| qaoa-p3 | 1.5 | 0.614 [0.587, 0.643] | 24 |
| qaoa-p3 | 2.0 | 0.606 [0.572, 0.639] | 24 |
| qaoa-p3 | 4.0 | 0.564 [0.521, 0.605] | 24 |
| qaoa-p3 | 8.0 | 0.539 [0.485, 0.587] | 24 |
| simulated_annealing | 0.5 | 0.375 [0.208, 0.583] | 24 |
| simulated_annealing | 0.9 | 0.958 [0.875, 1.000] | 24 |
| simulated_annealing | 1.1 | 1.000 [1.000, 1.000] | 24 |
| simulated_annealing | 1.5 | 1.000 [1.000, 1.000] | 24 |
| simulated_annealing | 2.0 | 1.000 [1.000, 1.000] | 24 |
| simulated_annealing | 4.0 | 1.000 [1.000, 1.000] | 24 |
| simulated_annealing | 8.0 | 1.000 [1.000, 1.000] | 24 |

</details>

**Caveats**

- The QUBO optimum equals the constrained optimum only for multipliers > 1 (penalty above the largest weight); below it the QUBO can prefer infeasible assignments.

## Reproducibility

- profile: `quick`; git commit(s): `6c33d6480940`
- instance library: `v1` config `b82a8ae89b8e8815` (1220 instances from committed snapshots)
- libraries: python 3.13.7, qiskit 2.5.2, qiskit-algorithms 0.4.0, qiskit-optimization 0.7.0, qiskit-aer 0.17.2, qiskit-ibm-runtime 0.50.0, ortools 9.15.6755, pulp 3.3.2, networkx 3.7, numpy 2.5.4, scipy 1.18.1, sgp4 2.27, skyfield 1.55
- rerun: `make library && make experiments PROFILE=quick && make findings PROFILE=quick`
- per-experiment reports (all groups, figures): `results/<experiment>-<hash>/report.md`
