/** Pure transforms from benchmark results/rows to chart data (F-12, F-13). */
import { parse } from "yaml";

import type { BenchmarkRow, ResultGroup } from "@/api/types";

export const METRICS: Record<string, { label: string; percent?: boolean; log?: boolean; higherIsBetter?: boolean }> = {
  approx_ratio: { label: "Approximation ratio", higherIsBetter: true },
  success_probability: { label: "Success probability", percent: true, higherIsBetter: true },
  is_optimal: { label: "Optimal-solution rate", percent: true, higherIsBetter: true },
  feasibility_rate: { label: "Feasibility rate", percent: true, higherIsBetter: true },
  energy_gap: { label: "Relative energy gap" },
  wall_time_s: { label: "Wall time (s)", log: true },
  n_evals: { label: "Objective evaluations", log: true },
};

export interface SeriesPoint {
  x: number;
  [series: string]: number | [number, number] | null;
}

/**
 * Groups → one row per x with a column per series (mean) and `${series}__err` holding
 * [mean-ci_low, ci_high-mean] for Recharts' ErrorBar.
 */
export function toSeries(
  groups: ResultGroup[],
  seriesKey: string,
  xKey: string,
  metric: string,
): { data: SeriesPoint[]; series: string[] } {
  const byX = new Map<number, SeriesPoint>();
  const series = new Set<string>();
  for (const g of groups) {
    const x = Number(g[xKey]);
    const mean = g[`${metric}_mean`];
    if (!Number.isFinite(x) || typeof mean !== "number") continue;
    const name = String(g[seriesKey] ?? "—");
    series.add(name);
    const row = byX.get(x) ?? { x };
    row[name] = mean;
    const lo = g[`${metric}_ci_low`];
    const hi = g[`${metric}_ci_high`];
    row[`${name}__err`] =
      typeof lo === "number" && typeof hi === "number" ? [Math.max(0, mean - lo), Math.max(0, hi - mean)] : null;
    byX.set(x, row);
  }
  return {
    data: [...byX.values()].sort((a, b) => a.x - b.x),
    series: [...series].sort(naturalCompare),
  };
}

export function naturalCompare(a: string, b: string): number {
  return a.localeCompare(b, undefined, { numeric: true, sensitivity: "base" });
}

export interface BoxStats {
  label: string;
  n: number;
  min: number;
  q1: number;
  median: number;
  q3: number;
  max: number;
  mean: number;
  lowWhisker: number;
  highWhisker: number;
  outliers: number[];
}

function quantile(sorted: number[], q: number): number {
  if (sorted.length === 1) return sorted[0]!;
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo]! + (sorted[hi]! - sorted[lo]!) * (pos - lo);
}

/** Tukey box statistics (whiskers at the furthest points within 1.5 IQR). */
export function boxStats(label: string, values: number[]): BoxStats | null {
  const v = values.filter((x) => Number.isFinite(x)).sort((a, b) => a - b);
  if (v.length === 0) return null;
  const q1 = quantile(v, 0.25);
  const q3 = quantile(v, 0.75);
  const iqr = q3 - q1;
  const loFence = q1 - 1.5 * iqr;
  const hiFence = q3 + 1.5 * iqr;
  const inside = v.filter((x) => x >= loFence && x <= hiFence);
  return {
    label,
    n: v.length,
    min: v[0]!,
    q1,
    median: quantile(v, 0.5),
    q3,
    max: v[v.length - 1]!,
    mean: v.reduce((a, b) => a + b, 0) / v.length,
    lowWhisker: inside[0] ?? v[0]!,
    highWhisker: inside[inside.length - 1] ?? v[v.length - 1]!,
    outliers: v.filter((x) => x < loFence || x > hiFence),
  };
}

/** Successful rows → box stats per `groupKey` for one metric. */
export function boxesBy(rows: BenchmarkRow[], groupKey: string, metric: string): BoxStats[] {
  const groups = new Map<string, number[]>();
  for (const r of rows) {
    if (r.status !== "ok") continue;
    const value = r[metric];
    if (typeof value !== "number") continue;
    const key = String(r[groupKey] ?? "—");
    groups.set(key, [...(groups.get(key) ?? []), value]);
  }
  return [...groups.entries()]
    .sort(([a], [b]) => naturalCompare(a, b))
    .map(([k, vals]) => boxStats(k, vals))
    .filter((b): b is BoxStats => b !== null);
}

export const QUANTUM_SOLVERS = new Set(["qaoa", "cvar_qaoa", "warm_start_qaoa", "recursive_qaoa", "ma_qaoa"]);

export function isQuantum(solver: string): boolean {
  return QUANTUM_SOLVERS.has(solver) || solver.includes("qaoa");
}

/** Does the experiment vary QAOA depth (so a ratio-vs-p chart makes sense)? */
export function hasDepthSweep(rows: BenchmarkRow[]): boolean {
  return new Set(rows.filter((r) => typeof r.p === "number").map((r) => r.p)).size > 1;
}

export function hasSizeSweep(rows: BenchmarkRow[]): boolean {
  return new Set(rows.map((r) => r.n_qubits)).size > 1;
}

export interface ConfigSummary {
  ok: boolean;
  error?: string;
  name?: string;
  nInstanceSpecs?: number;
  nSolvers?: number;
  seeds?: number;
  estimate?: number;
}

/** Parse + sanity-check an experiment YAML in the browser (the server validates fully). */
export function summarizeConfig(text: string): ConfigSummary {
  let doc: unknown;
  try {
    doc = parse(text);
  } catch (e) {
    return { ok: false, error: (e as Error).message.split("\n")[0] };
  }
  if (!doc || typeof doc !== "object" || Array.isArray(doc)) return { ok: false, error: "top level must be a mapping" };
  const d = doc as Record<string, unknown>;
  if (typeof d.name !== "string" || !d.name) return { ok: false, error: "`name` is required" };
  const instances = Array.isArray(d.instances) ? (d.instances as Record<string, unknown>[]) : [];
  const solvers = Array.isArray(d.solvers) ? (d.solvers as Record<string, unknown>[]) : [];
  if (!instances.length) return { ok: false, error: "`instances` must be a non-empty list" };
  if (!solvers.length) return { ok: false, error: "`solvers` must be a non-empty list" };
  const globalSeeds = Array.isArray(d.seeds) ? d.seeds.length : 1;
  const nInstances = instances.reduce((acc, spec) => {
    const sizes = Array.isArray(spec.sizes) ? spec.sizes.length : 1;
    const seeds = Array.isArray(spec.seeds) ? spec.seeds.length : 1;
    return acc + sizes * seeds;
  }, 0);
  const variants = solvers.reduce((acc, s) => {
    const grid = (s.grid && typeof s.grid === "object" ? s.grid : {}) as Record<string, unknown>;
    const combos = Object.values(grid).reduce<number>((m, v) => m * (Array.isArray(v) ? v.length : 1), 1);
    const seeds = Array.isArray(s.seeds) ? s.seeds.length : globalSeeds;
    return acc + combos * seeds;
  }, 0);
  return {
    ok: true,
    name: d.name,
    nInstanceSpecs: nInstances,
    nSolvers: solvers.length,
    seeds: globalSeeds,
    estimate: nInstances * variants,
  };
}

export const EXAMPLE_CONFIG = `# Quick depth sweep: QAOA p = 1..3 vs classical baselines
name: quick-depth-sweep
description: QAOA depth vs approximation ratio on small vertex-cover instances
seeds: [0, 1]
instances:
  - kind: synthetic
    problem: vertex_cover
    family: erdos_renyi
    sizes: [6, 8]
    seeds: [0, 1]
    params: {p: 0.4}
solvers:
  - name: cpsat
    seeds: [0]
  - name: greedy
    seeds: [0]
  - name: qaoa
    label: "qaoa-p{p}"
    config: {maxiter: 60}
    grid: {p: [1, 2, 3]}
options:
  workers: 2
  timeout_s: 300
`;
