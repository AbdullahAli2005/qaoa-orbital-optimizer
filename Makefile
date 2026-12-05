.DEFAULT_GOAL := help
.PHONY: help setup dev dev-backend dev-frontend test test-backend test-frontend test-network lint format typecheck bench bench-smoke bench-report data-sample fixtures ibm-dry-run migrate openapi gen-client e2e docker-up docker-down library plan experiments findings experiments-hardware

UV    ?= uv
PNPM  ?= pnpm
CONFIG ?= configs/experiments/p1_scaling.yaml

help: ## Show available targets
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

setup: ## Install backend + frontend deps and git hooks
	cd backend && $(UV) sync
	cd frontend && $(PNPM) install
	cd backend && $(UV) run pre-commit install

dev-backend: ## Run the API with reload on :8000
	cd backend && $(UV) run uvicorn app.main:app --reload --port 8000

dev-frontend: ## Run the Vite dev server on :5173
	cd frontend && $(PNPM) dev

dev: ## Run backend and frontend together
	$(MAKE) -j2 dev-backend dev-frontend

test-backend: ## Backend tests (excludes hardware/network)
	cd backend && $(UV) run pytest

test-frontend: ## Frontend unit tests
	cd frontend && $(PNPM) test

test: test-backend test-frontend ## All tests

test-network: ## Live checks against CelesTrak/Horizons/NAIF (needs internet)
	cd backend && $(UV) run pytest -m network

lint: ## Lint + format check + type check, both halves
	cd backend && $(UV) run ruff check . && $(UV) run black --check . && $(UV) run mypy app core cli.py cli_orbit.py cli_problem.py cli_solve.py cli_bench.py cli_suite.py
	cd frontend && $(PNPM) lint && $(PNPM) typecheck

format: ## Auto-format backend
	cd backend && $(UV) run ruff check --fix . && $(UV) run black .

bench: ## Run a benchmark: make bench CONFIG=configs/experiments/p1_scaling.yaml
	cd backend && $(UV) run python -m cli bench run --config ../$(CONFIG)

bench-smoke: ## Tiny end-to-end benchmark (about a minute) with report
	cd backend && $(UV) run python -m cli bench run --config ../configs/experiments/smoke.yaml --report

bench-report: ## Aggregate + figures for an experiment: make bench-report CONFIG=configs/experiments/...
	cd backend && $(UV) run python -m cli bench report ../$(CONFIG)

PROFILE ?= quick
WORKERS ?= 4
DEVICE  ?= ibm_brisbane

library: ## Build the instance library from committed snapshots (data/library/v1)
	cd backend && $(UV) run python -m cli bench library build ../configs/library.yaml

plan: ## Runs and CPU-hour estimate for the suite: make plan PROFILE=full
	cd backend && $(UV) run python -m cli bench suite plan --profile $(PROFILE)

experiments: ## Run E1-E8 (resumable): make experiments PROFILE=full WORKERS=16
	cd backend && $(UV) run python -m cli bench suite run --profile $(PROFILE) --workers $(WORKERS)

findings: ## Findings report + executed notebook from stored results: make findings PROFILE=full
	cd backend && $(UV) run python -m cli bench suite findings --profile $(PROFILE)
	cd backend && $(UV) run python -m cli bench suite notebook --profile $(PROFILE)

experiments-hardware: ## E7 on a real IBM device (needs IBM_QUANTUM_TOKEN): make experiments-hardware DEVICE=ibm_brisbane
	cd backend && $(UV) run python -m cli bench suite hardware --profile $(PROFILE) --device $(DEVICE)

data-sample: ## Fetch a starter data set into data/snapshots
	cd backend && $(UV) run python -m cli data fetch celestrak --group stations
	cd backend && $(UV) run python -m cli data fetch celestrak --group cosmos-1408-debris
	cd backend && $(UV) run python -m cli data kernels --download earth

fixtures: ## Regenerate committed offline test snapshots (needs internet)
	cd backend && $(UV) run python scripts/refresh_fixtures.py

ibm-dry-run: ## E7 hardware workflow on a local fake IBM device (offline)
	cd backend && $(UV) run python scripts/ibm_run.py

migrate: ## Apply database migrations (also automatic at API startup)
	cd backend && $(UV) run alembic upgrade head

openapi: ## Refresh the committed OpenAPI snapshot after API changes
	cd backend && UPDATE_SNAPSHOTS=1 $(UV) run pytest -q tests/api/test_process_and_schema.py -k openapi

gen-client: openapi ## Refresh the OpenAPI snapshot, then regenerate frontend/src/api/schema.d.ts
	cd frontend && $(PNPM) gen:api

e2e: ## Playwright smoke test (needs the API on :8000 and `pnpm exec playwright install chromium`)
	cd frontend && $(PNPM) e2e

docker-up: ## Start the dev stack in Docker
	docker compose up --build

docker-down: ## Stop the dev stack
	docker compose down
