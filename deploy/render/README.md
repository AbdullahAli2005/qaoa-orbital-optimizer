# Deploy the read-only demo for free (Render)

A public URL serving the precomputed results, with creating instances and starting runs
disabled. You build a Docker image with the results inside (on a GitHub Codespace), push it to
Docker Hub, and Render runs it on its free plan.

Why not Hugging Face Spaces: since late 2026, new free accounts can't run Docker or Gradio Spaces
on free CPU hardware (Docker shows "Paid"). Only static Spaces stay free, and this app needs
its Python API.

| File | Purpose |
|---|---|
| `Dockerfile` | Builds the frontend, installs the API, seeds the SQLite database from `results/` at build time, runs read-only as an unprivileged user on `$PORT` |
| `prepare.sh` | Assembles the build folder `build/render/`: committed repo at `HEAD` + `results/` for one profile + the Dockerfile |

The read-only server needs about 150 MB of RAM (Qiskit isn't loaded), so it fits Render's free
512 MB instance.

## Before you start

- Commit and push any code changes: the image is built from committed code (`git archive HEAD`).
- Work in a GitHub Codespace (it has Docker). Your `results/` folder isn't in git: zip it on
  your PC, drag the zip into the Codespace file explorer, then in the repo root run
  `unzip -q results.zip && rm results.zip`.
- Check: `ls results/suite-quick/suite.json` must exist (or `suite-full` for the full profile).

## Steps

### 1. Docker Hub account and repository

1. Sign up at <https://hub.docker.com> (free, no card).
2. **Create repository** → name `qaoa-orbital-demo`, visibility **Private** (the image contains
   your source code; your GitHub repo is private).
3. Avatar → **Account settings → Personal access tokens → Generate new token**, access
   **Read, Write, Delete**. Copy it; it is shown once. Never commit it.

### 2. Build, test and push the image (Codespace terminal, repo root)

```bash
cd /workspaces/qaoa-orbital-optimizer
git pull
bash deploy/render/prepare.sh quick                      # or: full

docker build -t <dockerhub-user>/qaoa-orbital-demo:latest build/render   # about 8-12 min

# optional local test: open port 7860 from the Ports tab, then Ctrl+C
docker run --rm -p 7860:7860 <dockerhub-user>/qaoa-orbital-demo:latest

docker login -u <dockerhub-user>                         # paste the access token as the password
docker push <dockerhub-user>/qaoa-orbital-demo:latest
```

### 3. Create the service on Render

1. Sign up at <https://render.com> (free; sign in with GitHub is fine).
2. **New → Web Service → Existing Image**.
3. Image URL: `docker.io/<dockerhub-user>/qaoa-orbital-demo:latest`.
   Because the repository is private, choose **Add credential**: your Docker Hub username and the
   access token from step 1.
4. Name: `qaoa-orbital-optimizer`. Region: closest to you. Instance type: **Free**.
5. **Advanced → Health Check Path:** `/api/v1/health`. No environment variables are needed:
   Render sets `PORT` itself and the image listens on it.
6. **Deploy Web Service.** When the log shows `Uvicorn running`, the app is live at
   `https://qaoa-orbital-optimizer.onrender.com` (or the name Render assigns).

### 4. Check it

- A read-only banner shows at the top.
- **Benchmarks** lists 8 benchmarks, each with charts.
- **Orbits** loads the 3D globe.
- **New instance** / **Run** are refused with "this is a read-only demo deployment".

Then add the link to the README and your LinkedIn post.

## Updating

Re-run step 2 (`prepare.sh`, `docker build`, `docker push`), then in Render open the service
and click **Manual Deploy → Deploy latest reference**. After the full profile finishes on your
other machine, copy its `results/` folder over and use `prepare.sh full`.

## Notes and troubleshooting

- **Sleeping:** free Render services sleep after 15 minutes without visitors. The next visit
  wakes them in about a minute (the free instance has a small CPU share, so startup is slow).
- **Free hours:** 750 instance hours per month, enough for one service running all month.
- **"Unauthorized" pulling the image:** the Render credential is wrong or missing; re-add it with
  a fresh Docker Hub token.
- **Build fails in the Codespace:** the failing Dockerfile step is printed; fix, commit and
  repeat step 2.
- **Empty benchmarks:** the packaged profile has no results. Check that
  `build/render/results/suite-<profile>/suite.json` exists and re-run `prepare.sh`.
- **Alternative host:** the same image runs on Koyeb's free instance
  (**Create Service → Docker image**, port 7860) or Google Cloud Run (needs a billing card).
  Free plans change often, so check current limits when you sign up.
