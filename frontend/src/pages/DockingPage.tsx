/** /docking — P2 schedules as port × time Gantt charts, two solvers side by side (F-15). */
import { useMemo, useRef } from "react";
import { Link, useSearchParams } from "react-router";

import { useInstance, useInstances, useRuns } from "@/api/hooks";
import type { Run } from "@/api/types";
import { ChartExport, PageHeader } from "@/components/common";
import { EmptyState, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Select } from "@/components/ui/form";
import { PortTimeline, type DockingMeta } from "@/features/docking/PortTimeline";
import { fmtNum } from "@/lib/format";
import { parseGraph } from "@/lib/graph";

function label(r: Run): string {
  return `${r.solver}${typeof r.config.p === "number" ? ` p=${r.config.p}` : ""} · objective ${fmtNum(r.objective)}${r.feasible === false ? " (infeasible)" : ""}`;
}

function Timeline({ title, graph, metadata, bitstring, file }: { title: string; graph: ReturnType<typeof parseGraph>; metadata: DockingMeta; bitstring: string | null | undefined; file: string }) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <Card>
      <CardHeader>
        <CardTitle>{title}</CardTitle>
        <ChartExport target={ref} filename={file} />
      </CardHeader>
      <CardContent>
        <div ref={ref}>
          <PortTimeline graph={graph} metadata={metadata} bitstring={bitstring} />
        </div>
      </CardContent>
    </Card>
  );
}

export default function DockingPage() {
  const [params, setParams] = useSearchParams();
  const instanceId = params.get("instance") ?? "";
  const instances = useInstances({ source: "docking", limit: 200 });
  const instance = useInstance(instanceId || undefined);
  const runs = useRuns({ instance_id: instanceId || undefined, status: "succeeded", limit: 200 }, { enabled: Boolean(instanceId) });
  const graph = useMemo(() => parseGraph(instance.data?.graph), [instance.data]);
  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k === "instance") {
      next.delete("a");
      next.delete("b");
    }
    setParams(next, { replace: true });
  };
  const items = runs.data?.items ?? [];
  const aId = params.get("a") ?? items.find((r) => r.solver.includes("qaoa"))?.id ?? items[0]?.id ?? "";
  const bId = params.get("b") ?? items.find((r) => !r.solver.includes("qaoa") && r.id !== aId)?.id ?? "";
  const runA = items.find((r) => r.id === aId);
  const runB = items.find((r) => r.id === bId);
  const meta = (instance.data?.metadata ?? {}) as DockingMeta;

  return (
    <>
      <PageHeader title="Docking schedule" description="P2: which visiting vehicle docks at which port, when. Each bar is one chosen (vehicle, port, start slot) option." />
      <QueryState
        query={instances}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <EmptyState
            title="No docking instances"
            description="Create a P2 instance (Instances → New → P2 · docking)."
            action={
              <Button asChild size="sm">
                <Link to="/instances">Create one</Link>
              </Button>
            }
          />
        }
      >
        {(d) => (
          <div className="flex flex-col gap-6">
            <Card>
              <CardContent className="grid gap-4 md:grid-cols-3">
                <Field label="Instance" htmlFor="dock-inst">
                  <Select id="dock-inst" value={instanceId} onChange={(e) => set("instance", e.target.value)}>
                    <option value="">Select…</option>
                    {d.items.map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.name} ({i.n_qubits} options)
                      </option>
                    ))}
                  </Select>
                </Field>
                {(["a", "b"] as const).map((k) => (
                  <Field key={k} label={k === "a" ? "Solver A" : "Solver B"} htmlFor={`dock-${k}`}>
                    <Select id={`dock-${k}`} value={k === "a" ? aId : bId} onChange={(e) => set(k, e.target.value)} disabled={!instanceId}>
                      <option value="">(none)</option>
                      {items.map((r) => (
                        <option key={r.id} value={r.id}>
                          {label(r)}
                        </option>
                      ))}
                    </Select>
                  </Field>
                ))}
              </CardContent>
            </Card>

            {instanceId && instance.data ? (
              <>
                {instance.data.optimum?.bitstring ? (
                  <Timeline title={`Optimum (objective ${fmtNum(instance.data.optimum.objective)})`} graph={graph} metadata={meta} bitstring={instance.data.optimum.bitstring} file={`${instanceId}-optimum-schedule`} />
                ) : null}
                {items.length === 0 ? (
                  <EmptyState
                    title="No succeeded runs on this instance"
                    description="Docking instances are often larger than the simulator limit; try CP-SAT or simulated annealing, or create a smaller instance with target qubits ≤ 22 for QAOA."
                    action={
                      <Button asChild size="sm">
                        <Link to={`/run?instance=${instanceId}&solver=cpsat`}>Run a solver</Link>
                      </Button>
                    }
                  />
                ) : (
                  <div className="grid gap-6 xl:grid-cols-2">
                    {runA ? <Timeline title={`A · ${label(runA)}`} graph={graph} metadata={meta} bitstring={runA.bitstring} file={`${runA.id}-schedule`} /> : null}
                    {runB ? <Timeline title={`B · ${label(runB)}`} graph={graph} metadata={meta} bitstring={runB.bitstring} file={`${runB.id}-schedule`} /> : null}
                  </div>
                )}
                <Card>
                  <CardHeader>
                    <div>
                      <CardTitle>Scenario</CardTitle>
                      <CardDescription>Synthetic vehicles; illustrative port model.</CardDescription>
                    </div>
                  </CardHeader>
                  <CardContent className="text-sm">
                    <ul className="grid gap-1 sm:grid-cols-2">
                      {meta.vehicles?.map((v) => (
                        <li key={v.id}>
                          <span className="font-medium">{v.id}</span> <span className="text-muted-foreground">({v.kind}, priority {v.priority})</span> — arrive slots {v.earliest_slot}–{v.latest_slot}, dwell {v.dwell_slots}
                        </li>
                      ))}
                    </ul>
                  </CardContent>
                </Card>
              </>
            ) : null}
          </div>
        )}
      </QueryState>
    </>
  );
}
