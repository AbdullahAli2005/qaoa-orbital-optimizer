# Demo video / GIF — shot list (R-07)

Record on a machine with a browser, against the full app (`make dev`) or the read-only demo
(`deploy/demo`). Target: 90 s video plus a 15 s GIF for the README. Use 1440×900, light theme,
browser zoom 100 %, and hide bookmarks.

| # | Duration | Screen | Action |
|---|---|---|---|
| 1 | 0–8 s | Dashboard | Hold on stats and latest runs. |
| 2 | 8–20 s | Orbits | Pick the Starlink snapshot, press **Screen conjunctions**, click the top high-risk event: the time jumps to TCA and the pair turns red; drag to rotate. |
| 3 | 20–32 s | Instances → New → P1 | Snapshot, 12 qubits, create; the conflict graph appears, toggle **Show optimum**, open the QUBO tab. |
| 4 | 32–50 s | Run | qaoa, p = 3, Run: the convergence line streams live. Open result: bitstring on the graph; click histogram bars to preview other outcomes. |
| 5 | 50–62 s | Compare | Best QAOA vs CP-SAT: metrics table, graph diff. |
| 6 | 62–78 s | Benchmarks → E1 result | Ratio-vs-depth tab, then box plots, then export PNG. |
| 7 | 78–90 s | Docking | Optimum vs a solver's schedule, eclipse shading. |

GIF (README hero): shots 2 and 4 only, 12–15 s, 960 px wide, ≤ 8 MB
(`ffmpeg -i demo.mp4 -vf "fps=12,scale=960:-1:flags=lanczos" -loop 0 docs/media/demo.gif`).

Save as `docs/media/demo.gif` and `docs/media/screenshot-*.png`. The README already has a
media section that points there.
