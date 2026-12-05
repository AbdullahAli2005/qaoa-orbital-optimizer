# Backend API

FastAPI app at `backend/app`. Interactive docs: `http://localhost:8000/docs` (Swagger) and
`/redoc`; the machine-readable contract is `/openapi.json` (snapshot committed at
`backend/tests/snapshots/openapi.json`).

```bash
make dev-backend            # uvicorn app.main:app --reload on :8000
make migrate                # apply Alembic migrations (also done automatically at startup)
make openapi                # refresh the committed OpenAPI snapshot after API changes
```

## Conventions

- REST under `/api/v1`, WebSockets under `/ws`.
- JSON bodies only. Long work (`POST /runs`, `POST /benchmarks`) returns **202** right
  away; poll the resource or subscribe to its WebSocket.
- Errors are RFC 7807 `application/problem+json`:
  `{"type": ".../not-found", "title": "Not Found", "status": 404, "detail": "...", "errors": [...]}`.
  400 bad request · 401 missing API key · 404 unknown id · 409 conflict (wrong state, duplicate
  benchmark) · 413 body too large · 422 invalid input or config · 429 provider rate limit ·
  502 provider failure · 503 solver or credentials unavailable.
- Every response carries `X-Request-ID` (echoed if the client sent one); access logs include it.
- If `API_KEY` is set, all write endpoints (POST/DELETE) require header `X-API-Key`. Reads stay open.

## Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/health` | Liveness, DB check, active jobs, library versions |
| GET | `/meta/solvers` | Solvers, availability, config JSON schemas (for forms) |
| GET | `/data/snapshots` | Snapshots (filter `source`, `group`) |
| POST | `/data/snapshots` | Fetch from CelesTrak / Space-Track / Horizons / DONKI (network) |
| GET | `/data/snapshots/{id}` | Snapshot with manifest and object-type counts |
| GET | `/data/objects/{snapshot_id}` | Paginated catalog objects (`object_type`, `regime`, `name`) |
| POST | `/orbits/propagate` | Positions (TEME/GCRS/ITRS/geodetic) + TLE lines |
| POST | `/orbits/conjunctions` | Close-approach screening |
| POST | `/orbits/windows` | Sunlight/eclipse timeline + ground-station passes |
| POST | `/instances` | Create from `synthetic`, `real` (P1), `docking` (P2) or `upload` spec; 201 new / 200 existing |
| GET | `/instances` | List (`kind`, `source`, `min_qubits`, `max_qubits`) |
| GET | `/instances/{id}` | Graph, summary, metadata, optimum |
| GET | `/instances/{id}/qubo` | QUBO and Ising terms |
| POST | `/instances/{id}/optimum` | Compute exact optimum (`force` to recompute) |
| DELETE | `/instances/{id}` | Delete instance and its runs (409 if a run is active) |
| POST | `/runs` | Start a run `{instance_id, solver, config, seed}` → 202 |
| GET | `/runs` | List (`instance_id`, `solver`, `status`, `benchmark_id`) |
| GET | `/runs/{id}` | Status, result, metrics (approx ratio, success probability, …) |
| GET | `/runs/{id}/trace` | Optimizer trace (energy for QAOA, objective for classical) |
| GET | `/runs/{id}/distribution` | Top-k bitstrings with objective/feasible/optimal flags |
| POST | `/runs/{id}/cancel` | Cancel a queued or running run |
| POST | `/benchmarks` | Start an experiment from `config_yaml` or `config` → 202 |
| GET | `/benchmarks` | List (`status`) |
| GET | `/benchmarks/{id}` | Status, progress, provenance manifest |
| GET | `/benchmarks/{id}/results` | Aggregates with 95 % cluster-bootstrap CIs (`group_by`) |
| GET | `/benchmarks/{id}/export` | Raw runs as `csv` or `json` |
| POST | `/benchmarks/{id}/cancel` | Cancel; finished runs are kept |

### Run lifecycle

`queued → running → succeeded | failed | timeout | cancelled`. With `JOB_EXECUTOR=process`
(default) each run executes in a worker process with a hard timeout (`RUN_TIMEOUT_S`);
cancelling kills the worker. `MAX_CONCURRENT_RUNS` sets the pool size. Runs left
queued/running by a crashed server are marked `failed` at the next startup.

### WebSockets

`/ws/runs/{id}`:

```json
{"type": "status", "status": "running"}
{"type": "progress", "iteration": 12, "value": -3.41, "elapsed_s": 0.8}
{"type": "done", "status": "succeeded", "error": null, "result": {"objective": 7, "feasible": true, ...}}
```

`/ws/benchmarks/{id}`: `status`, `{"type": "progress", "completed", "total", "last"}`, `done`.

On connect the server replays the current state (latest status, recent progress, `done` if
finished), then streams live messages and closes after `done`. Idle sockets get
`{"type": "heartbeat"}` every 15 s. Unknown ids close with code 4404.

## Example

```bash
curl -s -X POST localhost:8000/api/v1/instances -H 'content-type: application/json' \
  -d '{"spec": {"source": "synthetic", "kind": "vertex_cover", "n": 8, "seed": 0}}'
curl -s -X POST localhost:8000/api/v1/runs -H 'content-type: application/json' \
  -d '{"instance_id": "<id>", "solver": "qaoa", "config": {"p": 2}}'
curl -s localhost:8000/api/v1/runs/<run_id>
```

## Storage

SQLite at `DATABASE_URL` (default `data/app.db`, WAL mode), schema managed by Alembic
(`backend/alembic/`; `DB_AUTO_MIGRATE=true` upgrades at startup). Snapshots stay in
`data/snapshots/` and benchmark results in `RESULTS_DIR` (default `results/`); the database
indexes them, so CLI and API see the same data.

## Tests

`backend/tests/api/` drives the whole app through `TestClient` on a temporary database with
the committed offline snapshots and `JOB_EXECUTOR=thread`; the `slow`-marked tests exercise
the real process pool (kill on cancel, hard timeout). `test_migrations_match_models` fails if
models change without a migration (`cd backend && alembic revision --autogenerate -m "..."`).
