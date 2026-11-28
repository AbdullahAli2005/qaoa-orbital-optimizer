.DEFAULT_GOAL := help
.PHONY: help setup dev dev-backend dev-frontend test test-backend test-frontend test-network lint format typecheck bench bench-smoke bench-report data-sample fixtures ibm-dry-run gen-client docker-up docker-down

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
	cd backend && $(UV) run ruff check . && $(UV) run black --check . && $(UV) run mypy app core cli.py cli_orbit.py cli_problem.py cli_solve.py cli_bench.py
	cd frontend && $(PNPM) lint && $(PNPM) typecheck

format: ## Auto-format backend
	cd backend && $(UV) run ruff check --fix . && $(UV) run black .

bench: ## Run a benchmark: make bench CONFIG=configs/experiments/p1_scaling.yaml
	cd backend && $(UV) run python -m cli bench run --config ../$(CONFIG)

bench-smoke: ## Tiny end-to-end benchmark (about a minute) with report
	cd backend && $(UV) run python -m cli bench run --config ../configs/experiments/smoke.yaml --report

bench-report: ## Aggregate + figures for an experiment: make bench-report CONFIG=configs/experiments/...
	cd backend && $(UV) run python -m cli bench report ../$(CONFIG)

data-sample: ## Fetch a starter data set into data/snapshots
	cd backend && $(UV) run python -m cli data fetch celestrak --group stations
	cd backend && $(UV) run python -m cli data fetch celestrak --group cosmos-1408-debris
	cd backend && $(UV) run python -m cli data kernels --download earth

fixtures: ## Regenerate committed offline test snapshots (needs internet)
	cd backend && $(UV) run python scripts/refresh_fixtures.py

ibm-dry-run: ## E7 hardware workflow on a local fake IBM device (offline)
	cd backend && $(UV) run python scripts/ibm_run.py

gen-client: ## Regenerate the typed TS client from the backend OpenAPI schema
	cd backend && $(UV) run python -c "import json; from app.main import app; print(json.dumps(app.openapi()))" > ../frontend/openapi.json
	cd frontend && $(PNPM) dlx openapi-typescript openapi.json -o src/api/schema.d.ts

docker-up: ## Start the dev stack in Docker
	docker compose up --build

docker-down: ## Stop the dev stack
	docker compose down
