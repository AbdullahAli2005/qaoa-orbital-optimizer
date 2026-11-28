# QAOA Orbital Optimizer

Turns real orbital data (CelesTrak TLEs, JPL ephemerides) into discrete scheduling problems,
solves them with the **Quantum Approximate Optimization Algorithm (QAOA)** and with classical
solvers, and benchmarks the two: approximation ratio, runtime, scaling, and noise sensitivity.

| Problem | Structure | Role |
|---------|-----------|------|
| Collision-avoidance maneuver selection | Weighted Vertex Cover | Primary |
| Docking port / time-slot scheduling | Weighted Maximum Independent Set | Secondary |

> This is a benchmark study, not a claim of quantum advantage, and not an operational
> conjunction-assessment tool.

**Status:** early development (setup, data ingestion, orbital engine, problem formulations and classical solvers done).

## Stack

- **Backend:** Python 3.11+, FastAPI, Qiskit 2.x (`qiskit-optimization`, `qiskit-aer`), OR-Tools CP-SAT, PuLP, NetworkX, sgp4/skyfield
- **Frontend:** React 18, TypeScript, Vite, Tailwind CSS, shadcn/ui
- **Tooling:** uv, pnpm, ruff, black, mypy, pytest, Vitest, GitHub Actions, Docker Compose

## Quickstart

Prerequisites: [uv](https://docs.astral.sh/uv/), Node 20.19+ with [pnpm](https://pnpm.io/) (`corepack enable`), and optionally Docker and `make`.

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

With Docker:

```bash
docker compose up --build
```

API docs: <http://localhost:8000/docs> · UI: <http://localhost:5173>

## Common tasks

| Command | What it does |
|---------|--------------|
| `make test` | Backend (pytest) + frontend (Vitest) tests |
| `make lint` | ruff, black, mypy, eslint, tsc |
| `make format` | Auto-fix backend formatting |
| `make bench CONFIG=configs/experiments/p1_scaling.yaml` | Run a benchmark suite |
| `make gen-client` | Regenerate the typed TS API client from OpenAPI |

## Data

Every fetch is stored as an immutable, dated snapshot under `data/snapshots/` with a
manifest (request, fetch time, SHA-256 per file). Experiments reference snapshot ids, so
results stay reproducible. A snapshot from today is reused instead of refetched, and if a
source is down the newest existing snapshot is served and flagged as stale.

```bash
cd backend
uv run python -m cli data fetch celestrak --group stations          # OMM/JSON (default)
uv run python -m cli data fetch celestrak --norad 25544 48274 --label iss-css
uv run python -m cli data fetch horizons --target iss --start 2026-10-17 --stop 2026-10-18 --step 10m
uv run python -m cli data fetch donki --event GST --start 2024-05-01 --end 2024-05-31
uv run python -m cli data fetch spacetrack --norad 25544             # needs SPACETRACK_USER/PASS
uv run python -m cli data list
uv run python -m cli data catalog snap_2026-10-18_celestrak_stations --type debris
uv run python -m cli data verify
uv run python -m cli data kernels --download earth                   # NAIF SPICE kernels
```

| Source | Used for | Access |
|--------|----------|--------|
| CelesTrak GP | Orbital elements (stations, Starlink, debris clouds) | Open |
| Space-Track.org | Full catalog, historical element sets | Free account |
| JPL Horizons | Reference ISS state vectors | Open |
| NAIF SPICE | Time scales, Earth orientation, Sun position | Open |
| NASA DONKI | Space-weather events | `NASA_API_KEY` (or `DEMO_KEY`) |

OMM/JSON is the default element format: the TLE format cannot hold NORAD ids above 99999,
so providers leave those objects out of TLE responses.

## Orbital engine

SGP4 propagation, frame conversion (TEME → GCRS/ITRS/geodetic), conjunction screening with
an illustrative collision-probability proxy, and sunlight/eclipse and ground-station
windows. All of it runs offline. Methods, validation results and limits are in
[docs/orbital-engine.md](docs/orbital-engine.md).

```bash
cd backend
uv run python -m cli orbit propagate snap_2026-10-18_celestrak_stations --norad 25544 --frame geodetic
uv run python -m cli orbit conjunctions snap_2026-10-18_celestrak_visual --hours 72 --threshold-km 10
uv run python -m cli orbit conjunctions snap_2026-10-18_celestrak_stations --primary 25544
uv run python -m cli orbit windows snap_2026-10-18_celestrak_stations --norad 25544 --stations houston
uv run python -m cli orbit validate --tle-snapshot <stations-id> --horizons-snapshot <horizons-id>
```

Commands default their start time to the snapshot's newest element-set epoch, so runs are
reproducible. Add `--json` or `--out file.json` for machine-readable output.

## Problem instances

Screened conjunctions become a weighted vertex cover (P1: which satellites maneuver), and
synthetic visiting vehicles plus the station's real lighting/ground contact become a
weighted independent set (P2: docking schedule). Both map to slack-free QUBO/Ising
Hamiltonians (qubits = graph nodes). See
[docs/problem-formulations.md](docs/problem-formulations.md).

```bash
cd backend
uv run python -m cli problem p1 snap_2026-10-18_celestrak_starlink-shell-sample --target-qubits 14 --save
uv run python -m cli problem p2 --vehicles 3 --seed 1 --snapshot-id snap_2026-10-18_celestrak_stations --save
uv run python -m cli problem synthetic --kind max_independent_set --family regular --n 12 --seed 4 --save
uv run python -m cli problem list
uv run python -m cli problem check <instance-id>     # exhaustive penalty/optimum check (n <= 22)
uv run python -m cli problem show <instance-id> --qubo --ising
```

Instances are saved to `data/instances/<id>.json`; the id is a content hash.

## Classical solvers

Six baselines behind one interface: brute force (ground truth), OR-Tools CP-SAT (primary
exact), PuLP + CBC (secondary exact), Gurobi (optional), greedy, and simulated annealing on
the same QUBO that QAOA uses. See [docs/classical-solvers.md](docs/classical-solvers.md).

```bash
cd backend
uv run python -m cli solvers
uv run python -m cli solve <instance-id> --compare            # every available solver + ratios
uv run python -m cli solve <instance-id> --solver simulated_annealing --set num_reads=200
```

Gurobi is optional: `uv sync --extra gurobi` and set `GUROBI_ENABLED=true`.

## Layout

```
backend/   FastAPI app (app/) and pure-Python core library (core/)
frontend/  React dashboard
configs/   Experiment YAML configs, ground stations
docs/      Method and validation notes
data/      Dated data snapshots, SPICE kernels, generated instances (mostly gitignored)
notebooks/ Exploration and figures
```

## License

MIT, see [LICENSE](LICENSE).
