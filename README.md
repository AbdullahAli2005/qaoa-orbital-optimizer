# QAOA Orbital Optimizer

[![CI](https://github.com/AbdullahAli2005/qaoa-orbital-optimizer/actions/workflows/ci.yml/badge.svg)](https://github.com/AbdullahAli2005/qaoa-orbital-optimizer/actions/workflows/ci.yml)
![version](https://img.shields.io/badge/version-1.0.0-blue)
![license](https://img.shields.io/badge/license-MIT-green)

Turns **real orbital data** (CelesTrak element sets, JPL ephemerides) into discrete
scheduling problems, solves them with the **Quantum Approximate Optimization Algorithm
(QAOA)** and with classical solvers, and benchmarks the two (solution quality, probability
of sampling the optimum, cost, scaling and noise sensitivity) with reproducible
experiments, a web dashboard and an API.

| Problem | Structure | Qubits |
|---------|-----------|--------|
| **P1** Collision-avoidance maneuver selection | Weighted minimum vertex cover | one per satellite |
| **P2** Docking port / time-slot scheduling | Weighted maximum independent set | one per (vehicle, port, slot) option |

> A benchmark study, not a claim of quantum advantage, and not an operational
> conjunction-assessment tool. See [Limitations](#limitations).

![Architecture](docs/diagrams/architecture.svg)

## Results at a glance

Preliminary numbers from the **quick** profile (4,896 runs, ≤ 14 qubits; the full profile
is in [docs/reproduce.md](docs/reproduce.md)). Means with 95 % instance-bootstrap CIs;
Δ = paired per-instance difference.

| Question | Finding |
|---|---|
| Does depth help? (E1) | Yes: expected approximation ratio 0.43 → 0.69 from p = 1 to 5 (Δ +0.26 [+0.23, +0.28]); success probability +7.0 pp |
| Best variant? (E2) | **Warm start**, the only variant better than vanilla on both success (+4.5 pp) and expected ratio (+0.07) at p = 3; CVaR raises success but lowers the average sample |
| Quantum vs classical? (E3) | CP-SAT/CBC are optimal in milliseconds at every size; simulated QAOA cost grows about 1.2× per qubit |
| Optimizer? (E4) | L-BFGS-B with linear-ramp (TQA) or INTERP initialization; SPSA is lowest when given a structured starting point |
| Real vs random graphs? (E5) | Real conflict graphs are more clustered, but QAOA success is not clearly different |
| Noise? (E6) | Success halves at 2–5 % two-qubit error; larger circuits degrade faster |
| Hardware model? (E7) | 6-qubit circuits keep about 80 % of ideal success on fake IBM devices; the 8-qubit docking circuit (about 250 two-qubit gates after routing) keeps 42–54 % |
| Penalty? (E8) | Trade-off: QAOA success peaks just below the feasibility bound (k ≈ 0.9), while feasible mass rises from 19 % to 97 % as k goes from 0.5 to 8 |

<p>
  <img src="docs/findings/quick/figures/e1_expected_ratio_vs_p.png" width="49%" alt="Expected approximation ratio vs QAOA depth">
  <img src="docs/findings/quick/figures/e8_success_probability_vs_penalty.png" width="49%" alt="Success probability vs penalty multiplier">
</p>

Full write-up: [docs/report.md](docs/report.md) · generated findings:
[docs/findings/](docs/findings/) · notebook: [notebooks/findings.ipynb](notebooks/findings.ipynb).

## What's inside

- **Data:** CelesTrak / Space-Track / JPL Horizons / NASA DONKI ingestion into immutable,
  hashed, dated snapshots. Offline fixtures make everything runnable without network access.
- **Orbital engine:** vectorized SGP4, TEME → GCRS/ITRS/geodetic frames, conjunction
  screening with TCA refinement and an illustrative collision probability, and
  sunlight/eclipse plus ground-station windows.
- **Problems:** P1 and P2 builders, a cost model, subgraph extraction, and QUBO/Ising
  conversion with a validated penalty bound.
- **Solvers:** CP-SAT, CBC, optional Gurobi, brute force, greedy and simulated annealing;
  QAOA, CVaR-QAOA and warm-start QAOA on a fast NumPy state vector, Aer noisy simulation,
  fake IBM devices and IBM Runtime hardware.
- **Benchmarks:** a resumable engine with config hashing, an optimum registry and
  cluster-bootstrap confidence intervals, plus a 1,220-instance library and the E1–E8 suite
  with an auto-generated findings report.
- **API:** FastAPI REST with WebSocket progress, process-pool jobs with real cancellation,
  SQLite and Alembic, RFC 7807 errors, an optional API key and an OpenAPI snapshot.
- **Dashboard:** React + TypeScript. Data browser, 3D orbits with conjunctions, instance
  builder with graph and QUBO views, a schema-driven run launcher with live convergence,
  results with bitstring overlays, quantum vs classical comparison, benchmark charts and
  docking Gantt charts. Every chart and table can be exported.

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/), Node 20.19+ with [pnpm](https://pnpm.io/)
(`corepack enable`), and optionally Docker and `make`.

```bash
cp .env.example .env          # all values optional for local dev
make setup                    # backend + frontend deps, pre-commit hooks
make dev                      # API on :8000, UI on :5173
```

Without `make`:

```bash
cd backend  && uv sync && uv run uvicorn app.main:app --reload --port 8000
cd frontend && pnpm install && pnpm dev
```

With Docker: `docker compose up --build`. API docs: <http://localhost:8000/docs>,
UI: <http://localhost:5173>.

**Read-only demo** over precomputed results (a single container):
`docker compose -f deploy/demo/docker-compose.yml up --build` then
<http://localhost:8080>. See [docs/deployment.md](docs/deployment.md).

## Common tasks

| Command | What it does |
|---------|--------------|
| `make test` | Backend (pytest) and frontend (Vitest) tests |
| `make lint` | ruff, black, mypy, eslint, tsc |
| `make bench-smoke` | Tiny end-to-end benchmark with report (about a minute) |
| `make library` | Build the instance library from committed snapshots |
| `make plan PROFILE=full` | Runs and CPU-hour estimate for the experiment suite |
| `make experiments PROFILE=quick` | Run E1–E8 (resumable) |
| `make findings PROFILE=quick` | Findings report and executed notebook from stored results |
| `make experiments-hardware DEVICE=ibm_brisbane` | E7 on real IBM hardware (needs a token) |
| `make gen-client` | Refresh the OpenAPI snapshot and the typed TS client |
| `make e2e` | Playwright smoke test (needs a browser and a running API) |

## Reproducing the results

```bash
make library
git diff --exit-code data/library/v1/index.json    # identical instances = no output
make experiments PROFILE=full WORKERS=16           # about 110 CPU-hours, resumable
make findings PROFILE=full
```

Step by step, including Docker-only and hardware runs: [docs/reproduce.md](docs/reproduce.md).

## Data

Every fetch is stored as an immutable, dated snapshot under `data/snapshots/` with a
manifest (request, fetch time, SHA-256 per file). A snapshot from today is reused instead of
refetched; if a source is down, the newest snapshot is served and flagged as stale.

```bash
cd backend
uv run python -m cli data fetch celestrak --group stations          # OMM/JSON (default)
uv run python -m cli data fetch horizons --target iss --start 2026-10-17 --stop 2026-10-18 --step 10m
uv run python -m cli data fetch spacetrack --norad 25544             # needs SPACETRACK_USER/PASS
uv run python -m cli data list
```

| Source | Used for | Access |
|--------|----------|--------|
| CelesTrak GP | Orbital elements (stations, Starlink, debris clouds) | Open |
| Space-Track.org | Full catalog, historical element sets | Free account |
| JPL Horizons | Reference ISS state vectors | Open |
| NAIF SPICE | Time scales, Earth orientation, Sun position | Open |
| NASA DONKI | Space-weather events | `NASA_API_KEY` (or `DEMO_KEY`) |

## Orbital engine and problems

```bash
cd backend
uv run python -m cli orbit conjunctions snap_2026-10-18_celestrak_visual --hours 72 --threshold-km 10
uv run python -m cli problem p1 snap_2026-10-18_celestrak_starlink-shell-sample --target-qubits 14 --save
uv run python -m cli problem p2 --vehicles 3 --seed 1 --snapshot-id snap_2026-10-18_celestrak_stations --save
```

Methods and validation: [docs/orbital-engine.md](docs/orbital-engine.md),
[docs/problem-formulations.md](docs/problem-formulations.md).

## Solvers

```bash
cd backend
uv run python -m cli solvers
uv run python -m cli solve <instance-id> --compare                    # classical + quantum side by side
uv run python -m cli solve <instance-id> --solver qaoa --set p=3 optimizer=COBYLA
uv run python scripts/ibm_run.py                                      # E7 dry run on fake_brisbane
```

Details: [docs/classical-solvers.md](docs/classical-solvers.md),
[docs/quantum-solvers.md](docs/quantum-solvers.md). Gurobi is optional
(`uv sync --extra gurobi`, `GUROBI_ENABLED=true`). For real hardware set
`IBM_QUANTUM_TOKEN` in `.env`.

## Experiments

Eight experiments over one fixed instance library: depth (E1), variants (E2), scaling
(E3, P1 and P2), optimizers and initialization (E4), real vs random graphs (E5), noise (E6),
a hardware check (E7) and penalty sensitivity (E8). The `quick` profile runs on a laptop in
about an hour; `full` is 20 instances per size × 5 seeds, about 110 CPU-hours. See
[docs/experiments.md](docs/experiments.md) and [docs/benchmarking.md](docs/benchmarking.md).

## API

REST under `/api/v1` (data, orbits, instances, runs, benchmarks) and live progress under
`/ws/runs/{id}` and `/ws/benchmarks/{id}`. See [docs/api.md](docs/api.md).

```bash
curl -s -X POST localhost:8000/api/v1/instances -H 'content-type: application/json' \
  -d '{"spec": {"source": "synthetic", "n": 8}}'
curl -s -X POST localhost:8000/api/v1/runs -H 'content-type: application/json' \
  -d '{"instance_id": "<id>", "solver": "qaoa", "config": {"p": 2}}'
```

## Dashboard

React 18 + TypeScript + Vite, with TanStack Query, a typed client generated from OpenAPI,
Recharts plus hand-written SVG, and Three.js with satellite.js for in-browser SGP4. See
[docs/frontend.md](docs/frontend.md). A shot list for a demo recording is in
[docs/demo-video.md](docs/demo-video.md).

## Limitations

- Public TLEs (km-level, no covariance) build realistic conflict graphs, not maneuver
  decisions. Collision probability uses an assumed covariance and is illustrative.
- The P2 port model is illustrative and its visiting vehicles are synthetic.
- QAOA is simulated up to 20 qubits, where CP-SAT finds proven optima in milliseconds. QAOA
  wall time is simulation time.
- Results depend on fixed optimizer budgets and simple initializations. The quick profile is
  preliminary.

Full list: [docs/limitations.md](docs/limitations.md).

## Documentation

| Doc | Contents |
|---|---|
| [report.md](docs/report.md) | Paper-style write-up: problems, methods, results, discussion |
| [findings/](docs/findings/) | Generated findings per profile (tables, figures, CIs) |
| [experiments.md](docs/experiments.md) | Experiment suite, profiles, runbook |
| [reproduce.md](docs/reproduce.md) | From clone to figures |
| [limitations.md](docs/limitations.md) | What the results do and do not support |
| [deployment.md](docs/deployment.md) | Read-only demo deployment |
| [api.md](docs/api.md) · [frontend.md](docs/frontend.md) | API reference · dashboard guide |
| [diagrams/](docs/diagrams/) | Architecture, pipeline and run-lifecycle diagrams (SVG) |

## Layout

```
backend/   FastAPI app (app/), core library (core/), CLI, tests
frontend/  React dashboard
configs/   Experiment configs, instance library spec, ground stations, docking ports
data/      Snapshots, SPICE kernels, instance library (mostly gitignored)
deploy/    Read-only demo container
docs/      Report, findings, guides, diagrams
notebooks/ Findings notebook
results/   Experiment outputs (gitignored)
```

## License

MIT, see [LICENSE](LICENSE). Changelog: [CHANGELOG.md](CHANGELOG.md).
