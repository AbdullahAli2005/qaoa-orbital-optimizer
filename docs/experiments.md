# Experiments (Phase 9)

The study is eight experiments (E1–E8, ARCHITECTURE §8.2) over one fixed **instance
library**, run under one of two **profiles**, and summarized by an automatic **findings
report** and notebook.

| ID | Question | Config |
|----|----------|--------|
| E1 | How do approximation ratio and success probability change with QAOA depth p = 1..5? | `configs/experiments/p1_depth_sweep.yaml` |
| E2 | Do CVaR-QAOA or warm-start QAOA beat vanilla QAOA at equal depth? | `variant_comparison.yaml` |
| E3 | How do quality and cost scale with size (P1), quantum vs classical? | `p1_scaling.yaml` |
| E3b | Same for the docking problem (P2) | `p2_scaling.yaml` |
| E4 | Which optimizer (COBYLA / SPSA / L-BFGS-B) and initialization work best? | `optimizer_study.yaml` |
| E5 | Are real conjunction graphs easier or harder than random graphs? | `real_vs_random.yaml` |
| E6 | How fast does QAOA degrade with two-qubit error, and on a device model? | `noise_study.yaml` |
| E7 | Does a device (or its calibrated twin) reproduce the noisy simulation? | built into the suite (`core/benchmark/hardware.py`) |
| E8 | How does the QUBO penalty multiplier affect feasibility and quality? | `penalty_sweep.yaml` |

## 1. Instance library (X-01)

```bash
make library        # python -m cli bench library build configs/library.yaml
python -m cli bench library show
```

`configs/library.yaml` generates, **only from the committed offline snapshots** (so it is
byte-identical on every machine), at most 24 instances per (source, problem, size):

- **P1** real collision-avoidance graphs: Starlink shell sample, 72 h screening at 25 km, BFS
  subgraphs from 60 seeds, sizes 6–24;
- **P2** docking schedules: 2–5 synthetic vehicles, arrival windows from the real ISS orbit,
  sizes 8–20;
- **controls**: Erdős–Rényi (p = 0.3), 3-regular and Barabási–Albert (m = 2) vertex cover at
  the P1 sizes; Erdős–Rényi independent set at 8–16.

Output: `data/library/v1/instances/*.json`, `index.json` (one row per instance with density,
degree statistics, clustering, components, weight spread) and `manifest.json` (config hash,
snapshot sha256s, library versions, groups short of the target). About 1,200 instances,
11 MB, one minute to build. Experiments select slices with `kind: library` specs; selection
follows build order, so every run gets the same instances.

## 2. Profiles

| | `quick` | `full` |
|---|---|---|
| instances per size/problem | ≤ 8 | 20 |
| seeds per configuration | 3 | 5 |
| largest instance | 14 qubits | 24 (QAOA ≤ 20) |
| optimizer iterations | ≤ 200 | as configured (300–500) |
| runs | ~4,900 | ~21,600 |
| estimated CPU time | ~5 CPU-h (about 1–2 h on 4 cores) | ~110 CPU-h |
| use | development, preliminary findings | reportable results |

A profile is a transformation of the config (`core/benchmark/profiles.py`). The derived
experiment gets its own name (`<name>-quick`) and config hash, so quick and full results never
mix. `make plan PROFILE=full` prints the per-experiment run counts and estimate. The estimate
is calibrated on the NumPy statevector engine: one objective evaluation costs about
3.3e-8 s × 2ⁿ × n × p, so the 18–20-qubit QAOA runs of E3 dominate the full profile.

## 3. Running

```bash
make experiments PROFILE=quick                  # E1-E8, 4 workers
make experiments PROFILE=full WORKERS=16        # on a workstation/server
python -m cli bench suite run --profile full --only E1 E5   # a subset
```

The suite **resumes**: re-running skips finished runs (results are append-only JSONL), so an
interrupted multi-hour run is restarted with the same command. Each experiment writes its own
report (`results/<name>-<hash>/report.md`, summary CSV/JSON, figures). The suite index is
`results/suite-<profile>/suite.json`.

With Docker (the whole repo is mounted, results land in `./results` on the host):

```bash
docker compose run --rm experiments bench library build ../configs/library.yaml
docker compose run --rm experiments bench suite run --profile full --workers 16
docker compose run --rm experiments bench suite findings --profile full
```

### E7 on real IBM hardware (X-08)

The suite runs E7 as a **dry run**: each instance runs on the local fake twins of
`ibm_brisbane` (Eagle) and `ibm_torino` (Heron) through the same code path as hardware.
For the real comparison, on a machine with `IBM_QUANTUM_TOKEN` in `.env`:

```bash
make experiments-hardware DEVICE=ibm_brisbane PROFILE=full
make findings PROFILE=full
```

Angles are optimized on the exact simulator; only the final sampling job (8,000 shots per
instance) is sent to the device. That keeps the run inside the free-tier budget. Each
instance takes a few seconds of QPU time plus queueing.

## 4. Findings (X-09)

```bash
make findings PROFILE=quick      # docs/findings/quick/findings.md + notebooks/findings.ipynb
```

`core/benchmark/findings.py` reads the stored results and writes `findings.md`,
`findings.json` and figures. Every sentence is generated from the numbers:

- means carry **95 % cluster-bootstrap CIs over instances** (seeds of one instance are
  correlated, so the instance is the resampling unit);
- "A vs B" uses **paired per-instance differences** when both ran on the same instances
  (depths, variants, optimizers, penalties), otherwise an unpaired bootstrap (real vs random
  graphs). It is called a difference only when the CI excludes zero.

The notebook (`notebooks/findings.ipynb`) calls the same analysis functions and embeds the
outputs, so the report and the notebook cannot disagree.

## 5. Reproducibility checklist

- The library comes from committed snapshots. Its config hash and snapshot sha256s are in
  `data/library/v1/manifest.json`.
- Each experiment's results directory holds `config.yaml`, the config hash, library versions,
  platform and git commit (`manifest.json`), every instance as JSON, the optimum registry
  (CP-SAT, cross-checked by brute force up to 16 qubits) and every run.
- Seeds cover the simulator, transpiler and optimizer, so the same seed and config give the
  same result.
