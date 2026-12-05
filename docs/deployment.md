# Demo deployment (read-only)

A single container that serves the built web app and the API over **precomputed**
experiment results. Visitors can browse instances, runs (graphs, distributions, convergence),
benchmarks (charts with confidence intervals), comparisons, docking schedules and the 3D
orbit view. Every write endpoint is disabled, and a banner says so.

## How it works

- `READ_ONLY=true`: all POST/DELETE endpoints answer **403** (RFC 7807). `/health` reports
  `read_only: true` and the UI shows a banner.
- `STATIC_DIR=/repo/frontend/dist`: FastAPI serves the built SPA. Unknown non-API paths fall
  back to `index.html`, so deep links work; unknown API paths still return 404 problem JSON.
- On first start, `deploy/demo/entrypoint.sh` imports `results/suite-$DEMO_PROFILE` into the
  container's SQLite database (`bench suite seed-demo`), then starts uvicorn. Results are
  mounted read-only, and the database lives in a named volume.

## Run it

```bash
# results first (once): on a machine with the CPU budget
make library
make experiments PROFILE=full WORKERS=16

docker compose -f deploy/demo/docker-compose.yml up --build -d
open http://localhost:8080
```

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_PROFILE` | `full` | which suite to import (`quick` or `full`) |
| `DEMO_PORT` | `8080` | host port |

Reseed after new results: `docker compose -f deploy/demo/docker-compose.yml down -v && ... up -d`.

## Without Docker

```bash
cd frontend && pnpm build && cd ../backend
DATABASE_URL=sqlite:///../data/demo/app.db uv run python -m cli bench suite seed-demo --profile quick
READ_ONLY=true STATIC_DIR=../frontend/dist DATABASE_URL=sqlite:///../data/demo/app.db \
  JOB_EXECUTOR=thread uv run uvicorn app.main:app --port 8080
```

## Hosting

Any container host works (a small VM, Fly.io, Render, Railway, Cloud Run). The image is
about 1.2 GB (Qiskit and Aer); 1 vCPU and 1 GB RAM is plenty for a read-only demo. Put it
behind HTTPS (the host's proxy); uvicorn runs with `--proxy-headers`. The WebSocket routes are
inactive in read-only mode, since nothing runs.
