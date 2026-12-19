#!/usr/bin/env bash
# Assemble the Docker build folder for the hosted read-only demo: the committed repo at HEAD
# + your results/ for one profile + deploy/render/Dockerfile. Build and push it afterwards
# (see deploy/render/README.md).
#
#   bash deploy/render/prepare.sh [quick|full] [output-dir]
set -euo pipefail

PROFILE="${1:-quick}"
OUT="${2:-build/render}"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

if [ ! -f "results/suite-${PROFILE}/suite.json" ]; then
  echo "error: results/suite-${PROFILE}/suite.json not found." >&2
  echo "Run 'make experiments PROFILE=${PROFILE}' first, or copy your results/ folder here." >&2
  exit 1
fi
if [ -n "$(git status --porcelain -- backend frontend configs)" ]; then
  echo "note: uncommitted changes in backend/frontend/configs are NOT included (the image uses HEAD)." >&2
fi

echo "==> assembling ${OUT} (profile: ${PROFILE})"
rm -rf "$OUT"
mkdir -p "$OUT"

# 1. The committed source tree at HEAD (no node_modules, venvs or local data).
git archive --format=tar HEAD | tar -x -C "$OUT"

# 2. Results for the chosen profile: the suite index plus every experiment folder it lists.
mkdir -p "$OUT/results"
cp -r "results/suite-${PROFILE}" "$OUT/results/"
python3 - "$PROFILE" "$OUT" <<'PY'
import json, shutil, sys
from pathlib import Path, PureWindowsPath

profile, out = sys.argv[1], Path(sys.argv[2])
index = json.loads(Path(f"results/suite-{profile}/suite.json").read_text(encoding="utf-8"))
copied = 0
for exp in index.get("experiments", {}).values():
    if exp.get("kind") != "benchmark" or not exp.get("dir"):
        continue
    name = PureWindowsPath(exp["dir"]).name  # suite.json may hold Windows or POSIX paths
    src = Path("results") / name
    if src.is_dir():
        shutil.copytree(src, out / "results" / name, ignore=shutil.ignore_patterns("*.log"))
        copied += 1
    else:
        print(f"warning: {src} missing, skipped", file=sys.stderr)
print(f"    copied {copied} experiment folders")
PY

# 3. The Dockerfile, with the profile baked in.
sed "s/^ARG DEMO_PROFILE=.*/ARG DEMO_PROFILE=${PROFILE}/" deploy/render/Dockerfile > "$OUT/Dockerfile"

echo "==> done: $(du -sh "$OUT" | cut -f1) in ${OUT}"
echo "Next: docker build -t <dockerhub-user>/qaoa-orbital-demo:latest ${OUT} && docker push <dockerhub-user>/qaoa-orbital-demo:latest"
