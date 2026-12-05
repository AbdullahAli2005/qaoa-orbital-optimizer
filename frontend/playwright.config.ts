/**
 * Playwright smoke test (F-16): create instance → run → view result against a real backend.
 *
 * Not run on the dev machine (no browsers installed there). On a machine with browsers:
 *   pnpm exec playwright install chromium
 *   make dev-backend   # API on :8000 (JOB_EXECUTOR=thread is fine)
 *   pnpm e2e           # starts Vite on :5173 automatically
 * Set E2E_BASE_URL to test an already running deployment instead (e.g. docker compose).
 */
import { defineConfig, devices } from "@playwright/test";

const baseURL = process.env.E2E_BASE_URL ?? "http://localhost:5173";

export default defineConfig({
  testDir: "./e2e",
  timeout: 120_000,
  expect: { timeout: 30_000 },
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: { baseURL, trace: "retain-on-failure", screenshot: "only-on-failure" },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: process.env.E2E_BASE_URL
    ? undefined
    : { command: "pnpm dev --port 5173 --strictPort", url: baseURL, reuseExistingServer: true, timeout: 120_000 },
});
