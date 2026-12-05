/** /compare — quantum vs classical (or any two runs) on the same instance, side by side (F-13). */
import { useMemo, useRef } from "react";
import { Link, useSearchParams } from "react-router";

import { useInstance, useInstances, useRun, useRuns, useTrace } from "@/api/hooks";
import type { InstanceDetail, Run, RunDetail } from "@/api/types";
import { ChartExport, CsvButton, PageHeader, StatusBadge } from "@/components/common";
import { EmptyState, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Select } from "@/components/ui/form";
import { Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { PortTimeline, type DockingMeta } from "@/features/docking/PortTimeline";
import { GraphView } from "@/features/graph/GraphView";
import { ConvergenceChart } from "@/features/runs/charts";
import { fmtDuration, fmtNum, fmtPct, KIND_LABEL } from "@/lib/format";
import { parseGraph } from "@/lib/graph";

function runLabel(r: Pick<Run, "solver" | "config" | "id">): string {
  return `${r.solver}${typeof r.config.p === "number" ? ` p=${r.config.p}` : ""} · ${r.id.slice(-6)}`;
}

/** Default pairing: best quantum run vs best classical run. */
export function defaultPair(runs: Run[]): [string | undefined, string | undefined] {
  const ok = runs.filter((r) => r.status === "succeeded");
  const score = (r: Run) => r.approx_ratio ?? -Infinity;
  const best = (rs: Run[]) => [...rs].sort((a, b) => score(b) - score(a))[0]?.id;
  return [best(ok.filter((r) => r.solver.includes("qaoa"))), best(ok.filter((r) => !r.solver.includes("qaoa")))];
}

const ROWS: { label: string; get: (r: RunDetail) => string; better?: (a: RunDetail, b: RunDetail) => number }[] = [
  { label: "Objective", get: (r) => fmtNum(r.objective) },
  { label: "Feasible", get: (r) => (r.feasible === null ? "—" : r.feasible ? "yes" : "no") },
  { label: "Approximation ratio", get: (r) => fmtNum(r.approx_ratio, 4), better: (a, b) => (a.approx_ratio ?? 0) - (b.approx_ratio ?? 0) },
  { label: "P(optimal)", get: (r) => fmtPct(r.success_prob, 2), better: (a, b) => (a.success_prob ?? 0) - (b.success_prob ?? 0) },
  { label: "Wall time", get: (r) => fmtDuration(r.wall_time_s), better: (a, b) => (b.wall_time_s ?? Infinity) - (a.wall_time_s ?? Infinity) },
  { label: "Objective evaluations", get: (r) => String(r.n_evals ?? "—") },
  { label: "Circuit depth", get: (r) => String(r.depth ?? "—") },
  { label: "Two-qubit gates", get: (r) => String(r.two_qubit_gates ?? "—") },
  { label: "Bitstring", get: (r) => r.bitstring ?? "—" },
];

function SideTrace({ run, inst }: { run: RunDetail; inst: InstanceDetail }) {
  const trace = useTrace(run.id);
  return (
    <QueryState query={trace} isEmpty={(t) => t.points.length === 0} empty={<p className="text-muted-foreground py-6 text-center text-sm">No optimizer trace.</p>}>
      {(t) => (
        <ConvergenceChart
          points={t.points}
          kind={t.kind}
          reference={t.kind === "energy" ? inst.optimum?.ground_energy : inst.optimum?.objective}
          sense={t.kind === "objective" && inst.kind === "max_independent_set" ? "max" : "min"}
          filename={`${run.id}-convergence`}
        />
      )}
    </QueryState>
  );
}

export default function ComparePage() {
  const [params, setParams] = useSearchParams();
  const instanceId = params.get("instance") ?? "";
  const instances = useInstances({ limit: 200 });
  const instance = useInstance(instanceId || undefined);
  const runs = useRuns({ instance_id: instanceId || undefined, status: "succeeded", limit: 200 }, { enabled: Boolean(instanceId) });
  const [defA, defB] = defaultPair(runs.data?.items ?? []);
  const aId = params.get("a") ?? defA;
  const bId = params.get("b") ?? (defB !== aId ? defB : undefined);
  const a = useRun(aId);
  const b = useRun(bId);
  const graph = useMemo(() => parseGraph(instance.data?.graph), [instance.data]);
  const diffRef = useRef<HTMLDivElement>(null);

  const set = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    if (value) next.set(key, value);
    else next.delete(key);
    if (key === "instance") {
      next.delete("a");
      next.delete("b");
    }
    setParams(next, { replace: true });
  };

  const inst = instance.data;
  const ra = a.data;
  const rb = b.data;
  const options = runs.data?.items ?? [];

  return (
    <>
      <PageHeader title="Quantum vs classical" description="Two runs on the same instance: metrics, decisions and convergence side by side." />
      <Card className="mb-6">
        <CardContent className="grid gap-4 md:grid-cols-3">
          <Field label="Instance" htmlFor="cmp-inst">
            <Select id="cmp-inst" value={instanceId} onChange={(e) => set("instance", e.target.value)}>
              <option value="">Select…</option>
              {instances.data?.items.map((i) => (
                <option key={i.id} value={i.id}>
                  {i.name} ({KIND_LABEL[i.kind] ?? i.kind}, {i.n_qubits} q)
                </option>
              ))}
            </Select>
          </Field>
          {(["a", "b"] as const).map((key) => (
            <Field key={key} label={key === "a" ? "Run A (e.g. QAOA)" : "Run B (e.g. CP-SAT)"} htmlFor={`cmp-${key}`}>
              <Select id={`cmp-${key}`} value={(key === "a" ? aId : bId) ?? ""} onChange={(e) => set(key, e.target.value)} disabled={!instanceId}>
                <option value="">Select…</option>
                {options.map((r) => (
                  <option key={r.id} value={r.id}>
                    {runLabel(r)} — ratio {fmtNum(r.approx_ratio)}
                  </option>
                ))}
              </Select>
            </Field>
          ))}
        </CardContent>
      </Card>

      {!instanceId ? (
        <EmptyState title="Pick an instance" description="Then choose two of its succeeded runs. The best QAOA and best classical run are preselected." />
      ) : runs.data && options.length < 2 ? (
        <EmptyState
          title="Need at least two succeeded runs on this instance"
          action={
            <div className="flex gap-2">
              <Button asChild size="sm">
                <Link to={`/run?instance=${instanceId}&solver=qaoa`}>Run QAOA</Link>
              </Button>
              <Button asChild size="sm" variant="outline">
                <Link to={`/run?instance=${instanceId}&solver=cpsat`}>Run CP-SAT</Link>
              </Button>
            </div>
          }
        />
      ) : inst && ra && rb ? (
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle>Metrics</CardTitle>
              <CsvButton
                rows={ROWS.map((row) => ({ metric: row.label, [runLabel(ra)]: row.get(ra), [runLabel(rb)]: row.get(rb) }))}
                filename={`compare-${ra.id}-${rb.id}`}
              />
            </CardHeader>
            <CardContent>
              <Table>
                <THead>
                  <Tr>
                    <Th>Metric</Th>
                    <Th>
                      <Link to={`/runs/${ra.id}`} className="hover:underline">
                        A · {runLabel(ra)}
                      </Link>
                    </Th>
                    <Th>
                      <Link to={`/runs/${rb.id}`} className="hover:underline">
                        B · {runLabel(rb)}
                      </Link>
                    </Th>
                  </Tr>
                </THead>
                <TBody>
                  <Tr>
                    <Td className="text-muted-foreground">Status</Td>
                    <Td><StatusBadge status={ra.status} /></Td>
                    <Td><StatusBadge status={rb.status} /></Td>
                  </Tr>
                  {ROWS.map((row) => {
                    const cmp = row.better?.(ra, rb) ?? 0;
                    const win = "font-semibold text-emerald-600 dark:text-emerald-400";
                    return (
                      <Tr key={row.label}>
                        <Td className="text-muted-foreground">{row.label}</Td>
                        <Td className={`tabular-nums ${cmp > 0 ? win : ""} ${row.label === "Bitstring" ? "font-mono text-xs" : ""}`}>{row.get(ra)}</Td>
                        <Td className={`tabular-nums ${cmp < 0 ? win : ""} ${row.label === "Bitstring" ? "font-mono text-xs" : ""}`}>{row.get(rb)}</Td>
                      </Tr>
                    );
                  })}
                  <Tr>
                    <Td className="text-muted-foreground">Optimum</Td>
                    <Td colSpan={2} className="tabular-nums">
                      {fmtNum(inst.optimum?.objective)} {inst.optimum?.proven_optimal ? "(proven)" : ""}
                    </Td>
                  </Tr>
                </TBody>
              </Table>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>Where the decisions differ</CardTitle>
              <ChartExport target={diffRef} filename={`diff-${ra.id}-${rb.id}`} />
            </CardHeader>
            <CardContent>
              <div ref={diffRef}>
                <GraphView graph={graph} kind={inst.kind} bitstring={ra.bitstring} compareBitstring={rb.bitstring} labels={{ a: "A", b: "B" }} />
              </div>
            </CardContent>
          </Card>

          <div className="grid gap-6 lg:grid-cols-2">
            {[ra, rb].map((r, i) => (
              <Card key={r.id}>
                <CardHeader>
                  <CardTitle>
                    {i === 0 ? "A" : "B"} · {runLabel(r)}
                  </CardTitle>
                </CardHeader>
                <CardContent className="flex flex-col gap-6">
                  {inst.source === "docking" ? (
                    <PortTimeline graph={graph} metadata={inst.metadata as DockingMeta} bitstring={r.bitstring} />
                  ) : (
                    <GraphView graph={graph} kind={inst.kind} bitstring={r.bitstring} height={320} />
                  )}
                  <SideTrace run={r} inst={inst} />
                </CardContent>
              </Card>
            ))}
          </div>
        </div>
      ) : !aId || !bId ? (
        <EmptyState title="Select two runs" />
      ) : (
        <QueryState query={a.isError || !ra ? a : b}>{() => null}</QueryState>
      )}
    </>
  );
}
