#!/usr/bin/env node
/**
 * Automated demo-video recorder (R-07). Follows the shot list in docs/demo-video.md and saves a
 * 1440x900 .webm with a visible cursor, click ripples and captions.
 *
 * Run it on a machine with a browser (e.g. a GitHub Codespace), NOT the dev machine:
 *
 *   # once, from the repo root: make the committed Starlink sample visible to the app
 *   mkdir -p data/snapshots/celestrak/2026-10-18
 *   cp -r backend/tests/fixtures/snapshots/celestrak/2026-10-18/starlink-shell-sample data/snapshots/celestrak/2026-10-18/
 *
 *   cd frontend
 *   npx playwright install --with-deps chromium     # once
 *   node scripts/record-demo.mjs                   # app must already run (make dev)
 *
 * Options (env vars):
 *   DEMO_URL=http://localhost:5173   app to record (inside a Codespace use localhost, not the github.dev URL)
 *   DEMO_OUT=../docs/media/demo.webm output file
 *   DEMO_CAPTIONS=0                  hide the caption bar
 *   DEMO_SLOW=1.5                    stretch every pause (1 = default pacing)
 *   DEMO_HEADED=1                    show the browser window while recording (needs a display)
 *
 * Each scene is independent: if one fails (e.g. no P2 instance for the docking shot) it is logged
 * and skipped, and the recording continues.
 */
import fs from "node:fs";
import path from "node:path";
import { chromium } from "@playwright/test";

const BASE = (process.env.DEMO_URL ?? "http://localhost:5173").replace(/\/$/, "");
const OUT = path.resolve(process.env.DEMO_OUT ?? "../docs/media/demo.webm");
const CAPTIONS = process.env.DEMO_CAPTIONS !== "0";
const SLOW = Number(process.env.DEMO_SLOW ?? "1") || 1;
const SIZE = { width: 1440, height: 900 };

const log = (msg) => console.log(`[${new Date().toISOString().slice(11, 19)}] ${msg}`);
const pause = (page, ms) => page.waitForTimeout(ms * SLOW);

/** Fake cursor + click ripple + caption bar, injected into every page (headless video has no cursor). */
const OVERLAY = () => {
  const install = () => {
    if (document.getElementById("__demo_cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #__demo_cursor{position:fixed;z-index:2147483647;pointer-events:none;width:22px;height:22px;
        margin:-3px 0 0 -3px;left:-50px;top:-50px;transition:transform .1s}
      #__demo_cursor.down{transform:scale(.85)}
      .__demo_ripple{position:fixed;z-index:2147483646;pointer-events:none;width:36px;height:36px;
        margin:-18px 0 0 -18px;border-radius:50%;border:3px solid rgba(59,130,246,.9);
        animation:__demo_r .55s ease-out forwards}
      @keyframes __demo_r{from{transform:scale(.3);opacity:1}to{transform:scale(1.6);opacity:0}}
      #__demo_caption{position:fixed;z-index:2147483645;pointer-events:none;left:50%;bottom:28px;
        transform:translateX(-50%);max-width:80%;padding:10px 22px;border-radius:12px;
        background:rgba(15,23,42,.88);color:#fff;font:600 20px/1.35 system-ui,sans-serif;
        text-align:center;box-shadow:0 6px 24px rgba(0,0,0,.25);transition:opacity .3s;opacity:0}`;
    document.head.appendChild(style);
    const cur = document.createElement("div");
    cur.id = "__demo_cursor";
    cur.innerHTML =
      '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M3 2l7 19 2.5-7.5L20 11z" fill="#111" stroke="#fff" stroke-width="1.6" stroke-linejoin="round"/></svg>';
    document.body.appendChild(cur);
    const cap = document.createElement("div");
    cap.id = "__demo_caption";
    document.body.appendChild(cap);
    document.addEventListener("mousemove", (e) => {
      cur.style.left = `${e.clientX}px`;
      cur.style.top = `${e.clientY}px`;
    }, true);
    document.addEventListener("mousedown", (e) => {
      cur.classList.add("down");
      const r = document.createElement("div");
      r.className = "__demo_ripple";
      r.style.left = `${e.clientX}px`;
      r.style.top = `${e.clientY}px`;
      document.body.appendChild(r);
      setTimeout(() => r.remove(), 600);
    }, true);
    document.addEventListener("mouseup", () => cur.classList.remove("down"), true);
  };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", install);
  else install();
};

async function caption(page, text) {
  if (!CAPTIONS) return;
  await page.evaluate((t) => {
    const el = document.getElementById("__demo_caption");
    if (!el) return;
    el.textContent = t ?? "";
    el.style.opacity = t ? "1" : "0";
  }, text);
}

/** Glide the cursor to an element, then click it. */
async function click(page, locator, { wait = 600 } = {}) {
  await locator.waitFor({ state: "visible", timeout: 30_000 });
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  if (box) {
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 25 });
    await pause(page, 250);
  }
  await locator.click();
  await pause(page, wait);
}

/** Hover-then-select an <option> whose label matches a regex (falls back to the first real option). */
async function selectByLabel(page, selector, pattern) {
  const select = page.locator(selector);
  await select.waitFor({ state: "visible", timeout: 30_000 });
  const options = await select.locator("option").evaluateAll((os) => os.map((o) => ({ value: o.value, label: o.textContent ?? "" })));
  const pick = options.find((o) => o.value && pattern.test(o.label)) ?? options.find((o) => o.value);
  if (!pick) return null;
  const box = await select.boundingBox();
  if (box) await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2, { steps: 20 });
  await select.selectOption(pick.value);
  await pause(page, 700);
  return pick.value;
}

async function typeInto(page, selector, value) {
  const input = page.locator(selector);
  await click(page, input, { wait: 150 });
  await input.fill("");
  await input.pressSequentially(String(value), { delay: 90 });
  await pause(page, 300);
}

async function go(page, route) {
  await page.goto(`${BASE}${route}`, { waitUntil: "networkidle" });
  await pause(page, 400);
}

/** Start a run on the /run page and return its id once it reaches a terminal state. */
async function launchRun(page, solver, params = {}) {
  await click(page, page.locator('button[role="radio"]').filter({ has: page.locator("span.font-medium", { hasText: new RegExp(`^${solver}$`) }) }));
  for (const [name, value] of Object.entries(params)) await typeInto(page, `#cfg-${name}`, value);
  const created = page.waitForResponse((r) => r.request().method() === "POST" && /\/api\/v1\/runs\/?$/.test(new URL(r.url()).pathname), { timeout: 30_000 });
  await click(page, page.locator('form button[type="submit"]'), { wait: 200 });
  const run = await (await created).json();
  // Finished panels show "objective … · ratio …"; give slow machines up to 5 minutes.
  await page
    .locator('[data-testid="live-run"]')
    .first()
    .getByText(/objective .* ratio/)
    .waitFor({ timeout: 300_000 })
    .catch(() => log(`  ${solver} run did not finish in time; continuing`));
  return run.id;
}

const state = { instanceId: null, qaoaRunId: null, cpsatRunId: null };

const SCENES = [
  {
    name: "Dashboard",
    run: async (page) => {
      await go(page, "/");
      await caption(page, "QAOA Orbital Scheduling Optimizer — quantum vs classical on real satellite data");
      await page.mouse.move(700, 300, { steps: 30 });
      await pause(page, 4500);
    },
  },
  {
    name: "Orbits",
    run: async (page) => {
      await go(page, "/orbits");
      await caption(page, "Live SGP4 propagation of a real Starlink snapshot");
      await selectByLabel(page, "#orb-snap", /starlink/i);
      await page.locator("canvas").first().waitFor({ timeout: 60_000 });
      await pause(page, 2000);
      await caption(page, "Screen the snapshot for close approaches (conjunctions)");
      await typeInto(page, "#orb-h", 24);
      await typeInto(page, "#orb-km", 25);
      await click(page, page.getByRole("button", { name: /Screen conjunctions/ }));
      const firstRow = page.locator("table tbody tr").first();
      const empty = page.getByText("No close approaches");
      await firstRow.or(empty).first().waitFor({ timeout: 120_000 });
      if (!(await firstRow.isVisible())) throw new Error("screening found no conjunctions in this snapshot (copy the Starlink sample into data/snapshots, see the header of this script)");
      await pause(page, 1200);
      await caption(page, "Pick the highest-risk event: time jumps to closest approach");
      await click(page, firstRow, { wait: 2500 });
      const canvas = await page.locator("canvas").first().boundingBox();
      if (canvas) {
        const cx = canvas.x + canvas.width / 2;
        const cy = canvas.y + canvas.height / 2;
        await page.mouse.move(cx, cy, { steps: 15 });
        await page.mouse.down();
        await page.mouse.move(cx + 260, cy + 40, { steps: 60 });
        await page.mouse.up();
      }
      await pause(page, 2500);
    },
  },
  {
    name: "Create instance",
    run: async (page) => {
      await go(page, "/instances");
      await caption(page, "Turn conjunctions into a QUBO: who must maneuver? (vertex cover)");
      await click(page, page.getByRole("button", { name: /New instance/ }));
      const realTab = page.getByRole("tab", { name: /P1 · real conjunctions/ });
      await click(page, realTab);
      const submit = page.getByRole("button", { name: /Create instance/ });
      const synthetic = async () => {
        await click(page, page.getByRole("tab", { name: /Synthetic/ }));
        await typeInto(page, "#n", 12);
        await click(page, submit, { wait: 200 });
        await page.waitForURL(/\/instances\/[^/]+$/, { timeout: 60_000 });
      };
      if (await submit.isDisabled()) {
        log("  no element snapshot for P1; using a synthetic graph");
        await synthetic();
      } else {
        await selectByLabel(page, "#snap", /starlink/i);
        await typeInto(page, "#win", 72);
        await typeInto(page, "#km", 25);
        await typeInto(page, "#tq", 12);
        await click(page, submit, { wait: 200 });
        // Either we land on the new instance, or the form shows an error (e.g. too few conjunctions).
        const dialog = page.getByRole("dialog");
        const error = dialog.locator('[role="alert"]');
        await Promise.race([
          page.waitForURL(/\/instances\/[^/]+$/, { timeout: 180_000 }),
          error.first().waitFor({ timeout: 180_000 }),
        ]);
        if (!/\/instances\/[^/]+$/.test(new URL(page.url()).pathname)) {
          log(`  P1 creation failed (${(await error.first().textContent().catch(() => ""))?.trim()}); using a synthetic graph`);
          await synthetic();
        }
      }
      state.instanceId = new URL(page.url()).pathname.split("/").pop();
      await page.locator("svg[aria-label^='Graph with']").waitFor({ timeout: 60_000 });
      await caption(page, "Conflict graph: nodes are satellites, edges are predicted conjunctions");
      await pause(page, 2500);
      const optimum = page.getByText("Show optimum");
      if (await optimum.isVisible({ timeout: 15_000 }).catch(() => false)) {
        await caption(page, "Exact optimum from CP-SAT: the minimum set of maneuvers");
        await click(page, optimum, { wait: 2500 });
      }
      await caption(page, "The QUBO matrix the quantum circuit minimizes");
      await click(page, page.getByRole("tab", { name: "QUBO" }), { wait: 3000 });
    },
  },
  {
    name: "QAOA run",
    run: async (page) => {
      if (!state.instanceId) throw new Error("no instance from the previous scene");
      await go(page, `/run?instance=${state.instanceId}`);
      await caption(page, "Run QAOA (p = 3) on a 12-qubit statevector simulator");
      state.qaoaRunId = await launchRun(page, "qaoa", { p: 3 });
      await caption(page, "Energy converges toward the ground state, streamed live over WebSocket");
      await page.locator('[data-testid="live-run"]').first().scrollIntoViewIfNeeded();
      await pause(page, 2500);
      await click(page, page.getByRole("link", { name: "Open result" }).first());
      await page.waitForURL(/\/runs\//, { timeout: 30_000 });
      await caption(page, "Best bitstring on the graph and the measured probability distribution");
      await pause(page, 2500);
      const histogram = page.locator('[data-testid="probability-histogram"]');
      if (await histogram.isVisible().catch(() => false)) {
        await histogram.scrollIntoViewIfNeeded();
        const bars = histogram.locator(".recharts-bar-rectangle");
        const count = Math.min(await bars.count(), 3);
        for (let i = 0; i < count; i++) await click(page, bars.nth(i), { wait: 1300 });
      }
      await pause(page, 1500);
    },
  },
  {
    name: "Compare",
    run: async (page) => {
      if (!state.instanceId || !state.qaoaRunId) throw new Error("no QAOA run to compare");
      await go(page, `/run?instance=${state.instanceId}`);
      await caption(page, "Same instance with the classical CP-SAT solver");
      state.cpsatRunId = await launchRun(page, "cpsat");
      await pause(page, 1200);
      await go(page, `/compare?instance=${state.instanceId}&a=${state.qaoaRunId}&b=${state.cpsatRunId}`);
      await caption(page, "QAOA vs CP-SAT: metrics side by side and where the solutions differ");
      await page.mouse.move(720, 450, { steps: 30 });
      await pause(page, 3000);
      await page.mouse.wheel(0, 500);
      await pause(page, 3000);
    },
  },
  {
    name: "Benchmarks",
    run: async (page) => {
      await go(page, "/benchmarks");
      await caption(page, "4,896 benchmark runs across 8 experiments");
      await pause(page, 1800);
      const link = page.locator('a[href^="/benchmarks/"]').filter({ hasText: /depth/i }).first();
      await click(page, (await link.count()) ? link : page.locator('a[href^="/benchmarks/"]').first());
      await page.waitForURL(/\/benchmarks\/[^/]+$/, { timeout: 30_000 });
      await pause(page, 1500);
      const depth = page.getByRole("tab", { name: "Ratio vs depth" });
      if (await depth.isVisible().catch(() => false)) {
        await caption(page, "Expected approximation ratio rises with circuit depth p (95% CIs)");
        await click(page, depth, { wait: 3500 });
      }
      await caption(page, "Per-instance distributions");
      await click(page, page.getByRole("tab", { name: "Distributions" }), { wait: 3500 });
    },
  },
  {
    name: "Docking",
    run: async (page) => {
      await go(page, "/docking");
      await caption(page, "Second problem: scheduling spacecraft at station docking ports");
      const inst = page.locator("#dock-inst");
      if (await inst.isVisible({ timeout: 5000 }).catch(() => false)) {
        await selectByLabel(page, "#dock-inst", /./);
        await pause(page, 1500);
        await selectByLabel(page, "#dock-a", /./);
      }
      await page.mouse.move(720, 500, { steps: 30 });
      await pause(page, 4000);
    },
  },
  {
    name: "Outro",
    run: async (page) => {
      await go(page, "/");
      await caption(page, "Open source · reproducible · github.com/AbdullahAli2005/qaoa-orbital-optimizer");
      await pause(page, 4000);
      await caption(page, null);
      await pause(page, 600);
    },
  },
];

async function main() {
  log(`recording ${BASE} -> ${OUT}`);
  const health = await fetch(`${BASE}/api/v1/health`).catch(() => null);
  if (!health?.ok) {
    console.error(`error: ${BASE}/api/v1/health is not reachable. Start the app first (make dev).`);
    process.exit(1);
  }
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  const videoDir = fs.mkdtempSync(path.join(path.dirname(OUT), ".rec-"));
  const browser = await chromium.launch({ headless: process.env.DEMO_HEADED !== "1" });
  const context = await browser.newContext({
    viewport: SIZE,
    deviceScaleFactor: 1,
    colorScheme: "light",
    recordVideo: { dir: videoDir, size: SIZE },
  });
  await context.addInitScript(OVERLAY);
  const page = await context.newPage();
  page.setDefaultTimeout(30_000);

  const skipped = [];
  for (const scene of SCENES) {
    const t0 = Date.now();
    try {
      log(`scene: ${scene.name}`);
      await scene.run(page);
      log(`  done in ${((Date.now() - t0) / 1000).toFixed(1)} s`);
    } catch (err) {
      skipped.push(scene.name);
      log(`  skipped ${scene.name}: ${err instanceof Error ? err.message.split("\n")[0] : err}`);
      await caption(page, null).catch(() => {});
    }
  }

  const video = page.video();
  await context.close();
  await browser.close();
  const raw = await video.path();
  fs.mkdirSync(path.dirname(OUT), { recursive: true });
  fs.renameSync(raw, OUT);
  fs.rmSync(videoDir, { recursive: true, force: true });

  log(`saved ${OUT}`);
  if (skipped.length) log(`skipped scenes: ${skipped.join(", ")}`);
  log("tip: ffmpeg -i demo.webm -c:v libx264 -crf 20 -pix_fmt yuv420p demo.mp4");
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
