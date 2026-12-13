#!/usr/bin/env bash
# Assemble a Hugging Face Space folder: the committed repo + your results/ + the Space
# Dockerfile and README header. Upload the folder afterwards (see deploy/huggingface/README.md).
#
#   bash deploy/huggingface/prepare.sh [quick|full] [output-dir]
set -euo pipefail

PROFILE="${1:-quick}"
OUT="${2:-build/hf-space}"
ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

if [ ! -f "results/suite-${PROFILE}/suite.json" ]; then
  echo "error: results/suite-${PROFILE}/suite.json not found." >&2
  echo "Run 'make experiments PROFILE=${PROFILE}' first, or copy your results/ folder here." >&2
  exit 1
fi
if [ -n "$(git status --porcelain -- backend frontend configs deploy/huggingface)" ]; then
  echo "note: uncommitted changes in backend/frontend/configs are NOT included (the Space uses HEAD)." >&2
fi

echo "==> assembling ${OUT} (profile: ${PROFILE})"
rm -rf "$OUT"
mkdir -p "$OUT"

# 1. The committed source tree at HEAD (no node_modules, venvs or local data).
git archive --format=tar HEAD | tar -x -C "$OUT"
# Keep the Space's own .gitattributes (it holds the large-file rules); drop CI config.
rm -rf "$OUT/.gitattributes" "$OUT/.github"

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

# 3. Space Dockerfile (profile baked in) and README with the Space metadata header.
sed "s/^ARG DEMO_PROFILE=.*/ARG DEMO_PROFILE=${PROFILE}/" deploy/huggingface/Dockerfile > "$OUT/Dockerfile"
cat deploy/huggingface/space-header.md README.md > "$OUT/README.md"

echo "==> done: $(du -sh "$OUT" | cut -f1) in ${OUT}"
echo "Next: hf upload <your-username>/<space-name> ${OUT} . --repo-type space"
