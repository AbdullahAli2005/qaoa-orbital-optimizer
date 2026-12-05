/** /runs/:id — result on the graph, probability histogram, trace, comparison with the optimum (F-10). */
import { Download, RotateCcw, Scale } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link, useParams } from "react-router";

import { useDistribution, useInstance, useRun } from "@/api/hooks";
import { TERMINAL_RUN, type RunDetail } from "@/api/types";
import { ChartExport, CsvButton, KeyValue, Mono, PageHeader, Stat, StatusBadge } from "@/components/common";
import { QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/misc";
import { PortTimeline, type DockingMeta } from "@/features/docking/PortTimeline";
import { GraphView } from "@/features/graph/GraphView";
import { ProbabilityHistogram } from "@/features/runs/charts";
import { LiveRunPanel } from "@/features/runs/LiveRunPanel";
import { downloadText } from "@/lib/export";
import { fmtDate, fmtDuration, fmtNum, fmtPct } from "@/lib/format";
import { chosenIds, parseGraph } from "@/lib/graph";

function MostProbable({ run }: { run: RunDetail }) {
  const mp = run.extras?.most_probable as { bitstring: string; probability: number; objective: number; feasible: boolean } | undefined;
  if (!mp) return null;
  return (
    <p className="text-muted-foreground text-xs">
      Most probable outcome <Mono>{mp.bitstring}</Mono> ({fmtPct(mp.probability)}, objective {fmtNum(mp.objective)}
      {mp.feasible ? "" : ", infeasible"}). The reported solution is the best feasible sample.
    </p>
  );
}

export default function RunDetailPage() {
  const { id } = useParams();
  const run = useRun(id);
  const done = run.data?.status === "succeeded";
  const instance = useInstance(run.data?.instance_id);
  const dist = useDistribution(id, 64, done);
  const [picked, setPicked] = useState<string | null>(null);
  const graphRef = useRef<HTMLDivElement>(null);
  const graph = useMemo(() => parseGraph(instance.data?.graph), [instance.data]);

  return (
    <QueryState query={run}>
      {(r) => {
        const shown = picked ?? r.bitstring;
        const inst = instance.data;
        const optimum = inst?.optimum;
        const chosen = chosenIds(shown);
        const isQuantum = r.solver.includes("qaoa");
        const names = chosen.map((i) => graph.nodes.find((n) => n.id === i)?.label ?? String(i));
        return (
          <>
            <PageHeader
              title={
                <span className="flex items-center gap-3">
                  {r.solver}
                  {typeof r.config.p === "number" ? <span className="text-muted-foreground text-lg">p = {r.config.p}</span> : null}
                  <StatusBadge status={r.status} />
                </span>
              }
              description={
                <span className="flex flex-wrap items-center gap-2">
                  <Mono>{r.id}</Mono> on{" "}
                  <Link to={`/instances/${r.instance_id}`} className="hover:underline">
                    {inst?.name ?? r.instance_id}
                  </Link>
                  {r.benchmark_id ? (
                    <Link to={`/benchmarks/${r.benchmark_id}`}>
                      <Badge variant="outline">benchmark</Badge>
                    </Link>
                  ) : null}
                </span>
              }
              actions={
                <>
                  <Button asChild variant="outline">
                    <Link to={`/compare?instance=${r.instance_id}&a=${r.id}`}>
                      <Scale /> Compare
                    </Link>
                  </Button>
                  <Button asChild variant="outline">
                    <Link to={`/run?instance=${r.instance_id}&solver=${r.solver}`}>
                      <RotateCcw /> Run again
                    </Link>
                  </Button>
                  <Button variant="outline" onClick={() => downloadText(JSON.stringify(r, null, 2), `${r.id}.json`, "application/json")}>
                    <Download /> JSON
                  </Button>
                </>
              }
            />

            <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
              <Stat label="Objective" value={fmtNum(r.objective)} hint={r.feasible === false ? "infeasible" : r.feasible ? "feasible" : undefined} />
              <Stat label="Optimum" value={fmtNum(optimum?.objective)} hint={optimum?.proven_optimal ? "proven" : undefined} />
              <Stat label="Approx. ratio" value={fmtNum(r.approx_ratio, 4)} />
              <Stat label="P(optimal)" value={fmtPct(r.success_prob, 2)} hint={isQuantum ? "mass on optimal bitstrings" : undefined} />
              <Stat label="Wall time" value={fmtDuration(r.wall_time_s)} hint={r.n_evals ? `${r.n_evals} evaluations` : undefined} />
              <Stat label="Circuit" value={r.depth ? `depth ${r.depth}` : "—"} hint={r.two_qubit_gates ? `${r.two_qubit_gates} two-qubit gates` : undefined} />
            </div>

            <div className="grid gap-6 xl:grid-cols-2">
              <Card>
                <CardHeader>
                  <div>
                    <CardTitle>Solution on the graph</CardTitle>
                    <CardDescription>
                      {picked ? (
                        <>
                          Showing <Mono>{picked}</Mono> from the histogram.{" "}
                          <button className="underline" onClick={() => setPicked(null)}>
                            back to the solution
                          </button>
                        </>
                      ) : (
                        <>
                          {chosen.length} {inst?.kind === "vertex_cover" ? "maneuvers" : "bookings"}: {names.slice(0, 8).join(", ")}
                          {names.length > 8 ? "…" : ""}
                        </>
                      )}
                    </CardDescription>
                  </div>
                  <ChartExport target={graphRef} filename={`${r.id}-graph`} />
                </CardHeader>
                <CardContent>
                  <div ref={graphRef}>
                    {inst ? <GraphView graph={graph} kind={inst.kind} bitstring={shown} /> : null}
                  </div>
                </CardContent>
              </Card>

              <Card>
                <CardHeader>
                  <CardTitle>Convergence</CardTitle>
                </CardHeader>
                <CardContent>
                  <LiveRunPanel runId={r.id} />
                </CardContent>
              </Card>

              {inst?.source === "docking" && shown ? (
                <Card className="xl:col-span-2">
                  <CardHeader>
                    <CardTitle>Docking schedule</CardTitle>
                  </CardHeader>
                  <CardContent className="grid gap-6 lg:grid-cols-2">
                    <PortTimeline graph={graph} metadata={inst.metadata as DockingMeta} bitstring={shown} title={picked ? "Selected bitstring" : "This run"} />
                    {optimum?.bitstring ? <PortTimeline graph={graph} metadata={inst.metadata as DockingMeta} bitstring={optimum.bitstring} title="Optimum" /> : null}
                  </CardContent>
                </Card>
              ) : null}

              {done ? (
                <Card className="xl:col-span-2">
                  <CardHeader>
                    <div>
                      <CardTitle>Measurement distribution</CardTitle>
                      <CardDescription>{isQuantum ? "Top bitstrings of the final state, scored against the instance." : "Classical solvers return one assignment."}</CardDescription>
                    </div>
                    {dist.data ? <CsvButton rows={dist.data.entries as unknown as Record<string, unknown>[]} filename={`${r.id}-distribution`} /> : null}
                  </CardHeader>
                  <CardContent className="flex flex-col gap-2">
                    <QueryState query={dist}>
                      {(d) => (
                        <>
                          <ProbabilityHistogram entries={d.entries} selected={picked ?? r.bitstring} onSelect={setPicked} filename={`${r.id}-distribution`} />
                          <p className="text-muted-foreground text-xs">
                            Showing {d.entries.length} bitstrings covering {fmtPct(d.total_probability)} of the probability.
                          </p>
                        </>
                      )}
                    </QueryState>
                    <MostProbable run={r} />
                  </CardContent>
                </Card>
              ) : null}

              <Card className="xl:col-span-2">
                <CardHeader>
                  <CardTitle>Details</CardTitle>
                </CardHeader>
                <CardContent className="grid gap-6 lg:grid-cols-3">
                  <KeyValue
                    items={[
                      ["Status", TERMINAL_RUN.has(r.status) ? r.status : `${r.status}…`],
                      ["Result", r.result_status ?? "—"],
                      ["Seed", r.seed],
                      ["Bitstring", r.bitstring ? <Mono key="b">{r.bitstring}</Mono> : "—"],
                      ["Created", fmtDate(r.created_at)],
                      ["Started", fmtDate(r.started_at)],
                      ["Finished", fmtDate(r.finished_at)],
                    ]}
                  />
                  <details open>
                    <summary className="cursor-pointer text-sm font-medium">Config</summary>
                    <pre className="bg-muted mt-2 max-h-72 overflow-auto rounded p-3 text-xs">{JSON.stringify(r.config, null, 2)}</pre>
                  </details>
                  <details>
                    <summary className="cursor-pointer text-sm font-medium">Metrics & solver extras</summary>
                    <pre className="bg-muted mt-2 max-h-72 overflow-auto rounded p-3 text-xs">{JSON.stringify({ metrics: r.metrics, extras: r.extras }, null, 2)}</pre>
                  </details>
                </CardContent>
              </Card>
            </div>
          </>
        );
      }}
    </QueryState>
  );
}
