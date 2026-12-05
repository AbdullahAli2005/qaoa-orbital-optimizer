# Changelog

## v1.0.0 — 2026-12-05

First complete release: real orbital data → scheduling problems → QAOA and classical
solvers → benchmarks → findings, with an API, a dashboard and a read-only demo.

### Data and orbital engine
- CelesTrak, Space-Track, JPL Horizons and NASA DONKI ingestion into immutable, hashed,
  dated snapshots; offline fixture snapshots for tests and experiments.
- Vectorized SGP4 propagation, frames, conjunction screening with TCA refinement and
  illustrative collision probability, lighting and ground-station windows.

### Problems
- P1 collision-avoidance maneuver selection (weighted vertex cover) and P2 docking
  port/slot scheduling (weighted independent set), with a mass/altitude cost model, subgraph
  extraction, QUBO and Ising conversion, and a validated penalty bound.

### Solvers
- Exact: CP-SAT, CBC (PuLP), optional Gurobi, brute force. Heuristics: greedy, simulated
  annealing.
- QAOA, CVaR-QAOA and warm-start QAOA on a fast NumPy state vector (in-place gates, 2.5–3.5×
  faster at 16–20 qubits), Aer noisy simulation, fake IBM devices and IBM Runtime.

### Benchmarks and experiments
- Resumable benchmark engine with config hashing, an optimum registry, cluster-bootstrap CIs
  and reports.
- Instance library (1,220 instances from committed snapshots), `quick` and `full` profiles,
  the E1–E8 suite with CPU-time planning, the E7 hardware check, and a findings report plus
  notebook generated from results (paired comparisons, expected approximation ratio).

### Product
- FastAPI service: REST and WebSocket progress, process-pool jobs with real cancellation,
  SQLite and Alembic, RFC 7807 errors, an optional API key, and an OpenAPI snapshot test.
- React dashboard: data browser, 3D orbits with conjunctions, instance builder with graph and
  QUBO views, schema-driven run launcher with live convergence, run results, quantum vs
  classical comparison, benchmark charts and docking Gantt charts; PNG/SVG/CSV export.
- Read-only demo deployment (single container serving precomputed results).

### Docs
- Architecture diagrams, experiments runbook, reproduction guide, limitations, deployment
  guide, paper-style report, findings.
