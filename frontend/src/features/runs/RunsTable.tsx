import { Link } from "react-router";

import type { Run } from "@/api/types";
import { CsvButton, StatusBadge } from "@/components/common";
import { Checkbox } from "@/components/ui/form";
import { Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { fmtDuration, fmtNum, fmtPct, fmtRelative } from "@/lib/format";

export const RUN_CSV_COLUMNS = [
  "id",
  "instance_id",
  "solver",
  "seed",
  "status",
  "objective",
  "feasible",
  "approx_ratio",
  "success_prob",
  "wall_time_s",
  "depth",
  "two_qubit_gates",
  "n_evals",
  "created_at",
];

export function RunsTable({
  runs,
  showInstance = true,
  selectable,
  selected,
  onToggle,
  csvName,
}: {
  runs: Run[];
  showInstance?: boolean;
  selectable?: boolean;
  selected?: ReadonlySet<string>;
  onToggle?: (id: string) => void;
  csvName?: string;
}) {
  return (
    <div>
      {csvName ? (
        <div className="mb-2 flex justify-end">
          <CsvButton rows={runs as unknown as Record<string, unknown>[]} filename={csvName} columns={RUN_CSV_COLUMNS} />
        </div>
      ) : null}
      <Table>
        <THead>
          <Tr>
            {selectable ? <Th className="w-8" /> : null}
            <Th>Run</Th>
            {showInstance ? <Th>Instance</Th> : null}
            <Th>Solver</Th>
            <Th>Status</Th>
            <Th className="text-right">Objective</Th>
            <Th className="text-right">Approx. ratio</Th>
            <Th className="text-right">P(optimal)</Th>
            <Th className="text-right">Time</Th>
            <Th>Created</Th>
          </Tr>
        </THead>
        <TBody>
          {runs.map((r) => (
            <Tr key={r.id} data-selected={selected?.has(r.id) || undefined}>
              {selectable ? (
                <Td>
                  <Checkbox aria-label={`Select ${r.id}`} checked={selected?.has(r.id) ?? false} disabled={r.status !== "succeeded"} onChange={() => onToggle?.(r.id)} />
                </Td>
              ) : null}
              <Td>
                <Link to={`/runs/${r.id}`} className="font-mono text-xs hover:underline">
                  {r.id}
                </Link>
                {r.benchmark_id ? <span className="text-muted-foreground ml-1 text-xs">(bench)</span> : null}
              </Td>
              {showInstance ? (
                <Td>
                  <Link to={`/instances/${r.instance_id}`} className="font-mono text-xs hover:underline">
                    {r.instance_id}
                  </Link>
                </Td>
              ) : null}
              <Td>
                {r.solver}
                {typeof r.config.p === "number" ? <span className="text-muted-foreground"> · p={r.config.p}</span> : null}
              </Td>
              <Td>
                <StatusBadge status={r.status} />
              </Td>
              <Td className="text-right tabular-nums">
                {fmtNum(r.objective)}
                {r.feasible === false ? <span className="text-destructive ml-1 text-xs">infeasible</span> : null}
              </Td>
              <Td className="text-right tabular-nums">{fmtNum(r.approx_ratio)}</Td>
              <Td className="text-right tabular-nums">{fmtPct(r.success_prob)}</Td>
              <Td className="text-right tabular-nums">{fmtDuration(r.wall_time_s)}</Td>
              <Td className="text-muted-foreground text-xs">{fmtRelative(r.created_at)}</Td>
            </Tr>
          ))}
        </TBody>
      </Table>
    </div>
  );
}
