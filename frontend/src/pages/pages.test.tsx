/** Page-level tests: the whole app rendered at a route against fixture API responses. */
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useSettings } from "@/store/settings";
import { fixtures, health, mockFetch, renderApp, type FetchMock } from "@/test/utils";

class FakeWebSocket {
  static instances: FakeWebSocket[] = [];
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onclose: ((e: { code: number }) => void) | null = null;
  constructor(public url: string) {
    FakeWebSocket.instances.push(this);
  }
  close() {
    this.onclose?.({ code: 1000 });
  }
  emit(msg: unknown) {
    this.onmessage?.({ data: JSON.stringify(msg) });
  }
}

let api: FetchMock;

beforeEach(() => {
  api = mockFetch();
  FakeWebSocket.instances = [];
  vi.stubGlobal("WebSocket", FakeWebSocket);
  useSettings.setState({ apiKey: "", theme: "light" });
});

afterEach(() => vi.unstubAllGlobals());

describe("app shell", () => {
  it("shows API status and navigation", async () => {
    renderApp("/");
    expect(await screen.findByText("API ok · v0.1.0")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /Benchmarks/ }).length).toBeGreaterThan(0);
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("reports an unreachable API", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new TypeError("Failed to fetch")));
    renderApp("/");
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });

  it("shows a banner on a read-only demo deployment", async () => {
    api.route("GET", /\/api\/v1\/health$/, () => ({ ...health, read_only: true }));
    renderApp("/");
    expect(await screen.findByText(/Read-only demo/)).toBeInTheDocument();
  });

  it("renders a not-found page", async () => {
    renderApp("/nope");
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });

  it("switches theme", async () => {
    renderApp("/");
    const [dark] = await screen.findAllByRole("radio", { name: "Dark" });
    fireEvent.click(dark!);
    expect(document.documentElement.classList.contains("dark")).toBe(true);
    fireEvent.click(screen.getAllByRole("radio", { name: "Light" })[0]!);
    expect(document.documentElement.classList.contains("dark")).toBe(false);
  });
});

describe("dashboard", () => {
  it("lists recent runs and benchmarks", async () => {
    renderApp("/");
    expect(await screen.findByText(fixtures.run.id)).toBeInTheDocument();
    expect(await screen.findByText("fx")).toBeInTheDocument();
  });
});

describe("instances", () => {
  it("lists instances and opens the detail view with graph and optimum", async () => {
    renderApp("/instances");
    const link = await screen.findByRole("link", { name: fixtures.instance.name });
    fireEvent.click(link);
    expect(await screen.findByRole("heading", { name: fixtures.instance.name })).toBeInTheDocument();
    expect(await screen.findByTestId("graph-view")).toBeInTheDocument();
    expect(screen.getByText("Optimum")).toBeInTheDocument();
  });

  it("creates a synthetic instance and navigates to it", async () => {
    renderApp("/instances");
    fireEvent.click(await screen.findByRole("button", { name: /New instance/ }));
    const form = await screen.findByRole("form", { name: "Create instance" });
    fireEvent.change(within(form).getByLabelText("Nodes (qubits)"), { target: { value: "8" } });
    fireEvent.change(within(form).getByLabelText(/Graph parameter/), { target: { value: "0.5" } });
    fireEvent.click(within(form).getByRole("button", { name: "Create instance" }));
    await screen.findByRole("heading", { name: fixtures.instance.name });
    const post = api.calls.find((c) => c.method === "POST" && c.url.pathname === "/api/v1/instances");
    expect(post?.body).toMatchObject({ spec: { source: "synthetic", n: 8, params: { p: 0.5 } }, compute_optimum: true });
  });

  it("shows server validation errors from problem+json", async () => {
    api.route("POST", /\/api\/v1\/instances$/, () => [422, { status: 422, title: "Unprocessable", detail: "request validation failed", errors: [{ loc: ["body", "spec", "n"], msg: "too small" }] }]);
    renderApp("/instances");
    fireEvent.click(await screen.findByRole("button", { name: /New instance/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Create instance" }));
    expect(await screen.findByText(/spec\.n: too small/)).toBeInTheDocument();
  });

  it("renders the QUBO heatmap tab", async () => {
    renderApp(`/instances/${fixtures.instance.id}`);
    const tab = await screen.findByRole("tab", { name: "QUBO" });
    fireEvent.mouseDown(tab);
    fireEvent.click(tab);
    expect(await screen.findByTestId("qubo-heatmap")).toBeInTheDocument();
  });
});

describe("runs", () => {
  it("launches a run with only the changed parameters and streams progress", async () => {
    api.route("GET", /\/api\/v1\/runs\/run_[^/]+$/, () => ({ ...fixtures.run, status: "running", finished_at: null }));
    renderApp(`/run?instance=${fixtures.instance.id}&solver=qaoa`);
    const p = await screen.findByLabelText("P");
    fireEvent.change(p, { target: { value: "2" } });
    fireEvent.click(screen.getByRole("button", { name: /^Run$/ }));
    await waitFor(() => expect(api.calls.some((c) => c.method === "POST" && c.url.pathname === "/api/v1/runs")).toBe(true));
    const post = api.calls.find((c) => c.method === "POST" && c.url.pathname === "/api/v1/runs")!;
    expect(post.body).toEqual({ instance_id: fixtures.instance.id, solver: "qaoa", config: { p: 2 }, seed: 0 });

    // The launched run (queued) opens a WebSocket and plots streamed points.
    await waitFor(() => expect(FakeWebSocket.instances.length).toBeGreaterThan(0));
    const ws = FakeWebSocket.instances.at(-1)!;
    expect(ws.url).toMatch(new RegExp(`/ws/runs/${fixtures.run.id}$`));
    ws.onopen?.();
    ws.emit({ type: "status", status: "running" });
    ws.emit({ type: "progress", iteration: 0, value: 30, elapsed_s: 0.1 });
    ws.emit({ type: "progress", iteration: 1, value: 25, elapsed_s: 0.2 });
    expect((await screen.findAllByText(/2 evaluations/)).length).toBeGreaterThan(0);
  });

  it("blocks instances above the solver's qubit limit", async () => {
    api.route("GET", /\/api\/v1\/instances\/inst_[^/]+$/, () => ({ ...fixtures.instance, n_qubits: 40 }));
    renderApp(`/run?instance=${fixtures.instance.id}&solver=qaoa`);
    expect(await screen.findByText(/supports at most 22 qubits/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^Run$/ })).toBeDisabled();
  });

  it("shows a finished run: stats, graph overlay and distribution", async () => {
    renderApp(`/runs/${fixtures.run.id}`);
    expect(await screen.findByText("Approx. ratio")).toBeInTheDocument();
    expect(await screen.findByTestId("graph-view")).toBeInTheDocument();
    expect(await screen.findByTestId("probability-histogram")).toBeInTheDocument();
    expect(screen.getByText(/Most probable outcome/)).toBeInTheDocument();
    // finished runs do not open a socket
    expect(FakeWebSocket.instances).toHaveLength(0);
  });

  it("compares two runs side by side", async () => {
    const classical = { ...fixtures.run, id: "run_classical000001", solver: "cpsat", config: {}, bitstring: "101001", approx_ratio: 1, success_prob: 1, wall_time_s: 0.01 };
    api.route("GET", /\/api\/v1\/runs$/, () => ({ items: [fixtures.run, classical], total: 2, offset: 0, limit: 200 }));
    api.route("GET", /\/api\/v1\/runs\/run_classical000001$/, () => classical);
    renderApp(`/compare?instance=${fixtures.instance.id}`);
    expect(await screen.findByText("Where the decisions differ")).toBeInTheDocument();
    expect(screen.getAllByText(/A · qaoa p=1/).length).toBeGreaterThan(0);
    expect(screen.getAllByText(/cpsat/).length).toBeGreaterThan(0);
  });
});

describe("benchmarks", () => {
  it("validates YAML before submitting", async () => {
    renderApp("/benchmarks");
    const editor = await screen.findByLabelText("Experiment YAML");
    fireEvent.change(editor, { target: { value: "name: x\ninstances: []\nsolvers: []" } });
    expect(screen.getByTestId("config-summary")).toHaveTextContent("`instances` must be a non-empty list");
    expect(screen.getByRole("button", { name: /Start experiment/ })).toBeDisabled();
  });

  it("shows results with the comparison table and scaling tab", async () => {
    renderApp(`/benchmarks/${fixtures.benchmark.id}`);
    expect(await screen.findByText("Solver comparison")).toBeInTheDocument();
    expect((await screen.findAllByRole("cell", { name: "greedy" })).length).toBeGreaterThan(0);
    expect(screen.getByRole("link", { name: /Runs CSV/ })).toHaveAttribute("href", `/api/v1/benchmarks/${fixtures.benchmark.id}/export?format=csv`);
  });
});

describe("orbits", () => {
  it("screens conjunctions and selects an event (3D falls back without WebGL)", async () => {
    renderApp("/orbits");
    expect(await screen.findByTestId("orbit-scene-fallback")).toBeInTheDocument();
    const first = (fixtures.conjunctions.events as { primary_name: string }[]).slice().sort(() => 0)[0]!;
    const cells = await screen.findAllByText(first.primary_name);
    fireEvent.click(cells[0]!);
    await waitFor(() => expect(screen.getByTestId("scene-time").textContent).toMatch(/2026-10-18/));
    const conjCall = api.calls.find((c) => c.url.pathname === "/api/v1/orbits/conjunctions");
    expect(conjCall?.body).toMatchObject({ snapshot_id: "snap_2026-10-18_celestrak_stations", threshold_km: 10 });
  });
});

describe("api key", () => {
  it("sends X-API-Key on writes only", async () => {
    useSettings.setState({ apiKey: "s3cret" });
    const seen: { method: string; key: string | null }[] = [];
    const inner = globalThis.fetch;
    vi.stubGlobal("fetch", (req: Request) => {
      seen.push({ method: req.method, key: req.headers.get("X-API-Key") });
      return inner(req);
    });
    renderApp("/instances");
    fireEvent.click(await screen.findByRole("button", { name: /New instance/ }));
    fireEvent.click(await screen.findByRole("button", { name: "Create instance" }));
    await waitFor(() => expect(seen.some((s) => s.method === "POST")).toBe(true));
    expect(seen.find((s) => s.method === "POST")?.key).toBe("s3cret");
    expect(seen.filter((s) => s.method === "GET").every((s) => s.key === null)).toBe(true);
  });
});
