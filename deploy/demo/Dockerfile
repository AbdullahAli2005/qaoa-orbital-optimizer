# Read-only demo (R-04): one container serving the built frontend and the API over
# precomputed experiment results. Build from the repository root:
#   docker build -f deploy/demo/Dockerfile -t qaoa-orbital-demo .
# Run it with deploy/demo/docker-compose.yml (mounts results/ and seeds the database).

# --- 1. frontend build -------------------------------------------------------------
FROM node:22-alpine AS web
RUN corepack enable
WORKDIR /repo/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
COPY backend/tests/snapshots/openapi.json /repo/backend/tests/snapshots/openapi.json
RUN pnpm build

# --- 2. API + static files ---------------------------------------------------------
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:0.13 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

# Same layout as the repository, so REPO_ROOT resolves to /repo.
WORKDIR /repo/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --locked --no-install-project --no-dev

COPY backend/app ./app
COPY backend/core ./core
COPY backend/alembic ./alembic
COPY backend/alembic.ini backend/cli.py backend/cli_bench.py backend/cli_suite.py backend/cli_solve.py ./
COPY backend/cli_orbit.py backend/cli_problem.py ./
COPY configs /repo/configs
COPY --from=web /repo/frontend/dist /repo/frontend/dist
COPY deploy/demo/entrypoint.sh /usr/local/bin/demo-entrypoint
RUN uv sync --locked --no-dev && chmod +x /usr/local/bin/demo-entrypoint \
    && mkdir -p /repo/data/demo /repo/results

ENV READ_ONLY=true \
    STATIC_DIR=/repo/frontend/dist \
    DATABASE_URL=sqlite:////repo/data/demo/app.db \
    JOB_EXECUTOR=thread \
    MAX_CONCURRENT_RUNS=1 \
    DEMO_PROFILE=full \
    PORT=8080

EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
  CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://localhost:{os.environ[\"PORT\"]}/api/v1/health')"
ENTRYPOINT ["demo-entrypoint"]
