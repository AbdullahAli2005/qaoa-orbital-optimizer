/** /benchmarks/:id — progress, comparison table, ratio vs depth, scaling, runtime, box plots (F-12). */
import { Download, Square } from "lucide-react";
import { useMemo, useState } from "react";
import { useParams } from "react-router";

import { useBenchmark, useBenchmarkResults, useBenchmarkRows, useCancelBenchmark, useRuns } from "@/api/hooks";
import { TERMINAL_BENCHMARK, type ResultGroup } from "@/api/types";
import { useJobStream } from "@/api/ws";
import { CsvButton, KeyValue, Mono, PageHeader, Stat, StatusBadge } from "@/components/common";
import { EmptyState, errorMessage, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Select } from "@/components/ui/form";
import { Alert, Progress } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlay";
import { BoxPlot, ComparisonTable, MetricLineChart } from "@/features/benchmarks/charts";
import { boxesBy, hasDepthSweep, hasSizeSweep, METRICS } from "@/features/benchmarks/transforms";
import { RunsTable } from "@/features/runs/RunsTable";
import { fmtDate, fmtDuration, parseDate } from "@/lib/format";
import { useNow } from "@/lib/useNow";

const TABLE_METRICS = ["approx_ratio", "success_probability", "is_optimal", "feasibility_rate", "wall_time_s"];

function MetricPicker({ value, onChange, options }: { value: string; onChange: (v: string) => void; options: string[] }) {
  return (
    <Select aria-label="Metric" className="w-56" value={value} onChange={(e) => onChange(e.target.value)}>
      {options.map((m) => (
        <option key={m} value={m}>
          {METRICS[m]?.label ?? m}
        </option>
      ))}
    </Select>
  );
}

function groupsOf(data: { groups: Record<string, unknown>[] } | undefined): ResultGroup[] {
  return (data?.groups ?? []) as ResultGroup[];
}

export default function BenchmarkDetailPage() {
  const { id } = useParams();
  const bench = useBenchmark(id);
  const finished = bench.data ? TERMINAL_BENCHMARK.has(bench.data.status) : false;
  const stream = useJobStream("benchmarks", id, Boolean(bench.data) && !finished);
  const hasRuns = (bench.data?.n_completed ?? 0) > 0;
  const rows = useBenchmarkRows(id, hasRuns);
  const byLabel = useBenchmarkResults(id, ["solver_label"], hasRuns);
  const depthSweep = rows.data ? hasDepthSweep(rows.data) : false;
  const sizeSweep = rows.data ? hasSizeSweep(rows.data) : false;
  const byDepth = useBenchmarkResults(id, ["solver", "p"], hasRuns && depthSweep);
  const bySize = useBenchmarkResults(id, ["solver_label", "n_qubits"], hasRuns && sizeSweep);
  const runs = useRuns({ benchmark_id: id, limit: 100 });
  const cancel = useCancelBenchmark();
  const [scalingMetric, setScalingMetric] = useState("approx_ratio");
  const [depthMetric, setDepthMetric] = useState("approx_ratio");
  const [boxMetric, setBoxMetric] = useState("approx_ratio");
  const now = useNow(1000, !finished);
  const boxes = useMemo(() => boxesBy(rows.data ?? [], "solver_label", boxMetric), [rows.data, boxMetric]);

  return (
    <QueryState query={bench}>
      {(b) => {
        const completed = stream.progress?.completed ?? b.n_completed;
        const total = stream.progress?.total ?? b.n_tasks ?? 0;
        const elapsed = b.started_at ? ((b.finished_at ? parseDate(b.finished_at).getTime() : now) - parseDate(b.started_at).getTime()) / 1000 : null;
        const manifest = (b.manifest ?? {}) as Record<string, unknown>;
        return (
          <>
            <PageHeader
              title={
                <span className="flex items-center gap-3">
                  {b.name} <StatusBadge status={stream.done?.status ?? b.status} />
                </span>
              }
              description={
                <span className="flex flex-wrap items-center gap-2">
                  <Mono>{b.id}</Mono> config <Mono>{b.config_hash}</Mono>
                </span>
              }
              actions={
                <>
                  {!finished ? (
                    <Button variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate(b.id)}>
                      <Square /> Cancel
                    </Button>
                  ) : null}
                  <Button asChild variant="outline" disabled={!hasRuns}>
                    <a href={`/api/v1/benchmarks/${b.id}/export?format=csv`} download>
                      <Download /> Runs CSV
                    </a>
                  </Button>
                  <Button asChild variant="outline" disabled={!hasRuns}>
                    <a href={`/api/v1/benchmarks/${b.id}/export?format=json`} download>
                      <Download /> JSON
                    </a>
                  </Button>
                </>
              }
            />
            {cancel.isError ? <Alert variant="destructive" className="mb-4">{errorMessage(cancel.error)}</Alert> : null}
            {b.error ? <Alert variant="destructive" className="mb-4">{b.error}</Alert> : null}

            <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-4">
              <Stat label="Progress" value={`${completed}/${total || "?"}`} hint={<Progress value={total ? completed / total : 0} className="mt-1 h-1.5" />} />
              <Stat label="Failed" value={b.n_failed} />
              <Stat label="Elapsed" value={fmtDuration(elapsed)} hint={!finished && stream.connected ? "live" : undefined} />
              <Stat label="Started" value={<span className="text-base">{fmtDate(b.started_at)}</span>} />
            </div>

            {!hasRuns ? (
              <EmptyState title={finished ? "No completed runs" : "Waiting for the first results…"} description={finished ? undefined : "Charts appear as runs finish."} />
            ) : (
              <Tabs defaultValue="summary">
                <TabsList>
                  <TabsTrigger value="summary">Summary</TabsTrigger>
                  {depthSweep ? <TabsTrigger value="depth">Ratio vs depth</TabsTrigger> : null}
                  {sizeSweep ? <TabsTrigger value="scaling">Scaling</TabsTrigger> : null}
                  {sizeSweep ? <TabsTrigger value="runtime">Runtime</TabsTrigger> : null}
                  <TabsTrigger value="box">Distributions</TabsTrigger>
                  <TabsTrigger value="runs">Runs</TabsTrigger>
                  <TabsTrigger value="config">Config & provenance</TabsTrigger>
                </TabsList>

                <TabsContent value="summary">
                  <Card>
                    <CardHeader>
                      <div>
                        <CardTitle>Solver comparison</CardTitle>
                        <CardDescription>Mean [95% cluster-bootstrap CI over instances]; best per column in green.</CardDescription>
                      </div>
                      <CsvButton rows={groupsOf(byLabel.data)} filename={`${b.name}-summary`} />
                    </CardHeader>
                    <CardContent>
                      <QueryState query={byLabel}>{(d) => <ComparisonTable groups={groupsOf(d)} labelKey="solver_label" metrics={TABLE_METRICS} />}</QueryState>
                    </CardContent>
                  </Card>
                </TabsContent>

                {depthSweep ? (
                  <TabsContent value="depth">
                    <Card>
                      <CardHeader>
                        <CardTitle>{METRICS[depthMetric]?.label} vs QAOA depth p</CardTitle>
                        <MetricPicker value={depthMetric} onChange={setDepthMetric} options={["approx_ratio", "success_probability", "is_optimal", "n_evals", "wall_time_s"]} />
                      </CardHeader>
                      <CardContent>
                        <QueryState query={byDepth}>
                          {(d) => (
                            <MetricLineChart groups={groupsOf(d).filter((g) => g.p !== null)} seriesKey="solver" xKey="p" metric={depthMetric} xLabel="depth p" filename={`${b.name}-${depthMetric}-vs-p`} />
                          )}
                        </QueryState>
                      </CardContent>
                    </Card>
                  </TabsContent>
                ) : null}

                {sizeSweep ? (
                  <TabsContent value="scaling">
                    <Card>
                      <CardHeader>
                        <CardTitle>{METRICS[scalingMetric]?.label} vs problem size</CardTitle>
                        <MetricPicker value={scalingMetric} onChange={setScalingMetric} options={["approx_ratio", "success_probability", "is_optimal", "feasibility_rate"]} />
                      </CardHeader>
                      <CardContent>
                        <QueryState query={bySize}>
                          {(d) => <MetricLineChart groups={groupsOf(d)} seriesKey="solver_label" xKey="n_qubits" metric={scalingMetric} xLabel="qubits" filename={`${b.name}-${scalingMetric}-scaling`} />}
                        </QueryState>
                      </CardContent>
                    </Card>
                  </TabsContent>
                ) : null}

                {sizeSweep ? (
                  <TabsContent value="runtime">
                    <Card>
                      <CardHeader>
                        <CardTitle>Wall time vs problem size</CardTitle>
                      </CardHeader>
                      <CardContent>
                        <QueryState query={bySize}>
                          {(d) => <MetricLineChart groups={groupsOf(d)} seriesKey="solver_label" xKey="n_qubits" metric="wall_time_s" xLabel="qubits" logY filename={`${b.name}-runtime`} />}
                        </QueryState>
                      </CardContent>
                    </Card>
                  </TabsContent>
                ) : null}

                <TabsContent value="box">
                  <Card>
                    <CardHeader>
                      <CardTitle>Per-run distribution by solver</CardTitle>
                      <MetricPicker value={boxMetric} onChange={setBoxMetric} options={["approx_ratio", "success_probability", "wall_time_s", "feasibility_rate"]} />
                    </CardHeader>
                    <CardContent>
                      <QueryState query={rows}>{() => <BoxPlot boxes={boxes} metric={boxMetric} filename={`${b.name}-${boxMetric}-box`} />}</QueryState>
                    </CardContent>
                  </Card>
                </TabsContent>

                <TabsContent value="runs">
                  <Card>
                    <CardContent>
                      <QueryState query={runs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No runs ingested yet" />}>
                        {(d) => (
                          <>
                            <RunsTable runs={d.items} csvName={`${b.name}-runs`} />
                            {d.total > d.items.length ? <p className="text-muted-foreground mt-2 text-xs">Showing {d.items.length} of {d.total}; use the CSV export for all runs.</p> : null}
                          </>
                        )}
                      </QueryState>
                    </CardContent>
                  </Card>
                </TabsContent>

                <TabsContent value="config" className="grid gap-6 lg:grid-cols-2">
                  <Card>
                    <CardHeader>
                      <CardTitle>Config</CardTitle>
                    </CardHeader>
                    <CardContent>
                      <pre className="bg-muted max-h-[32rem] overflow-auto rounded p-3 text-xs">{b.config_yaml}</pre>
                    </CardContent>
                  </Card>
                  <Card>
                    <CardHeader>
                      <CardTitle>Provenance</CardTitle>
                    </CardHeader>
                    <CardContent className="flex flex-col gap-3">
                      <KeyValue
                        items={[
                          ["Git commit", typeof manifest.git_commit === "string" ? <Mono key="g">{manifest.git_commit.slice(0, 12)}</Mono> : "—"],
                          ["Results dir", b.results_dir ?? "—"],
                          ["Instances", String(manifest.n_instances ?? "—")],
                          ["Created", fmtDate(b.created_at)],
                          ["Finished", fmtDate(b.finished_at)],
                        ]}
                      />
                      <details>
                        <summary className="cursor-pointer text-sm font-medium">Library versions & platform</summary>
                        <pre className="bg-muted mt-2 max-h-80 overflow-auto rounded p-3 text-xs">{JSON.stringify({ library_versions: manifest.library_versions, platform: manifest.platform }, null, 2)}</pre>
                      </details>
                    </CardContent>
                  </Card>
                </TabsContent>
              </Tabs>
            )}
          </>
        );
      }}
    </QueryState>
  );
}
