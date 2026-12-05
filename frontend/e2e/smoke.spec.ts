/** Smoke path from the spec (§14): create instance → run → view result. Needs a live backend. */
import { expect, test } from "@playwright/test";

test("create a synthetic instance, run QAOA, inspect the result", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByTestId("api-status").first()).toContainText("API ok");

  // 1. Create a small synthetic vertex-cover instance (seeded by time so it is new).
  await page.goto("/instances");
  await page.getByRole("button", { name: "New instance" }).click();
  const form = page.getByRole("form", { name: "Create instance" });
  await form.getByLabel("Nodes (qubits)").fill("6");
  await form.getByLabel("Seed").fill(String(Date.now() % 100000));
  await form.getByRole("button", { name: "Create instance" }).click();
  await expect(page.getByTestId("graph-view")).toBeVisible();
  await expect(page.getByText("Optimum").first()).toBeVisible();

  // 2. Launch QAOA (p = 1, few iterations) from the instance page.
  await page.getByRole("link", { name: "Run solver" }).click();
  await page.getByRole("radio", { name: /qaoa/ }).first().click();
  await page.getByLabel("P", { exact: true }).fill("1");
  await page.getByLabel("Maxiter").fill("20");
  await page.getByRole("button", { name: "Run", exact: true }).click();

  // 3. Live panel → result page.
  const live = page.getByTestId("live-run").first();
  await expect(live.getByText("succeeded")).toBeVisible({ timeout: 90_000 });
  await live.getByRole("link", { name: "Open result" }).click();
  await expect(page.getByText("Approx. ratio")).toBeVisible();
  await expect(page.getByTestId("graph-view")).toBeVisible();
  await expect(page.getByTestId("convergence-chart")).toBeVisible();
  await expect(page.getByTestId("probability-histogram")).toBeVisible();
});

test("benchmark list and docking pages render", async ({ page }) => {
  await page.goto("/benchmarks");
  await expect(page.getByLabel("Experiment YAML")).toBeVisible();
  await page.goto("/docking");
  await expect(page.getByRole("heading", { name: "Docking schedule" })).toBeVisible();
});
