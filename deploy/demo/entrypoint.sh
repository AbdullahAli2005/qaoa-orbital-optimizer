#!/bin/sh
# Seed the demo database from mounted experiment results (once), then serve.
set -e
cd /repo/backend

marker="/repo/data/demo/.seeded-${DEMO_PROFILE}"
if [ -n "$DEMO_PROFILE" ] && [ ! -f "$marker" ]; then
  if [ -f "/repo/results/suite-${DEMO_PROFILE}/suite.json" ]; then
    echo "seeding demo database from results/suite-${DEMO_PROFILE} ..."
    # Seeding writes, so it runs with READ_ONLY off; the server below is read-only.
    READ_ONLY=false python -m cli bench suite seed-demo --profile "$DEMO_PROFILE"
    touch "$marker"
  else
    echo "warning: no results/suite-${DEMO_PROFILE}/suite.json mounted; serving an empty demo" >&2
  fi
fi

exec uvicorn app.main:app --host 0.0.0.0 --port "${PORT:-8080}" --proxy-headers
