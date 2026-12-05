/** Test helpers: a fetch mock routing API calls to fixture JSON, and a render wrapper. */
import { QueryClient } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { MemoryRouter } from "react-router";
import { vi } from "vitest";

import { AppRoutes, Providers } from "@/App";

import benchmark from "./fixtures/benchmark.json";
import conjunctions from "./fixtures/conjunctions.json";
import distribution from "./fixtures/distribution.json";
import dockingInstance from "./fixtures/docking_instance.json";
import instance from "./fixtures/instance.json";
import p1Instance from "./fixtures/p1_instance.json";
import propagate from "./fixtures/propagate.json";
import qubo from "./fixtures/qubo.json";
import results from "./fixtures/results.json";
import resultsBySize from "./fixtures/results_by_size.json";
import run from "./fixtures/run.json";
import solvers from "./fixtures/solvers.json";
import trace from "./fixtures/trace.json";

export const fixtures = {
  benchmark,
  conjunctions,
  distribution,
  dockingInstance,
  instance,
  p1Instance,
  propagate,
  qubo,
  results,
  resultsBySize,
  run,
  solvers,
  trace,
};

export const health = {
  status: "ok",
  version: "0.1.0",
  database: "ok",
  job_executor: "thread",
  active_runs: 0,
  active_benchmarks: 0,
  versions: { qiskit: "2.5.2" },
};

const { graph: _g, params: _p, summary: _s, metadata: _m, optimum: _o, ...instanceOut } = instance;
void [_g, _p, _s, _m, _o];

const page = <T,>(items: T[]) => ({ items, total: items.length, offset: 0, limit: 50 });

const snapshot = {
  id: "snap_2026-10-18_celestrak_stations",
  source: "celestrak",
  group: "stations",
  date: "2026-10-18",
  fetched_at: "2026-10-18T17:06:19Z",
  format: "omm_json",
  n_objects: 21,
  sha256: "d89e29bce06186d19c96feed3114d89300cb16a54db52bdb592cc9781ee39752",
};

export type Handler = (url: URL, init: { method: string; body: unknown }) => unknown;

/** Default routes; tests may override any (method + path regex → JSON body or [status, body]). */
export function defaultRoutes(): [string, RegExp, Handler][] {
  return [
    ["GET", /\/api\/v1\/health$/, () => health],
    ["GET", /\/api\/v1\/meta\/solvers$/, () => solvers],
    ["GET", /\/api\/v1\/data\/snapshots$/, () => [snapshot]],
    ["GET", /\/api\/v1\/data\/snapshots\/[^/]+$/, () => ({ ...snapshot, manifest: {}, object_types: { payload: 21 } })],
    ["GET", /\/api\/v1\/data\/objects\/[^/]+$/, () => page([])],
    ["GET", /\/api\/v1\/instances$/, () => page([instanceOut])],
    ["GET", /\/api\/v1\/instances\/inst_[^/]+\/qubo$/, () => qubo],
    ["GET", /\/api\/v1\/instances\/inst_[^/]+$/, () => instance],
    ["POST", /\/api\/v1\/instances$/, () => [201, instance]],
    ["GET", /\/api\/v1\/runs$/, () => page([run])],
    ["GET", /\/api\/v1\/runs\/[^/]+\/trace$/, () => trace],
    ["GET", /\/api\/v1\/runs\/[^/]+\/distribution$/, () => distribution],
    ["GET", /\/api\/v1\/runs\/[^/]+$/, () => run],
    ["POST", /\/api\/v1\/runs$/, (_u, init) => [202, { ...run, ...(init.body as object), status: "queued" }]],
    ["GET", /\/api\/v1\/benchmarks$/, () => page([benchmark])],
    ["GET", /\/api\/v1\/benchmarks\/[^/]+\/results$/, (u) => (u.searchParams.getAll("group_by").includes("n_qubits") ? resultsBySize : results)],
    ["GET", /\/api\/v1\/benchmarks\/[^/]+\/export$/, () => []],
    ["GET", /\/api\/v1\/benchmarks\/[^/]+$/, () => benchmark],
    ["POST", /\/api\/v1\/orbits\/conjunctions$/, () => conjunctions],
    ["POST", /\/api\/v1\/orbits\/propagate$/, () => propagate],
  ];
}

export interface FetchMock {
  calls: { method: string; url: URL; body: unknown }[];
  route: (method: string, path: RegExp, handler: Handler) => void;
}

export function mockFetch(): FetchMock {
  const routes = defaultRoutes();
  const calls: FetchMock["calls"] = [];
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const req = input instanceof Request ? input : new Request(String(input), init);
    const url = new URL(req.url);
    const text = req.method === "GET" ? "" : await req.clone().text();
    const body = text ? JSON.parse(text) : undefined;
    calls.push({ method: req.method, url, body });
    const match = routes.find(([m, re]) => m === req.method && re.test(url.pathname));
    if (!match) return new Response(JSON.stringify({ status: 404, title: "Not Found", detail: `no mock for ${req.method} ${url.pathname}` }), { status: 404, headers: { "content-type": "application/problem+json" } });
    const out = match[2](url, { method: req.method, body });
    const [status, payload] = Array.isArray(out) && out.length === 2 && typeof out[0] === "number" ? (out as [number, unknown]) : [200, out];
    return new Response(JSON.stringify(payload), { status, headers: { "content-type": status >= 400 ? "application/problem+json" : "application/json" } });
  });
  vi.stubGlobal("fetch", fn);
  return {
    calls,
    route: (method, path, handler) => routes.unshift([method, path, handler]),
  };
}

export function testQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false }, mutations: { retry: false } } });
}

/** Render a component inside providers + router. */
export function renderWithProviders(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  return render(
    <Providers client={testQueryClient()}>
      <MemoryRouter initialEntries={[route]}>{ui}</MemoryRouter>
    </Providers>,
  );
}

/** Render the whole app at a route. */
export function renderApp(route = "/") {
  return renderWithProviders(<AppRoutes />, { route });
}
