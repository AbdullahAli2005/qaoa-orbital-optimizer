/** /instances/:id — graph, QUBO heatmap, optimum, provenance, runs (F-06, F-07). */
import { Download, Play, Scale, Trash2 } from "lucide-react";
import { useMemo, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import { useComputeOptimum, useDeleteInstance, useInstance, useQubo, useRuns } from "@/api/hooks";
import type { InstanceDetail } from "@/api/types";
import { ChartExport, KeyValue, Mono, PageHeader, Stat } from "@/components/common";
import { EmptyState, errorMessage, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Checkbox } from "@/components/ui/form";
import { Alert, Badge } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlay";
import { PortTimeline, type DockingMeta } from "@/features/docking/PortTimeline";
import { GraphView } from "@/features/graph/GraphView";
import { QuboHeatmap } from "@/features/instances/QuboHeatmap";
import { RunsTable } from "@/features/runs/RunsTable";
import { downloadText } from "@/lib/export";
import { fmtDate, fmtNum, KIND_LABEL, SOURCE_LABEL } from "@/lib/format";
import { parseGraph } from "@/lib/graph";

function OptimumCard({ inst }: { inst: InstanceDetail }) {
  const compute = useComputeOptimum(inst.id);
  const o = inst.optimum;
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle>Exact optimum</CardTitle>
          <CardDescription>Reference for approximation ratios and success probabilities</CardDescription>
        </div>
        <Button size="sm" variant="outline" disabled={compute.isPending} onClick={() => compute.mutate(Boolean(o))}>
          {compute.isPending ? "Solving…" : o ? "Recompute" : "Compute"}
        </Button>
      </CardHeader>
      <CardContent>
        {compute.isError ? <Alert variant="destructive" className="mb-3">{errorMessage(compute.error)}</Alert> : null}
        {o ? (
          <KeyValue
            items={[
              ["Objective", fmtNum(o.objective, 6)],
              ["Proven optimal", o.proven_optimal ? "yes" : "no (time limit)"],
              ["Solver", o.solver],
              ["Bitstring", o.bitstring ? <Mono key="b">{o.bitstring}</Mono> : "—"],
              ["# optimal solutions", o.n_optimal ?? "—"],
              ["QUBO ground energy", fmtNum(o.ground_energy, 6)],
              ["Penalty valid", o.penalty_valid === null ? "—" : o.penalty_valid ? "yes" : "no — QUBO optimum is infeasible"],
              ["Computed", fmtDate(o.computed_at)],
            ]}
          />
        ) : (
          <p className="text-muted-foreground text-sm">Not computed yet{inst.n_qubits > 60 ? " (large instance: CP-SAT may hit its time limit)" : ""}.</p>
        )}
      </CardContent>
    </Card>
  );
}

function QuboTab({ id, n }: { id: string; n: number }) {
  const qubo = useQubo(id, n <= 200);
  const ref = useRef<HTMLDivElement>(null);
  if (n > 200) return <EmptyState title="QUBO too large to draw" description="Export it with the CLI instead." />;
  return (
    <QueryState query={qubo}>
      {(q) => (
        <div ref={ref}>
          <div className="mb-2 flex justify-end gap-2">
            <ChartExport target={ref} filename={`${id}-qubo`} />
            <Button size="sm" variant="outline" onClick={() => downloadText(JSON.stringify(q, null, 2), `${id}-qubo.json`, "application/json")}>
              <Download /> JSON
            </Button>
          </div>
          <QuboHeatmap qubo={q} />
          <p className="text-muted-foreground mt-3 text-xs">
            {q.quadratic.length} couplings · {q.ising_terms.length} Ising terms · Ising offset {fmtNum(q.ising_offset)}
          </p>
        </div>
      )}
    </QueryState>
  );
}

export default function InstanceDetailPage() {
  const { id } = useParams();
  const navigate = useNavigate();
  const instance = useInstance(id);
  const runs = useRuns({ instance_id: id, limit: 50 });
  const del = useDeleteInstance();
  const [showOptimum, setShowOptimum] = useState(true);
  const graphRef = useRef<HTMLDivElement>(null);
  const graph = useMemo(() => parseGraph(instance.data?.graph), [instance.data]);

  return (
    <QueryState query={instance}>
      {(inst) => (
        <>
          <PageHeader
            title={inst.name}
            description={
              <span className="flex flex-wrap items-center gap-2">
                <Mono>{inst.id}</Mono>
                <Badge variant="outline">{KIND_LABEL[inst.kind] ?? inst.kind}</Badge>
                <Badge variant="info">{SOURCE_LABEL[inst.source] ?? inst.source}</Badge>
                {inst.snapshot_id ? (
                  <Link to={`/data?snapshot=${inst.snapshot_id}`} className="text-xs hover:underline">
                    {inst.snapshot_id}
                  </Link>
                ) : null}
              </span>
            }
            actions={
              <>
                <Button asChild>
                  <Link to={`/run?instance=${inst.id}`}>
                    <Play /> Run solver
                  </Link>
                </Button>
                <Button asChild variant="outline">
                  <Link to={`/compare?instance=${inst.id}`}>
                    <Scale /> Compare
                  </Link>
                </Button>
                <Button variant="outline" onClick={() => downloadText(JSON.stringify(inst, null, 2), `${inst.id}.json`, "application/json")}>
                  <Download /> JSON
                </Button>
                <Button
                  variant="ghost"
                  aria-label="Delete instance"
                  disabled={del.isPending}
                  onClick={() => {
                    if (window.confirm(`Delete ${inst.name} and all its runs?`)) {
                      del.mutate(inst.id, { onSuccess: () => navigate("/instances") });
                    }
                  }}
                >
                  <Trash2 />
                </Button>
              </>
            }
          />
          {del.isError ? <Alert variant="destructive" className="mb-4">{errorMessage(del.error)}</Alert> : null}

          <div className="mb-6 grid grid-cols-2 gap-3 md:grid-cols-5">
            <Stat label="Qubits" value={inst.n_qubits} />
            <Stat label="Edges (conflicts)" value={inst.n_edges} />
            <Stat label="Density" value={fmtNum(inst.summary.density as number, 3)} />
            <Stat label="Penalty" value={fmtNum(inst.penalty)} />
            <Stat label="Optimum" value={inst.optimum ? fmtNum(inst.optimum.objective) : "—"} hint={inst.optimum?.proven_optimal ? "proven" : undefined} />
          </div>

          <Tabs defaultValue="graph">
            <TabsList>
              <TabsTrigger value="graph">Graph</TabsTrigger>
              {inst.source === "docking" ? <TabsTrigger value="schedule">Schedule</TabsTrigger> : null}
              <TabsTrigger value="qubo">QUBO</TabsTrigger>
              <TabsTrigger value="details">Optimum & provenance</TabsTrigger>
              <TabsTrigger value="runs">Runs ({runs.data?.total ?? "…"})</TabsTrigger>
            </TabsList>

            <TabsContent value="graph">
              <Card>
                <CardHeader>
                  <CardDescription>
                    {inst.kind === "vertex_cover"
                      ? "Nodes are satellites; an edge is a predicted conjunction — at least one of each pair must maneuver."
                      : "Nodes are (vehicle, port, start slot) options; an edge means two options cannot both be scheduled."}
                  </CardDescription>
                  <div className="flex items-center gap-3">
                    {inst.optimum?.bitstring ? (
                      <label className="flex items-center gap-2 text-sm">
                        <Checkbox checked={showOptimum} onChange={(e) => setShowOptimum(e.target.checked)} /> Show optimum
                      </label>
                    ) : null}
                    <ChartExport target={graphRef} filename={`${inst.id}-graph`} />
                  </div>
                </CardHeader>
                <CardContent>
                  <div ref={graphRef}>
                    <GraphView graph={graph} kind={inst.kind} bitstring={showOptimum ? inst.optimum?.bitstring : null} />
                  </div>
                </CardContent>
              </Card>
            </TabsContent>

            {inst.source === "docking" ? (
              <TabsContent value="schedule">
                <Card>
                  <CardContent>
                    <PortTimeline graph={graph} metadata={inst.metadata as DockingMeta} bitstring={inst.optimum?.bitstring} title="Optimal schedule" />
                  </CardContent>
                </Card>
              </TabsContent>
            ) : null}

            <TabsContent value="qubo">
              <Card>
                <CardContent>
                  <QuboTab id={inst.id} n={inst.n_qubits} />
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="details" className="grid gap-6 lg:grid-cols-2">
              <OptimumCard inst={inst} />
              <Card>
                <CardHeader>
                  <CardTitle>Provenance</CardTitle>
                </CardHeader>
                <CardContent className="flex flex-col gap-3">
                  <KeyValue
                    items={[
                      ["Created", fmtDate(inst.created_at)],
                      ["Seed", inst.seed ?? "—"],
                      ["Components", String(inst.summary.components ?? "—")],
                      ["Max degree", String(inst.summary.max_degree ?? "—")],
                      ["Weights", `${fmtNum(inst.summary.weight_min as number)} – ${fmtNum(inst.summary.weight_max as number)}`],
                    ]}
                  />
                  <details>
                    <summary className="cursor-pointer text-sm font-medium">Generation parameters</summary>
                    <pre className="bg-muted mt-2 max-h-64 overflow-auto rounded p-3 text-xs">{JSON.stringify(inst.params, null, 2)}</pre>
                  </details>
                  <details>
                    <summary className="cursor-pointer text-sm font-medium">Metadata</summary>
                    <pre className="bg-muted mt-2 max-h-96 overflow-auto rounded p-3 text-xs">{JSON.stringify(inst.metadata, null, 2)}</pre>
                  </details>
                </CardContent>
              </Card>
            </TabsContent>

            <TabsContent value="runs">
              <Card>
                <CardContent>
                  <QueryState
                    query={runs}
                    isEmpty={(d) => d.items.length === 0}
                    empty={
                      <EmptyState
                        title="No runs on this instance"
                        action={
                          <Button asChild size="sm">
                            <Link to={`/run?instance=${inst.id}`}>Run a solver</Link>
                          </Button>
                        }
                      />
                    }
                  >
                    {(d) => <RunsTable runs={d.items} showInstance={false} csvName={`${inst.id}-runs`} />}
                  </QueryState>
                </CardContent>
              </Card>
            </TabsContent>
          </Tabs>
        </>
      )}
    </QueryState>
  );
}
