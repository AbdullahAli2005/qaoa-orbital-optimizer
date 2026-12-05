# Limitations

This project is a benchmark study of QAOA against classical solvers on scheduling
problems derived from real orbital data. It is **not** an operational conjunction-assessment
or docking-planning tool, and it makes **no claim of quantum advantage**. This page lists
what the results do and do not support.

## Orbital data and conjunctions

- **TLE/GP accuracy.** SGP4 on public general-perturbations elements is accurate to roughly
  1 km at epoch, and the error grows by kilometres per day. Public GP data carries no
  covariance. Miss distances here are good enough to *build realistic conflict graphs*, not to
  decide maneuvers.
- **Collision probability is illustrative.** Pc uses an assumed position-uncertainty model
  (1 km at epoch, growing 1 km per day) and a 20 m hard-body radius, because real covariances
  are not public. Risk levels rank events consistently, but the absolute values are not
  operational Pc.
- **Screening.** Close approaches are found on a 30 s grid with an altitude pre-filter, then
  refined. Co-orbiting constellation neighbours (persistent close pairs within a shell) are
  excluded on purpose: they are station-kept, not conjunctions.
- **One snapshot, one sample.** The committed snapshots are from 2026-10-18. The real-graph
  instances come from a 120-object Starlink shell sample, screened at **25 km** to get enough
  distinct conflict graphs. That threshold is wider than operational screening (typically a
  few km).

## Problem models

- **P1 (collision avoidance)** assumes that one maneuver by a satellite resolves all of its
  conjunctions, and that maneuvers create no new conjunctions. The maneuver cost model (mass
  class × altitude factor × fuel jitter) is synthetic, though plausible. Debris and other
  non-maneuverable objects force their counterpart to move.
- **P2 (docking)** uses an **illustrative** ISS port model and **synthetic** visiting
  vehicles. Only the lighting and ground-contact windows come from the real ISS orbit.
- **Instance library.** Instances of one size are BFS subgraphs of the same conflict graph,
  so they overlap and are correlated. Confidence intervals resample instances as if they were
  independent, which makes them somewhat optimistic for the P1 groups.

## Quantum computation

- **Simulator sizes.** QAOA runs on an exact state-vector simulator up to 20 qubits in the
  experiments (memory and time double per qubit). Nothing at these sizes extrapolates to the
  regime where quantum hardware could matter. At every size studied, CP-SAT finds proven
  optima in milliseconds.
- **Wall time is simulation time.** QAOA timings measure classical simulation, not quantum
  hardware, so do not compare them with classical solver times as if they were.
- **Fixed budgets.** Every QAOA variant uses a fixed optimizer iteration budget and local
  optimizers (COBYLA, SPSA, L-BFGS-B) with simple initializations. Better schedules,
  parameter transfer or more restarts could change the depth and variant rankings.
- **Which ratio.** The best-of-shots approximation ratio saturates at 1 for small instances,
  because 4,096 shots cover the low-energy states. The findings therefore use the *expected*
  ratio and the success probability for QAOA. Read the best-of-shots number with that in mind.
- **Noise.** E6 uses depolarizing noise plus readout error and calibrated fake-device models.
  Real devices have correlated and drifting errors that these models do not capture.
- **Hardware (E7).** Unless `make experiments-hardware` was run with an IBM token, E7 is a
  **dry run** on local fake devices. Its "device" column then shares the noisy simulation's
  model and only measures shot noise.

## Statistics

- The **quick** profile (≤ 8 instances per size, 3 seeds, ≤ 14 qubits, ≤ 200 iterations) is
  preliminary. Only the **full** profile meets the design standard (20 instances, 5 seeds).
- Comparisons are reported one at a time, with no correction for multiple comparisons; treat
  marginal differences across many variants as exploratory.
- Findings are generated from stored results by `core/benchmark/findings.py`. The text states
  what the numbers show, but which questions were asked, and which metrics, are design choices.
