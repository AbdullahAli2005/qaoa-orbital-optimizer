# Benchmarking

This note covers `backend/core/benchmark/` (Phase 6): how experiments are declared, run,
stored, scored and reported. It is the engine behind ARCHITECTURE §8 (experiments E1-E8).

## Quickstart

```bash
cd backend
python -m cli bench run --config ../configs/experiments/smoke.yaml --report     # ~1 min
python -m cli bench run --config ../configs/experiments/p1_depth_sweep.yaml --workers 8
python -m cli bench status p1_depth_sweep-<hash8>
python -m cli bench report p1_depth_sweep-<hash8>
python -m cli bench export p1_depth_sweep-<hash8> --format csv
# or from the repo root:
make bench CONFIG=configs/experiments/p1_depth_sweep.yaml
```

Useful `bench run` flags:

- `--dry-run`: plan and count runs without executing.
- `--limit N`: run only the first N pending runs.
- `--only LABEL...`: run only these solver variants.
- `--retry-failed`: re-run errors and timeouts.
- `--workers N`: process count; 0 runs in-process.

Interrupting with Ctrl-C is safe: re-running the same command resumes.

## Experiments shipped in `configs/experiments/`

| File | Study | Runs |
|---|---|---|
| `smoke.yaml` | Pipeline check | 40 |
| `p1_depth_sweep.yaml` | **E1**: QAOA p = 1..5 on 21 real P1 instances (8-12 qubits) | 546 |
| `variant_comparison.yaml` | **E2**: vanilla vs CVaR (α 0.1/0.25/0.5) vs warm start, P1 + P2 | 765 |
| `p1_scaling.yaml` | **E3**: all solvers, P1, 6-20 qubits | 720 |
| `p2_scaling.yaml` | **E3** for P2 docking schedules (real ISS lighting) | 1003 |
| `optimizer_study.yaml` | **E4**: COBYLA / SPSA / L-BFGS-B × ramp / random / INTERP | 460 |
| `real_vs_random.yaml` | **E5**: real conjunction graphs vs ER / 3-regular / BA controls | 1344 |
| `noise_study.yaml` | **E6**: depolarizing 2q error 0-5 %, plus FakeBrisbane device model | 176 |
| `penalty_sweep.yaml` | **E8**: penalty multiplier 0.5-8 (including below the bound) | 1155 |

E7 (hardware) uses `scripts/ibm_run.py`; see [quantum-solvers.md](quantum-solvers.md).
The configs read the committed offline snapshots so they run anywhere. Point `snapshot` /
`snapshots_dir` at a fresh fetch for current data.

## Config schema (K-01)

An experiment is `instances × solver variants × seeds`.

**Instances.** `kind` is one of:

- `p1`: snapshot → screening → extraction to `sizes`, with several `extraction_seeds`;
- `p2`: ports file + seeded vehicle scenarios, optional station snapshot for lighting;
- `synthetic`: random graphs;
- `file`: saved instances.

Every kind accepts `penalty_multipliers`, and the multiplier may go below 1 for E8.
Instances are deduplicated by content id.

**Solvers.** Each entry has `config` plus an optional `grid`; the cartesian product of the
grid gives one variant per combination.

- Dotted grid keys reach nested config: `noise.p2: [0, 0.01]` merges into `noise`, and is
  written `{noise_p2}` in labels.
- `label` is a format string over grid keys.
- `seeds` overrides the experiment seeds, e.g. `[0]` for deterministic solvers.

Unknown keys are errors.

**Config hash.** It covers everything that affects results: not `description`, `report` or
`workers`. Results live in `results/<name>-<hash8>/`, so changing a result-relevant field
starts a new directory, while editing the report section re-uses the existing runs.

## Execution (K-02)

1. Build and save instances.
2. Compute optima (K-04).
3. Plan tasks. Instances above a solver's qubit limit are skipped and listed, not recorded
   as failures.
4. Skip finished run ids (`run_id` = hash of instance, solver, config and seed).
5. Execute.

Execution uses a `pebble` process pool with **hard per-run timeouts**: a run over
`timeout_s` has its worker killed and replaced, so one hung solver cannot stall the
benchmark. Each record is scored and appended to `runs.jsonl` as soon as it finishes.

For quantum solvers the runner passes the instance's optimal bitstrings as
`track_bitstrings`, so QAOA reports their exact probability. This is injected per instance
and is not part of the run id.

## Optimum registry (K-04)

`C*` comes from CP-SAT and is **cross-checked by brute force up to 16 qubits**. Brute
force also supplies every optimal bitstring. A disagreement is flagged as a warning, and
the brute-force value wins.

For n ≤ 24 the registry also stores the QUBO's ground, mean and maximum energy, plus
`penalty_valid`: whether the QUBO ground state is the constrained optimum. It is false for
too-small penalties, by design, in E8.

## Metrics (K-03)

All metrics are defined identically for every solver family:

- **`approx_ratio`**: §8.1 (C*/C or C/C*; 0 if infeasible) of the *reported* solution. For QAOA
  that is the best feasible of `final_shots` samples, which saturates at 1 whenever the shots
  cover the low-energy states (every simulable size), so it does not discriminate QAOA settings.
- **`expected_ratio`**: the ratio of *one* sample averaged over the output distribution
  (QAOA: exact over the state; annealing: over reads; deterministic solvers: = `approx_ratio`).
  This is the quantum-state quality measure used in the Phase 9 findings.
- **`most_probable_ratio`**: ratio of the single most likely QAOA outcome.
- **`is_optimal`**.
- **`success_probability`**: the probability that a *sample* is a constrained-optimal
  solution.
  - QAOA: exact tracked mass.
  - Annealing: fraction of reads.
  - Deterministic solvers: 0 or 1.
- **`feasibility_rate`**.
- **`energy_gap`**: (⟨E⟩ − E_ground)/(E_mean − E_ground). 0 is perfect; 1 is no better
  than uniform random.
- **Cost and resources**: wall time, evaluations, shots, and 2-qubit gates / depth (target
  circuit if routed, else logical).

On small instances QAOA's approximation ratio saturates at 1.0, because the best of
thousands of samples contains the optimum. **Success probability and energy gap are the
metrics that discriminate** — which is why the default figures include them.

## Aggregation (K-05)

The default grouping is solver label × source × size. Each metric gets mean, median, std
and a **95 % CI from a cluster bootstrap over instances**: instances are resampled, and
each contributes the mean of its seeds. Seeds on the same instance are correlated, so
resampling runs directly would understate uncertainty (§8.3). Failed runs are counted
(`n_failed`) but never averaged in.

## Storage and provenance (K-06)

```
results/<name>-<hash8>/
  config.yaml   manifest.json   optima.json   runs.jsonl   instances/
  summary.csv   summary.json    report.md     figures/*.png|svg
```

The manifest records the config hash, library versions (Qiskit, Aer, OR-Tools, …),
platform, git commit and progress. `runs.jsonl` is append-only: torn lines from a crash are
ignored, and on retries the latest record per run id wins. `results/` is gitignored; it
will be ingested into the database in Phase 7.

## Reporting (K-08)

`bench report` writes:

- `summary.csv` / `summary.json`;
- PNG + SVG figures: `line` (mean ± CI band vs x), `box`, and `bar` (mean ± CI);
- `report.md`: provenance, a summary table, figures, and failed runs.

Figures come from the config's `report.figures`, or a data-driven default set: metrics vs
`p` when a depth grid exists, metrics and time vs `n_qubits`, and a box plot per solver.

## Verified behaviour

| Check | Result |
|---|---|
| Smoke experiment, 2 workers | 40/40 ok; resume executes 0; report, 7 figures, summary written |
| Hard timeouts | 3 s limit kills a runaway QAOA (p = 5); its worker is replaced and other runs continue |
| Resume and `--limit` | Partial E1 runs accumulate across invocations |
| Noise slice of E6 (pool) | Success 0.089 → 0.046 and feasibility 0.90 → 0.66 as 2q error goes 0 → 5 %; FakeBrisbane runs in workers |
| All 9 shipped configs | Validate and plan; E1 builds 21 distinct real P1 instances |
| Statistics | Cluster-bootstrap CIs bracket the mean, are bounded by the cluster means, and are seed-deterministic |
