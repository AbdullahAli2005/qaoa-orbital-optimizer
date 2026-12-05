/** TanStack Query hooks, one per API resource (F-03). */
import {
  keepPreviousData,
  useMutation,
  useQuery,
  useQueryClient,
  type UseQueryOptions,
} from "@tanstack/react-query";

import { api, fetchText, unwrap } from "./client";
import {
  TERMINAL_BENCHMARK,
  TERMINAL_RUN,
  type Benchmark,
  type BenchmarkDetail,
  type BenchmarkResults,
  type BenchmarkRow,
  type BenchmarkStatus,
  type CatalogObject,
  type ConjunctionRequest,
  type ConjunctionResponse,
  type CreateBenchmarkRequest,
  type CreateInstanceRequest,
  type CreateRunRequest,
  type FetchSnapshotRequest,
  type FetchSnapshotResponse,
  type Health,
  type Instance,
  type InstanceDetail,
  type Optimum,
  type Page,
  type PropagateRequest,
  type PropagateResponse,
  type Qubo,
  type Run,
  type RunDetail,
  type RunDistribution,
  type RunStatus,
  type RunTrace,
  type Snapshot,
  type SnapshotDetail,
  type SolverMeta,
  type WindowsRequest,
  type WindowsResponse,
} from "./types";

export const keys = {
  health: ["health"] as const,
  solvers: ["solvers"] as const,
  snapshots: (f?: object) => ["snapshots", f ?? {}] as const,
  snapshot: (id: string) => ["snapshot", id] as const,
  objects: (id: string, f: object) => ["objects", id, f] as const,
  instances: (f?: object) => ["instances", f ?? {}] as const,
  instance: (id: string) => ["instance", id] as const,
  qubo: (id: string) => ["qubo", id] as const,
  runs: (f?: object) => ["runs", f ?? {}] as const,
  run: (id: string) => ["run", id] as const,
  trace: (id: string) => ["trace", id] as const,
  distribution: (id: string, k: number) => ["distribution", id, k] as const,
  benchmarks: (f?: object) => ["benchmarks", f ?? {}] as const,
  benchmark: (id: string) => ["benchmark", id] as const,
  results: (id: string, g?: string[]) => ["results", id, g ?? []] as const,
  rows: (id: string) => ["rows", id] as const,
};

type Opts<T> = Omit<UseQueryOptions<T, Error, T, readonly unknown[]>, "queryKey" | "queryFn">;

// ------------------------------------------------------------------ meta

export function useHealth() {
  return useQuery({
    queryKey: keys.health,
    queryFn: () => unwrap<Health>(api.GET("/api/v1/health")),
    refetchInterval: 15_000,
    retry: false,
  });
}

export function useSolvers() {
  return useQuery({
    queryKey: keys.solvers,
    queryFn: () => unwrap<SolverMeta[]>(api.GET("/api/v1/meta/solvers")),
    staleTime: 5 * 60_000,
  });
}

// ------------------------------------------------------------------ data

export function useSnapshots(filters: { source?: string; group?: string } = {}) {
  return useQuery({
    queryKey: keys.snapshots(filters),
    queryFn: () =>
      unwrap<Snapshot[]>(api.GET("/api/v1/data/snapshots", { params: { query: filters } })),
  });
}

export function useSnapshot(id: string | undefined) {
  return useQuery({
    queryKey: keys.snapshot(id ?? ""),
    queryFn: () =>
      unwrap<SnapshotDetail>(
        api.GET("/api/v1/data/snapshots/{snapshot_id}", {
          params: { path: { snapshot_id: id! } },
        }),
      ),
    enabled: Boolean(id),
  });
}

export interface ObjectFilters {
  object_type?: "payload" | "rocket_body" | "debris" | "unknown";
  regime?: "leo" | "meo" | "geo" | "heo";
  name?: string;
  offset?: number;
  limit?: number;
}

export function useObjects(id: string | undefined, filters: ObjectFilters) {
  return useQuery({
    queryKey: keys.objects(id ?? "", filters),
    queryFn: () =>
      unwrap<Page<CatalogObject>>(
        api.GET("/api/v1/data/objects/{snapshot_id}", {
          params: { path: { snapshot_id: id! }, query: filters },
        }),
      ),
    enabled: Boolean(id),
    placeholderData: keepPreviousData,
  });
}

export function useFetchSnapshot() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: FetchSnapshotRequest) =>
      unwrap<FetchSnapshotResponse>(api.POST("/api/v1/data/snapshots", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["snapshots"] }),
  });
}

// ------------------------------------------------------------------ orbits

export function usePropagate(req: PropagateRequest | null, opts: Opts<PropagateResponse> = {}) {
  return useQuery({
    queryKey: ["propagate", req],
    queryFn: () => unwrap<PropagateResponse>(api.POST("/api/v1/orbits/propagate", { body: req! })),
    enabled: req !== null && req.norad_ids.length > 0,
    staleTime: Infinity,
    ...opts,
  });
}

export function useConjunctions(req: ConjunctionRequest | null) {
  return useQuery({
    queryKey: ["conjunctions", req],
    queryFn: () =>
      unwrap<ConjunctionResponse>(api.POST("/api/v1/orbits/conjunctions", { body: req! })),
    enabled: req !== null,
    staleTime: Infinity,
  });
}

export function useWindows(req: WindowsRequest | null) {
  return useQuery({
    queryKey: ["windows", req],
    queryFn: () => unwrap<WindowsResponse>(api.POST("/api/v1/orbits/windows", { body: req! })),
    enabled: req !== null,
    staleTime: Infinity,
  });
}

// ------------------------------------------------------------------ instances

export interface InstanceFilters {
  kind?: "vertex_cover" | "max_independent_set";
  source?: string;
  min_qubits?: number;
  max_qubits?: number;
  offset?: number;
  limit?: number;
}

export function useInstances(filters: InstanceFilters = {}) {
  return useQuery({
    queryKey: keys.instances(filters),
    queryFn: () =>
      unwrap<Page<Instance>>(api.GET("/api/v1/instances", { params: { query: filters } })),
    placeholderData: keepPreviousData,
  });
}

export function useInstance(id: string | undefined) {
  return useQuery({
    queryKey: keys.instance(id ?? ""),
    queryFn: () =>
      unwrap<InstanceDetail>(
        api.GET("/api/v1/instances/{instance_id}", { params: { path: { instance_id: id! } } }),
      ),
    enabled: Boolean(id),
    staleTime: 60_000,
  });
}

export function useQubo(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: keys.qubo(id ?? ""),
    queryFn: () =>
      unwrap<Qubo>(
        api.GET("/api/v1/instances/{instance_id}/qubo", {
          params: { path: { instance_id: id! } },
        }),
      ),
    enabled: Boolean(id) && enabled,
    staleTime: Infinity,
  });
}

export function useCreateInstance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateInstanceRequest) =>
      unwrap<InstanceDetail>(api.POST("/api/v1/instances", { body })),
    onSuccess: (inst) => {
      qc.setQueryData(keys.instance(inst.id), inst);
      void qc.invalidateQueries({ queryKey: ["instances"] });
    },
  });
}

export function useDeleteInstance() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap(api.DELETE("/api/v1/instances/{instance_id}", { params: { path: { instance_id: id } } })),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["instances"] });
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}

export function useComputeOptimum(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (force: boolean) =>
      unwrap<Optimum>(
        api.POST("/api/v1/instances/{instance_id}/optimum", {
          params: { path: { instance_id: id }, query: { force } },
        }),
      ),
    onSuccess: () => qc.invalidateQueries({ queryKey: keys.instance(id) }),
  });
}

// ------------------------------------------------------------------ runs

export interface RunFilters {
  instance_id?: string;
  solver?: string;
  status?: RunStatus;
  benchmark_id?: string;
  offset?: number;
  limit?: number;
}

export function useRuns(filters: RunFilters = {}, opts: Opts<Page<Run>> = {}) {
  return useQuery({
    queryKey: keys.runs(filters),
    queryFn: () => unwrap<Page<Run>>(api.GET("/api/v1/runs", { params: { query: filters } })),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some((r) => !TERMINAL_RUN.has(r.status)) ? 2000 : false,
    ...opts,
  });
}

export function useRun(id: string | undefined) {
  return useQuery({
    queryKey: keys.run(id ?? ""),
    queryFn: () =>
      unwrap<RunDetail>(api.GET("/api/v1/runs/{run_id}", { params: { path: { run_id: id! } } })),
    enabled: Boolean(id),
    // The WebSocket drives live updates; polling is a fallback if it is unavailable.
    refetchInterval: (q) => (q.state.data && !TERMINAL_RUN.has(q.state.data.status) ? 3000 : false),
  });
}

export function useTrace(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: keys.trace(id ?? ""),
    queryFn: () =>
      unwrap<RunTrace>(
        api.GET("/api/v1/runs/{run_id}/trace", { params: { path: { run_id: id! } } }),
      ),
    enabled: Boolean(id) && enabled,
  });
}

export function useDistribution(id: string | undefined, topK = 64, enabled = true) {
  return useQuery({
    queryKey: keys.distribution(id ?? "", topK),
    queryFn: () =>
      unwrap<RunDistribution>(
        api.GET("/api/v1/runs/{run_id}/distribution", {
          params: { path: { run_id: id! }, query: { top_k: topK } },
        }),
      ),
    enabled: Boolean(id) && enabled,
    staleTime: Infinity,
  });
}

export function useCreateRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateRunRequest) => unwrap<RunDetail>(api.POST("/api/v1/runs", { body })),
    onSuccess: (run) => {
      qc.setQueryData(keys.run(run.id), run);
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}

export function useCancelRun() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap<Run>(api.POST("/api/v1/runs/{run_id}/cancel", { params: { path: { run_id: id } } })),
    onSuccess: (_run, id) => {
      void qc.invalidateQueries({ queryKey: keys.run(id) });
      void qc.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}

// ------------------------------------------------------------------ benchmarks

export function useBenchmarks(filters: { status?: BenchmarkStatus; offset?: number; limit?: number } = {}) {
  return useQuery({
    queryKey: keys.benchmarks(filters),
    queryFn: () =>
      unwrap<Page<Benchmark>>(api.GET("/api/v1/benchmarks", { params: { query: filters } })),
    placeholderData: keepPreviousData,
    refetchInterval: (q) =>
      q.state.data?.items.some((b) => !TERMINAL_BENCHMARK.has(b.status)) ? 3000 : false,
  });
}

export function useBenchmark(id: string | undefined) {
  return useQuery({
    queryKey: keys.benchmark(id ?? ""),
    queryFn: () =>
      unwrap<BenchmarkDetail>(
        api.GET("/api/v1/benchmarks/{benchmark_id}", {
          params: { path: { benchmark_id: id! } },
        }),
      ),
    enabled: Boolean(id),
    refetchInterval: (q) =>
      q.state.data && !TERMINAL_BENCHMARK.has(q.state.data.status) ? 3000 : false,
  });
}

export function useBenchmarkResults(id: string | undefined, groupBy?: string[], enabled = true) {
  return useQuery({
    queryKey: keys.results(id ?? "", groupBy),
    queryFn: () =>
      unwrap<BenchmarkResults>(
        api.GET("/api/v1/benchmarks/{benchmark_id}/results", {
          params: { path: { benchmark_id: id! }, query: { group_by: groupBy } },
        }),
      ),
    enabled: Boolean(id) && enabled,
  });
}

/** Raw per-run rows (the JSON export) for client-side charts. */
export function useBenchmarkRows(id: string | undefined, enabled = true) {
  return useQuery({
    queryKey: keys.rows(id ?? ""),
    queryFn: async () =>
      JSON.parse(
        await fetchText(`/api/v1/benchmarks/${encodeURIComponent(id!)}/export?format=json`),
      ) as BenchmarkRow[],
    enabled: Boolean(id) && enabled,
  });
}

export function useCreateBenchmark() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CreateBenchmarkRequest) =>
      unwrap<BenchmarkDetail>(api.POST("/api/v1/benchmarks", { body })),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["benchmarks"] }),
  });
}

export function useCancelBenchmark() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) =>
      unwrap<Benchmark>(
        api.POST("/api/v1/benchmarks/{benchmark_id}/cancel", {
          params: { path: { benchmark_id: id } },
        }),
      ),
    onSuccess: (_b, id) => {
      void qc.invalidateQueries({ queryKey: keys.benchmark(id) });
      void qc.invalidateQueries({ queryKey: ["benchmarks"] });
    },
  });
}
