# Reproducing the results

From a fresh clone to the figures in the findings report. Everything below runs offline:
the data comes from snapshots committed under `backend/tests/fixtures/snapshots`.

## 0. Prerequisites

- [uv](https://docs.astral.sh/uv/) (Python 3.11+), Node 20.19+ with pnpm (`corepack enable`), `make`
- or only Docker (see §6)

```bash
git clone https://github.com/AbdullahAli2005/qaoa-orbital-optimizer.git
cd qaoa-orbital-optimizer
cp .env.example .env
make setup
make test-backend          # sanity check (no network, no IBM)
```

## 1. Instance library

```bash
make library
git diff --exit-code data/library/v1/index.json   # no output = identical library
```

`index.json` lists every instance's content-hash id, and it is committed. If the rebuilt
file matches, the instances are byte-identical to the ones used for the published findings.
(`manifest.json` also changes because it records the build time. That is expected.)

## 2. Plan

```bash
make plan PROFILE=full      # runs per experiment + CPU-hour estimate
```

The full profile is about 21,600 runs and roughly 110 CPU-hours (mostly the 18–20-qubit QAOA
runs of E3). The quick profile is about 4,900 runs and roughly 5 CPU-hours.

## 3. Run

```bash
make experiments PROFILE=full WORKERS=16
```

The suite is **resumable**: if it stops (Ctrl-C, reboot, crash), run the same command again
and finished runs are skipped. Progress is printed per experiment. Each experiment's results
go to `results/<name>-<config hash>/`, with its config, manifest (library versions, platform,
git commit), every instance, the optimum registry and an append-only `runs.jsonl`.

To run part of the suite: `python -m cli bench suite run --profile full --only E1 E5`
(from `backend/`).

## 4. Hardware check (optional, E7)

```bash
# .env: IBM_QUANTUM_TOKEN=...
make experiments-hardware DEVICE=ibm_brisbane PROFILE=full
```

Without a token, E7 stays the offline dry run on fake devices.

## 5. Findings, notebook, report

```bash
make findings PROFILE=full
```

This writes `docs/findings/full/findings.md`, `findings.json` and the figures, and executes
`notebooks/findings.ipynb` against the same results. The paper-style write-up
(`docs/report.md`) quotes these numbers. When you regenerate the findings, update the numbers
it quotes from `findings.json`.

Determinism: a run is fixed by (instance id, solver, config, seed). The simulator, transpiler,
sampler and optimizer seeds all derive from the run seed, so a rerun on the same library
versions gives the same numbers. Across library versions (NumPy, SciPy, Qiskit), optimizer
trajectories can differ slightly; the aggregate conclusions should not.

## 6. With Docker only

```bash
docker compose run --rm experiments bench library build ../configs/library.yaml
docker compose run --rm experiments bench suite plan --profile full
docker compose run --rm experiments bench suite run --profile full --workers 16
docker compose run --rm experiments bench suite findings --profile full
```

The `experiments` service mounts the whole repository, so results land in `./results` on the
host. The notebook step needs the dev dependencies: run `make findings` on the host, or
`uv sync` inside the container.

## 7. Serve the results (read-only demo)

```bash
docker compose -f deploy/demo/docker-compose.yml up --build    # http://localhost:8080
```

See [deployment.md](deployment.md).
