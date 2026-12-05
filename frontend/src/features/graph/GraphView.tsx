/**
 * Instance graph as SVG (F-06) with an optional solution overlay (F-10) or a two-solution
 * diff (F-13). Nodes: qubits (P1 satellites, P2 docking options); size ~ weight.
 * Edges: conflicts, colored by conjunction risk on P1 graphs; violated edges dashed red.
 */
import { useMemo, useState } from "react";

import type { InstanceGraph } from "@/api/types";
import { bitOf, edgeRisk, layoutGraph, violatedEdges } from "@/lib/graph";

export const NODE_COLORS = {
  chosen: "#f59e0b",
  idle: "#94a3b8",
  none: "#64748b",
  onlyA: "#8b5cf6",
  onlyB: "#06b6d4",
  both: "#f59e0b",
  violated: "#ef4444",
};

function riskColor(risk: number): string {
  // slate → orange → red
  if (risk <= 0) return "#94a3b8";
  if (risk < 0.5) return "#fb923c";
  return "#ef4444";
}

export interface GraphViewProps {
  graph: InstanceGraph;
  kind: string;
  bitstring?: string | null;
  /** Second solution: nodes are colored by agreement (diff mode). */
  compareBitstring?: string | null;
  labels?: { a: string; b: string };
  height?: number;
  showLabels?: boolean;
}

export function GraphView({ graph, kind, bitstring, compareBitstring, labels, height = 420, showLabels }: GraphViewProps) {
  const width = 640;
  const nodes = useMemo(() => layoutGraph(graph, width, height), [graph, height]);
  const byId = useMemo(() => new Map(nodes.map((n) => [n.id, n])), [nodes]);
  const bad = useMemo(() => violatedEdges(graph, bitstring, kind), [graph, bitstring, kind]);
  const [hover, setHover] = useState<number | null>(null);
  const weights = graph.nodes.map((n) => n.weight ?? 1);
  const wMax = Math.max(1, ...weights);
  const labelsOn = showLabels ?? graph.nodes.length <= 30;
  const diff = compareBitstring !== undefined && compareBitstring !== null;
  const chosenWord = kind === "vertex_cover" ? "maneuver" : "scheduled";

  const nodeColor = (id: number): string => {
    const a = bitOf(bitstring, id);
    if (diff) {
      const b = bitOf(compareBitstring, id);
      if (a === 1 && b === 1) return NODE_COLORS.both;
      if (a === 1) return NODE_COLORS.onlyA;
      if (b === 1) return NODE_COLORS.onlyB;
      return NODE_COLORS.idle;
    }
    if (a === null) return NODE_COLORS.none;
    return a === 1 ? NODE_COLORS.chosen : NODE_COLORS.idle;
  };

  if (graph.nodes.length === 0) {
    return <p className="text-muted-foreground text-sm">This instance has no variables.</p>;
  }

  const hovered = hover !== null ? byId.get(hover) : undefined;

  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="export-root bg-muted/30 h-auto w-full rounded-lg"
        role="img"
        aria-label={`Graph with ${graph.nodes.length} nodes and ${graph.edges.length} edges`}
        data-testid="graph-view"
      >
        <g>
          {graph.edges.map((e, i) => {
            const s = byId.get(e.source);
            const t = byId.get(e.target);
            if (!s || !t) return null;
            const violated = bad.has(i);
            const risk = edgeRisk(e);
            const active = hover === null || hover === e.source || hover === e.target;
            return (
              <line
                key={i}
                x1={s.x}
                y1={s.y}
                x2={t.x}
                y2={t.y}
                stroke={violated ? NODE_COLORS.violated : riskColor(risk)}
                strokeWidth={violated ? 2.5 : 1 + 2 * risk}
                strokeDasharray={violated ? "5 3" : undefined}
                strokeOpacity={active ? 0.8 : 0.15}
                data-violated={violated || undefined}
              >
                <title>
                  {`${s.label ?? s.id} — ${t.label ?? t.id}` +
                    (e.min_miss_km !== undefined ? `\nmin miss ${e.min_miss_km.toFixed(2)} km` : "") +
                    (e.n_events !== undefined ? `\n${e.n_events} events` : "") +
                    (violated ? "\nconstraint violated" : "")}
                </title>
              </line>
            );
          })}
        </g>
        <g>
          {nodes.map((n) => {
            const r = 5 + 7 * Math.sqrt((n.weight ?? 1) / wMax);
            const bit = bitOf(bitstring, n.id);
            return (
              <g
                key={n.id}
                transform={`translate(${n.x},${n.y})`}
                onMouseEnter={() => setHover(n.id)}
                onMouseLeave={() => setHover(null)}
                style={{ cursor: "default" }}
                data-node={n.id}
                data-bit={bit ?? undefined}
              >
                <circle
                  r={r}
                  fill={nodeColor(n.id)}
                  stroke={n.maneuverable === false ? "#0f172a" : "white"}
                  strokeWidth={n.maneuverable === false ? 2 : 1.2}
                  opacity={hover === null || hover === n.id ? 1 : 0.6}
                />
                {labelsOn ? (
                  <text y={r + 11} textAnchor="middle" fontSize={9} fill="currentColor" className="fill-foreground/70 pointer-events-none">
                    {String(n.label ?? n.id).slice(0, 18)}
                  </text>
                ) : null}
              </g>
            );
          })}
        </g>
      </svg>

      {hovered ? (
        <div className="bg-popover pointer-events-none absolute top-2 right-2 max-w-60 rounded-md border px-3 py-2 text-xs shadow-sm">
          <p className="font-medium">{hovered.label ?? `node ${hovered.id}`}</p>
          <p className="text-muted-foreground">qubit {hovered.id} · weight {hovered.weight?.toFixed(3) ?? "—"}</p>
          {hovered.norad_id ? <p className="text-muted-foreground">NORAD {hovered.norad_id}{hovered.object_type ? ` · ${hovered.object_type}` : ""}</p> : null}
          {hovered.vehicle ? (
            <p className="text-muted-foreground">
              {hovered.vehicle} → {hovered.port} · slots {hovered.start_slot}–{hovered.end_slot}
            </p>
          ) : null}
          {bitstring ? <p>decision: {bitOf(bitstring, hovered.id) === 1 ? chosenWord : "—"}</p> : null}
        </div>
      ) : null}

      <div className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {diff ? (
          <>
            <Legend color={NODE_COLORS.both} label="both" />
            <Legend color={NODE_COLORS.onlyA} label={`only ${labels?.a ?? "A"}`} />
            <Legend color={NODE_COLORS.onlyB} label={`only ${labels?.b ?? "B"}`} />
            <Legend color={NODE_COLORS.idle} label="neither" />
          </>
        ) : bitstring ? (
          <>
            <Legend color={NODE_COLORS.chosen} label={chosenWord} />
            <Legend color={NODE_COLORS.idle} label={kind === "vertex_cover" ? "no maneuver" : "not scheduled"} />
            {bad.size ? <Legend color={NODE_COLORS.violated} label={`${bad.size} violated`} line /> : null}
          </>
        ) : null}
        {graph.edges.some((e) => e.max_risk_score !== undefined) ? (
          <>
            <Legend color="#94a3b8" label="low risk" line />
            <Legend color="#fb923c" label="medium" line />
            <Legend color="#ef4444" label="high" line />
          </>
        ) : null}
        {graph.nodes.some((n) => n.maneuverable === false) ? <span>dark ring = cannot maneuver</span> : null}
      </div>
    </div>
  );
}

function Legend({ color, label, line }: { color: string; label: string; line?: boolean }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span className={line ? "h-0.5 w-4" : "size-2.5 rounded-full"} style={{ background: color }} />
      {label}
    </span>
  );
}
