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

**Status:** early development (project setup done).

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

## Layout

```
backend/   FastAPI app (app/) and pure-Python core library (core/)
frontend/  React dashboard
configs/   Experiment YAML configs
data/      Dated data snapshots, SPICE kernels, generated instances (mostly gitignored)
notebooks/ Exploration and figures
```

## License

MIT, see [LICENSE](LICENSE).
