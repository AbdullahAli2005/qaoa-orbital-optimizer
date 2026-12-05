/** Convergence chart (live + final trace, F-09) and bitstring probability histogram (F-10). */
import { useRef } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { DistributionEntry, TracePoint } from "@/api/types";
import { ChartExport } from "@/components/common";
import { fmtNum, fmtPct } from "@/lib/format";

const AXIS = { fontSize: 11, fill: "currentColor" };

/** Running best (min for energies; for objective traces, solver-improving values). */
export function withRunningBest(points: TracePoint[], sense: "min" | "max" = "min") {
  let best = sense === "min" ? Infinity : -Infinity;
  return points.map((p) => {
    best = sense === "min" ? Math.min(best, p.value) : Math.max(best, p.value);
    return { ...p, best };
  });
}

export function ConvergenceChart({
  points,
  kind,
  reference,
  referenceLabel = "optimum",
  live,
  sense = "min",
  filename = "convergence",
}: {
  points: TracePoint[];
  kind: "energy" | "objective" | null | undefined;
  reference?: number | null;
  referenceLabel?: string;
  live?: boolean;
  sense?: "min" | "max";
  filename?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const data = withRunningBest(points, sense);
  const yLabel = kind === "energy" ? "⟨H⟩ (expected energy)" : "objective";
  return (
    <div ref={ref}>
      <div className="mb-1 flex items-center justify-between">
        <p className="text-muted-foreground text-xs">
          {points.length} evaluations · y = {yLabel}
          {live ? <span className="ml-2 text-sky-500">● live</span> : null}
        </p>
        <ChartExport target={ref} filename={filename} />
      </div>
      <div className="text-muted-foreground h-64 w-full" data-testid="convergence-chart">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 4, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.3} />
            <XAxis dataKey="iteration" tick={AXIS} type="number" domain={["dataMin", "dataMax"]} allowDecimals={false} />
            <YAxis tick={AXIS} width={56} domain={["auto", "auto"]} tickFormatter={(v: number) => fmtNum(v, 2)} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", fontSize: 12 }}
              formatter={(v, name) => [fmtNum(Number(v), 4), name === "best" ? "best so far" : yLabel]}
              labelFormatter={(l) => `evaluation ${l}`}
            />
            {reference !== null && reference !== undefined ? (
              <ReferenceLine y={reference} stroke="#10b981" strokeDasharray="6 3" label={{ value: referenceLabel, fontSize: 10, fill: "#10b981", position: "insideTopRight" }} />
            ) : null}
            <Line type="monotone" dataKey="value" stroke="#3b82f6" dot={false} strokeWidth={1.5} isAnimationActive={false} name="value" />
            <Line type="stepAfter" dataKey="best" stroke="#f59e0b" dot={false} strokeWidth={1.5} isAnimationActive={false} name="best" />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

export function histogramColor(entry: DistributionEntry): string {
  if (entry.optimal) return "#10b981";
  if (entry.feasible) return "#3b82f6";
  return "#94a3b8";
}

export function ProbabilityHistogram({
  entries,
  selected,
  onSelect,
  filename = "distribution",
}: {
  entries: DistributionEntry[];
  selected?: string | null;
  onSelect?: (bitstring: string) => void;
  filename?: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  return (
    <div ref={ref}>
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <div className="text-muted-foreground flex flex-wrap gap-3 text-xs">
          <span className="inline-flex items-center gap-1"><span className="size-2.5 rounded-sm bg-[#10b981]" /> optimal</span>
          <span className="inline-flex items-center gap-1"><span className="size-2.5 rounded-sm bg-[#3b82f6]" /> feasible</span>
          <span className="inline-flex items-center gap-1"><span className="size-2.5 rounded-sm bg-[#94a3b8]" /> infeasible</span>
          {onSelect ? <span>click a bar to show it on the graph</span> : null}
        </div>
        <ChartExport target={ref} filename={filename} />
      </div>
      <div className="text-muted-foreground h-64 w-full" data-testid="probability-histogram">
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={entries} margin={{ top: 8, right: 8, bottom: 40, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.3} vertical={false} />
            <XAxis dataKey="bitstring" tick={{ ...AXIS, fontSize: 9 }} angle={-60} textAnchor="end" interval={entries.length > 24 ? "preserveStartEnd" : 0} />
            <YAxis tick={AXIS} width={48} tickFormatter={(v: number) => fmtPct(v, 0)} />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", fontSize: 12 }}
              formatter={(v) => [fmtPct(Number(v), 2), "probability"]}
              labelFormatter={(bits, payload) => {
                const e = payload?.[0]?.payload as DistributionEntry | undefined;
                return e ? `${bits} · objective ${fmtNum(e.objective)}${e.feasible ? "" : " · infeasible"}${e.optimal ? " · optimal" : ""}` : String(bits);
              }}
            />
            <Bar dataKey="probability" isAnimationActive={false} onClick={(d: { payload?: DistributionEntry }) => d.payload && onSelect?.(d.payload.bitstring)} cursor={onSelect ? "pointer" : undefined}>
              {entries.map((e) => (
                <Cell key={e.bitstring} fill={histogramColor(e)} stroke={selected === e.bitstring ? "currentColor" : undefined} strokeWidth={selected === e.bitstring ? 2 : 0} />
              ))}
            </Bar>
          </BarChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}
