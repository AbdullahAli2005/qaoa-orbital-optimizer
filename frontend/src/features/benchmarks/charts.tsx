/** Benchmark charts: metric vs x with CI error bars, box plots, comparison table (F-12, F-13). */
import { useRef } from "react";
import { CartesianGrid, ErrorBar, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import type { ResultGroup } from "@/api/types";
import { ChartExport } from "@/components/common";
import { Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { fmtDuration, fmtNum, fmtPct } from "@/lib/format";

import { METRICS, toSeries, type BoxStats } from "./transforms";

export const PALETTE = ["#3b82f6", "#f59e0b", "#10b981", "#8b5cf6", "#ef4444", "#06b6d4", "#ec4899", "#84cc16", "#64748b", "#a855f7"];
const AXIS = { fontSize: 11, fill: "currentColor" };

export function formatMetric(metric: string, value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (metric === "wall_time_s") return fmtDuration(value);
  return METRICS[metric]?.percent ? fmtPct(value) : fmtNum(value);
}

export function MetricLineChart({
  groups,
  seriesKey,
  xKey,
  metric,
  xLabel,
  logY,
  filename,
}: {
  groups: ResultGroup[];
  seriesKey: string;
  xKey: string;
  metric: string;
  xLabel: string;
  logY?: boolean;
  filename: string;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const { data, series } = toSeries(groups, seriesKey, xKey, metric);
  const useLog = (logY ?? METRICS[metric]?.log) && data.every((d) => series.every((s) => d[s] === undefined || (typeof d[s] === "number" && (d[s] as number) > 0)));
  if (data.length === 0) {
    return <p className="text-muted-foreground py-8 text-center text-sm">No data for {METRICS[metric]?.label ?? metric}.</p>;
  }
  return (
    <div ref={ref}>
      <div className="mb-1 flex items-center justify-between">
        <p className="text-muted-foreground text-xs">
          mean ± 95% cluster-bootstrap CI{useLog ? " · log scale" : ""}
        </p>
        <ChartExport target={ref} filename={filename} />
      </div>
      <div className="text-muted-foreground h-72 w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} margin={{ top: 8, right: 16, bottom: 16, left: 8 }}>
            <CartesianGrid strokeDasharray="3 3" strokeOpacity={0.3} />
            <XAxis dataKey="x" type="number" domain={["dataMin", "dataMax"]} tick={AXIS} allowDecimals={false} label={{ value: xLabel, position: "insideBottom", offset: -8, fontSize: 11, fill: "currentColor" }} />
            <YAxis
              tick={AXIS}
              width={60}
              scale={useLog ? "log" : "auto"}
              domain={useLog ? ["auto", "auto"] : metric === "approx_ratio" ? [(min: number) => Math.min(min, 0.8), "auto"] : ["auto", "auto"]}
              allowDataOverflow={false}
              tickFormatter={(v: number) => formatMetric(metric, v)}
            />
            <Tooltip
              contentStyle={{ background: "var(--card)", border: "1px solid var(--border)", fontSize: 12 }}
              formatter={(v, name) => (Array.isArray(v) ? [null, null] : [formatMetric(metric, Number(v)), name])}
              labelFormatter={(x) => `${xLabel} = ${x}`}
            />
            <Legend wrapperStyle={{ fontSize: 11 }} />
            {series.map((s, i) => (
              <Line key={s} type="monotone" dataKey={s} stroke={PALETTE[i % PALETTE.length]} strokeWidth={2} dot={{ r: 3 }} connectNulls isAnimationActive={false}>
                <ErrorBar dataKey={`${s}__err`} width={4} strokeWidth={1} stroke={PALETTE[i % PALETTE.length]} />
              </Line>
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  );
}

/** Horizontal-axis categories, vertical value axis; whiskers 1.5 IQR, outliers as dots. */
export function BoxPlot({ boxes, metric, filename }: { boxes: BoxStats[]; metric: string; filename: string }) {
  const ref = useRef<HTMLDivElement>(null);
  if (boxes.length === 0) return <p className="text-muted-foreground py-8 text-center text-sm">No successful runs to plot.</p>;
  const width = Math.max(360, 90 * boxes.length + 80);
  const height = 280;
  const m = { top: 12, right: 12, bottom: 56, left: 56 };
  const lo = Math.min(...boxes.map((b) => b.min));
  const hi = Math.max(...boxes.map((b) => b.max));
  const span = hi - lo || Math.abs(hi) || 1;
  const yMin = lo - span * 0.05;
  const yMax = hi + span * 0.05;
  const y = (v: number) => m.top + (1 - (v - yMin) / (yMax - yMin)) * (height - m.top - m.bottom);
  const band = (width - m.left - m.right) / boxes.length;
  const ticks = Array.from({ length: 5 }, (_, i) => yMin + ((yMax - yMin) * i) / 4);

  return (
    <div ref={ref}>
      <div className="mb-1 flex items-center justify-between">
        <p className="text-muted-foreground text-xs">per-run distribution · box = IQR, line = median, ◆ = mean</p>
        <ChartExport target={ref} filename={filename} />
      </div>
      <div className="overflow-x-auto">
        <svg width={width} height={height} className="export-root text-muted-foreground" role="img" aria-label={`Box plot of ${METRICS[metric]?.label ?? metric}`} data-testid="box-plot">
          {ticks.map((t) => (
            <g key={t}>
              <line x1={m.left} x2={width - m.right} y1={y(t)} y2={y(t)} stroke="currentColor" strokeOpacity={0.15} strokeDasharray="3 3" />
              <text x={m.left - 6} y={y(t)} textAnchor="end" dominantBaseline="middle" fontSize={10} fill="currentColor">
                {formatMetric(metric, t)}
              </text>
            </g>
          ))}
          {boxes.map((b, i) => {
            const cx = m.left + band * (i + 0.5);
            const w = Math.min(44, band * 0.55);
            const color = PALETTE[i % PALETTE.length]!;
            return (
              <g key={b.label} data-box={b.label}>
                <title>{`${b.label} (n=${b.n})\nmedian ${formatMetric(metric, b.median)}\nIQR ${formatMetric(metric, b.q1)} – ${formatMetric(metric, b.q3)}\nmean ${formatMetric(metric, b.mean)}`}</title>
                <line x1={cx} x2={cx} y1={y(b.lowWhisker)} y2={y(b.highWhisker)} stroke={color} />
                <line x1={cx - w / 4} x2={cx + w / 4} y1={y(b.lowWhisker)} y2={y(b.lowWhisker)} stroke={color} />
                <line x1={cx - w / 4} x2={cx + w / 4} y1={y(b.highWhisker)} y2={y(b.highWhisker)} stroke={color} />
                <rect x={cx - w / 2} y={y(b.q3)} width={w} height={Math.max(1, y(b.q1) - y(b.q3))} fill={color} fillOpacity={0.25} stroke={color} />
                <line x1={cx - w / 2} x2={cx + w / 2} y1={y(b.median)} y2={y(b.median)} stroke={color} strokeWidth={2} />
                <path d={`M${cx} ${y(b.mean) - 4} l4 4 l-4 4 l-4 -4z`} fill={color} />
                {b.outliers.map((o, j) => (
                  <circle key={j} cx={cx} cy={y(o)} r={2.5} fill="none" stroke={color} />
                ))}
                <text x={cx} y={height - m.bottom + 14} textAnchor="end" fontSize={10} fill="currentColor" transform={`rotate(-30 ${cx} ${height - m.bottom + 14})`}>
                  {b.label.length > 18 ? `${b.label.slice(0, 17)}…` : b.label}
                </text>
              </g>
            );
          })}
          <line x1={m.left} x2={m.left} y1={m.top} y2={height - m.bottom} stroke="currentColor" strokeOpacity={0.4} />
        </svg>
      </div>
    </div>
  );
}

/** Groups (one per solver variant) × metrics with CIs; best value per column highlighted. */
export function ComparisonTable({ groups, labelKey, metrics }: { groups: ResultGroup[]; labelKey: string; metrics: string[] }) {
  const best: Record<string, number> = {};
  for (const m of metrics) {
    const vals = groups.map((g) => g[`${m}_mean`]).filter((v): v is number => typeof v === "number");
    if (vals.length) best[m] = METRICS[m]?.higherIsBetter ? Math.max(...vals) : Math.min(...vals);
  }
  return (
    <Table>
      <THead>
        <Tr>
          <Th>{labelKey.replace(/_/g, " ")}</Th>
          <Th className="text-right">runs</Th>
          {metrics.map((m) => (
            <Th key={m} className="text-right">
              {METRICS[m]?.label ?? m}
            </Th>
          ))}
        </Tr>
      </THead>
      <TBody>
        {groups.map((g, i) => (
          <Tr key={i}>
            <Td className="font-medium">{String(g[labelKey] ?? "—")}</Td>
            <Td className="text-right tabular-nums">
              {g.n_ok ?? "—"}/{g.n_runs ?? "—"}
            </Td>
            {metrics.map((m) => {
              const mean = g[`${m}_mean`];
              const lo = g[`${m}_ci_low`];
              const hi = g[`${m}_ci_high`];
              const isBest = typeof mean === "number" && best[m] !== undefined && mean === best[m] && groups.length > 1;
              return (
                <Td key={m} className={`text-right tabular-nums ${isBest ? "font-semibold text-emerald-600 dark:text-emerald-400" : ""}`}>
                  {typeof mean === "number" ? formatMetric(m, mean) : "—"}
                  {typeof lo === "number" && typeof hi === "number" && lo !== hi ? (
                    <span className="text-muted-foreground ml-1 text-xs font-normal">
                      [{formatMetric(m, lo)}, {formatMetric(m, hi)}]
                    </span>
                  ) : null}
                </Td>
              );
            })}
          </Tr>
        ))}
      </TBody>
    </Table>
  );
}
