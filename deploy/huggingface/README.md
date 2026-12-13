# Deploy the read-only demo to a Hugging Face Space

A free Docker Space (2 vCPU, 16 GB RAM, no card needed) serving the precomputed results.
Visitors can browse everything; creating instances and starting runs is disabled. The results
are baked into the image, so the Space needs no storage volume.

| File | Purpose |
|---|---|
| `Dockerfile` | Builds the frontend, installs the API, seeds the SQLite database from `results/` at build time, serves on port 7860 as uid 1000 |
| `space-header.md` | Space metadata (title, emoji, `sdk: docker`, `app_port`) and a read-only note, prepended to the project README |
| `prepare.sh` | Assembles the Space folder `build/hf-space/`: committed repo at `HEAD` + `results/` for one profile + the two files above |

## Before you start

- Commit and push any code changes first: the Space is built from committed code (`git archive HEAD`).
- Use a Linux shell that has your `results/` folder (it is not in git), such as a GitHub
  Codespace. To get it there, zip `results/` on your PC and drag the zip into the Codespace
  file explorer, then `unzip -q results.zip && rm results.zip` in the repo root.
- Check: `ls results/suite-quick/suite.json` must exist (or `suite-full` for the full profile).

## Steps

### 1. Create the Space

1. Sign up at <https://huggingface.co> (free).
2. Click **New Space**.
   - Owner: you. Space name: `qaoa-orbital-optimizer`.
   - SDK: **Docker**, template **Blank**.
   - Hardware: **CPU basic (free)**. Visibility: **Public**.
3. Click **Create Space**. It starts empty; that's expected.

### 2. Create an access token

Avatar → **Settings → Access Tokens → Create new token**, type **Write**. Copy it (it is shown
once). Never commit it.

### 3. Package and upload (Codespace terminal, repo root)

```bash
cd /workspaces/qaoa-orbital-optimizer
git pull                                         # latest committed code
bash deploy/huggingface/prepare.sh quick         # or: full, once you have full results
pip install -U huggingface_hub
hf auth login                                    # paste the Write token; answer "n" to the git credential question
hf upload <your-hf-username>/qaoa-orbital-optimizer build/hf-space . --repo-type space
```

The upload takes 1–2 minutes and handles the large result files itself (no Git LFS setup).

### 4. Wait for the build

Open the Space and watch the **Logs** tab. The first build takes about 10–15 minutes (mostly
installing Qiskit). When the status badge turns **Running**, the app is live at:

```
https://<your-hf-username>-qaoa-orbital-optimizer.hf.space
```

### 5. Check it

- A read-only banner shows at the top.
- **Benchmarks** lists 8 benchmarks, each with charts.
- **Orbits** loads the 3D globe.
- **New instance** / **Run** are refused with "this is a read-only demo deployment".

Then add the link to the README badges and your LinkedIn post.

## Updating

Re-run `prepare.sh` and the same `hf upload` command; only changed files are uploaded and the
Space rebuilds by itself. After the full profile finishes on your other machine, copy its
`results/` folder over and use `prepare.sh full`.

## Notes and troubleshooting

- **Sleeping:** free Spaces sleep after about 48 h without visitors; the next visit wakes them
  (about a minute).
- **Build fails:** the **Logs** tab shows the failing Dockerfile step; fix, commit, re-run steps 3.
- **Empty benchmarks:** the packaged profile has no results. Check `build/hf-space/results/suite-<profile>/suite.json` exists and re-run `prepare.sh` with the right profile.
- **Wrong account on upload:** `hf auth whoami` shows who you are logged in as; `hf auth logout` to switch.
