/** /runs — all runs with filters; pick two to compare. */
import { Scale } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";

import { useRuns, useSolvers, type RunFilters } from "@/api/hooks";
import type { RunStatus } from "@/api/types";
import { PageHeader, Pager } from "@/components/common";
import { EmptyState, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { Checkbox, Select } from "@/components/ui/form";
import { RunsTable } from "@/features/runs/RunsTable";

const STATUSES: RunStatus[] = ["queued", "running", "succeeded", "failed", "timeout", "cancelled"];

export default function RunsPage() {
  const navigate = useNavigate();
  const solvers = useSolvers();
  const [filters, setFilters] = useState<RunFilters>({ limit: 25, offset: 0 });
  const [hideBench, setHideBench] = useState(false);
  const [selected, setSelected] = useState<string[]>([]);
  const runs = useRuns(filters);
  const update = (patch: Partial<RunFilters>) => setFilters((f) => ({ ...f, ...patch, offset: 0 }));
  const items = (runs.data?.items ?? []).filter((r) => !hideBench || !r.benchmark_id);
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id].slice(-2)));
  const pair = items.filter((r) => selected.includes(r.id));
  const sameInstance = pair.length === 2 && pair[0]!.instance_id === pair[1]!.instance_id;

  return (
    <>
      <PageHeader
        title="Runs"
        description="Every solver run, including runs ingested from benchmarks."
        actions={
          <Button
            variant="outline"
            disabled={!sameInstance}
            title={sameInstance ? undefined : "Select two succeeded runs on the same instance"}
            onClick={() => navigate(`/compare?instance=${pair[0]!.instance_id}&a=${pair[0]!.id}&b=${pair[1]!.id}`)}
          >
            <Scale /> Compare selected
          </Button>
        }
      />
      <Card>
        <CardHeader>
          <div className="flex flex-wrap items-center gap-2">
            <Select aria-label="Solver" className="w-48" value={filters.solver ?? ""} onChange={(e) => update({ solver: e.target.value || undefined })}>
              <option value="">All solvers</option>
              {solvers.data?.map((s) => (
                <option key={s.name}>{s.name}</option>
              ))}
            </Select>
            <Select aria-label="Status" className="w-40" value={filters.status ?? ""} onChange={(e) => update({ status: (e.target.value || undefined) as RunStatus | undefined })}>
              <option value="">Any status</option>
              {STATUSES.map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
            <label className="flex items-center gap-2 text-sm">
              <Checkbox checked={hideBench} onChange={(e) => setHideBench(e.target.checked)} /> Hide benchmark runs (this page)
            </label>
          </div>
        </CardHeader>
        <CardContent>
          <QueryState query={runs} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No runs match" />}>
            {(d) => (
              <>
                <RunsTable runs={items} selectable selected={new Set(selected)} onToggle={toggle} csvName="runs" />
                <Pager offset={d.offset} limit={d.limit} total={d.total} onChange={(offset) => setFilters((f) => ({ ...f, offset }))} />
              </>
            )}
          </QueryState>
        </CardContent>
      </Card>
    </>
  );
}
