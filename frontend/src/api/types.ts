/** Friendly aliases for generated schema types, plus shapes the API returns as free-form JSON. */
import type { Schemas } from "./client";

export type Health = Schemas["Health"];
export type SolverMeta = Schemas["SolverMeta"];
export type Snapshot = Schemas["SnapshotOut"];
export type SnapshotDetail = Schemas["SnapshotDetail"];
export type CatalogObject = Schemas["CatalogObjectOut"];
export type FetchSnapshotRequest = Schemas["FetchSnapshotRequest"];
export type FetchSnapshotResponse = Schemas["FetchSnapshotResponse"];
export type Instance = Schemas["InstanceOut"];
export type InstanceDetail = Schemas["InstanceDetail"];
export type CreateInstanceRequest = Schemas["CreateInstanceRequest"];
export type Qubo = Schemas["QuboOut"];
export type Optimum = Schemas["OptimumOut"];
export type Run = Schemas["RunOut"];
export type RunDetail = Schemas["RunDetail"];
export type RunStatus = Run["status"];
export type CreateRunRequest = Schemas["CreateRunRequest"];
export type TracePoint = Schemas["TracePointOut"];
export type RunTrace = Schemas["RunTrace"];
export type RunDistribution = Schemas["RunDistribution"];
export type DistributionEntry = Schemas["DistributionEntry"];
export type Benchmark = Schemas["BenchmarkOut"];
export type BenchmarkDetail = Schemas["BenchmarkDetail"];
export type BenchmarkStatus = Benchmark["status"];
export type BenchmarkResults = Schemas["BenchmarkResults"];
export type CreateBenchmarkRequest = Schemas["CreateBenchmarkRequest"];
export type PropagateRequest = Schemas["PropagateRequest"];
export type PropagateResponse = Schemas["PropagateResponse"];
export type ConjunctionRequest = Schemas["ConjunctionRequest"];
export type ConjunctionResponse = Schemas["ConjunctionResponse"];
export type WindowsRequest = Schemas["WindowsRequest"];
export type WindowsResponse = Schemas["WindowsResponse"];

export interface Page<T> {
  items: T[];
  total: number;
  offset: number;
  limit: number;
}

/** A node of an instance graph (NetworkX node-link JSON). `id` is the qubit index. */
export interface GraphNode {
  id: number;
  label?: string;
  weight?: number;
  // P1 (collision avoidance)
  norad_id?: number;
  name?: string;
  object_type?: string;
  maneuverable?: boolean;
  cost?: number;
  // P2 (docking)
  vehicle?: string;
  kind?: string;
  port?: string;
  corridor?: string;
  start_slot?: number;
  end_slot?: number;
  priority?: number;
  [key: string]: unknown;
}

export interface GraphEdge {
  source: number;
  target: number;
  n_events?: number;
  min_miss_km?: number;
  max_pc?: number;
  max_risk_score?: number;
  first_tca?: string;
  [key: string]: unknown;
}

export interface InstanceGraph {
  nodes: GraphNode[];
  edges: GraphEdge[];
}

export interface ConjunctionEvent {
  primary_norad: number;
  secondary_norad: number;
  primary_name: string;
  secondary_name: string;
  tca: string;
  miss_distance_km: number;
  relative_speed_km_s: number;
  pc: number;
  risk_score: number;
  risk_level: "low" | "medium" | "high";
}

export interface LightingInterval {
  kind: "sunlit" | "penumbra" | "umbra";
  start: string;
  end: string;
  duration_s: number;
}

/** One raw benchmark run (GET /benchmarks/{id}/export?format=json). */
export interface BenchmarkRow {
  run_id: string;
  instance_id: string;
  solver: string;
  solver_label: string;
  seed: number;
  status: "ok" | "error" | "timeout";
  error: string | null;
  source: string;
  kind: string;
  n_qubits: number;
  p: number | null;
  approx_ratio: number | null;
  success_probability: number | null;
  feasibility_rate: number | null;
  wall_time_s: number | null;
  objective: number | null;
  optimum: number | null;
  feasible: boolean | null;
  is_optimal: number | null;
  two_qubit_gates: number | null;
  depth: number | null;
  [key: string]: unknown;
}

/** One aggregated group (GET /benchmarks/{id}/results). */
export type ResultGroup = Record<string, string | number | null>;

export const TERMINAL_RUN: ReadonlySet<RunStatus> = new Set([
  "succeeded",
  "failed",
  "timeout",
  "cancelled",
]);
export const TERMINAL_BENCHMARK: ReadonlySet<BenchmarkStatus> = new Set([
  "completed",
  "failed",
  "cancelled",
]);
