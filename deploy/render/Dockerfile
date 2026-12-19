# Hosted read-only demo (Render, Koyeb, Cloud Run, any Docker host).
#
# Unlike deploy/demo, the experiment results are baked into the image and the database is
# seeded at build time, because free hosts cannot mount a host folder. The build context is the
# folder produced by deploy/render/prepare.sh (a copy of the repo plus results/), where
# this file is the top-level Dockerfile.

# --- 1. frontend build -------------------------------------------------------------
FROM node:22-alpine AS web
RUN corepack enable
WORKDIR /repo/frontend
COPY frontend/package.json frontend/pnpm-lock.yaml ./
RUN pnpm install --frozen-lockfile
COPY frontend/ ./
COPY backend/tests/snapshots/openapi.json /repo/backend/tests/snapshots/openapi.json
RUN pnpm build

# --- 2. API + static files + seeded database ---------------------------------------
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
RUN uv sync --locked --no-dev

# prepare.sh rewrites this default to the profile it packaged (quick or full).
ARG DEMO_PROFILE=quick
ENV DATABASE_URL=sqlite:////repo/data/demo/app.db \
    JOB_EXECUTOR=thread \
    MAX_CONCURRENT_RUNS=1 \
    STATIC_DIR=/repo/frontend/dist

COPY results /repo/results
RUN mkdir -p /repo/data/demo \
    && READ_ONLY=false python -m cli bench suite seed-demo --profile "${DEMO_PROFILE}"

# Runs as an unprivileged user (uid 1000), which needs to own the database and data folders.
RUN useradd -m -u 1000 user && chown -R user:user /repo/data /repo/results
USER user
ENV HOME=/home/user \
    READ_ONLY=true \
    PORT=7860

# Hosts such as Render set PORT themselves; 7860 is only the default.
EXPOSE 7860
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT} --proxy-headers --forwarded-allow-ips='*'"]
