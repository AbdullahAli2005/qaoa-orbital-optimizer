# Frontend

React 18 + TypeScript + Vite single-page app in `frontend/`. It talks only to the backend
API (`/api/v1`, `/ws`); in development Vite proxies both to `http://localhost:8000`
(override with `VITE_API_PROXY_TARGET`).

```bash
make dev            # backend :8000 + frontend :5173
cd frontend
pnpm dev            # frontend only
pnpm test           # Vitest (jsdom)
pnpm lint && pnpm typecheck
pnpm build          # tsc + production bundle in dist/
pnpm gen:api        # regenerate src/api/schema.d.ts from the backend OpenAPI snapshot
pnpm e2e            # Playwright smoke test (needs browsers + a running backend)
```

## Pages

| Route | What it does |
|-------|--------------|
| `/` | Dashboard: API status, counts, latest runs, benchmark progress |
| `/data` | Snapshots table, fetch dialog (CelesTrak / Space-Track / Horizons / DONKI), paginated catalog-object browser with filters and CSV |
| `/orbits` | 3D scene (Three.js + in-browser SGP4 via satellite.js), conjunction screening, event list (click → jump to TCA), time slider with playback, overlay of a P1 solution's maneuvering satellites, PNG export |
| `/instances` | Instance table with filters; creation dialog for synthetic, P1 (real conjunctions from a snapshot), P2 (docking) and uploaded JSON |
| `/instances/:id` | Force-layout graph (optimum overlay), QUBO heatmap, optimum and provenance, docking schedule, runs |
| `/run` | Instance picker, solver cards (availability and qubit limits), parameter form generated from the solver's JSON schema, live convergence over WebSocket |
| `/runs`, `/runs/:id` | Run list (select two to compare); result page with stats, bitstring on the graph (click histogram bars to preview other bitstrings), probability histogram, convergence, config/metrics |
| `/compare` | Quantum vs classical: metrics table with winners highlighted, graph diff (both / only A / only B), per-run graphs or schedules and traces |
| `/benchmarks`, `/benchmarks/:id` | Experiment list and YAML editor (live validation + run estimate, draft kept in the browser); results with comparison table (bootstrap CIs), ratio vs depth, scaling, runtime (log scale), box plots, runs, config and provenance, CSV/JSON export |
| `/docking` | P2 ports × time-slot Gantt charts: optimum and two solver runs side by side, eclipse shading, conflict highlighting |

## Structure

```
src/
  api/          schema.d.ts (generated), client.ts (openapi-fetch + RFC 7807 errors + API key),
                hooks.ts (TanStack Query per resource), ws.ts (WebSocket hook with reconnect)
  components/   ui/ primitives (shadcn-style), Layout (shell, theme, API key), states, common
  features/     graph/ instances/ runs/ benchmarks/ docking/ orbits3d/
  pages/        one module per route (lazy-loaded)
  lib/          formatting, export (CSV/SVG/PNG), JSON-schema forms, graph helpers
  store/        Zustand settings (theme, API key), persisted to localStorage
  test/         fixtures captured from the real API, fetch mock, render helpers
e2e/            Playwright smoke test
```

## Conventions

- **Typed API.** Types come from the backend's committed OpenAPI snapshot. After an API
  change: `make gen-client` (refreshes the snapshot, then the types). CI fails if the
  generated file is stale.
- **Errors.** API errors are RFC 7807; `ApiError` keeps the status and per-field messages,
  which forms show inline. 4xx responses are not retried.
- **Live updates.** Runs and benchmarks stream over `/ws/...`. The server replays state on
  connect, so the hook only reconnects (exponential backoff) and drops repeated points.
  Polling is the fallback while a job is active.
- **Schema-driven forms.** `/meta/solvers` returns each solver's Pydantic JSON schema;
  `lib/jsonschema.ts` turns it into fields (enums, optional values, nested `$defs` such as
  the noise model). Only values that differ from the defaults are sent.
- **Exports.** Every chart, graph and timeline has PNG/SVG buttons (computed styles are
  inlined so exports look like the screen); tables have CSV buttons; the 3D view exports PNG.
- **States.** Every data view handles loading (skeletons), empty (with a next step) and
  error (message plus retry). A route-level error boundary keeps one broken view from
  blanking the app.
- **Theme.** Light, dark or system, stored per browser.
- **API key.** If the backend sets `API_KEY`, enter it from the key icon in the sidebar;
  it is sent as `X-API-Key` on write requests only.

## Tests

- `pnpm test`: unit tests for helpers (formatting, CSV, JSON-schema forms, graph layout,
  benchmark transforms, SGP4), component tests (graph, heatmap, parameter form, timeline,
  stream reducer) and page tests that render the whole app against fixture responses
  captured from the real backend (including WebSocket streaming via a fake socket).
- `pnpm e2e`: create instance → run QAOA → view result in a real browser. Install a
  browser first (`pnpm exec playwright install chromium`) and start the backend; the config
  starts Vite itself, or set `E2E_BASE_URL` to test a running deployment.
- On Windows, run Vitest from a path with an uppercase drive letter (`D:\…`). A lowercase
  `d:` working directory loads modules twice and every suite fails with "failed to find the
  current suite".
