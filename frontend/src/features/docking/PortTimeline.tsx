/**
 * P2 docking schedule as a ports × time-slot Gantt chart (F-15). Bars are the chosen
 * (vehicle, port, start slot) options of a solution; background shading = station
 * sunlight per slot; unscheduled vehicles and port overlaps are called out.
 */
import { useMemo } from "react";

import type { GraphNode, InstanceGraph } from "@/api/types";
import { bitOf } from "@/lib/graph";

import { PALETTE } from "@/features/benchmarks/charts";

export interface DockingMeta {
  horizon?: { start?: string; n_slots?: number; slot_minutes?: number };
  availability?: { sunlit_fraction?: number[]; ground_contact_fraction?: number[] };
  vehicles?: { id: string; kind: string; priority: number; dwell_slots: number; earliest_slot: number; latest_slot: number }[];
  ports?: { name: string; corridor: string; accepts: string[] }[];
}

export interface Booking {
  node: GraphNode;
  port: string;
  vehicle: string;
  start: number;
  end: number;
  conflict: boolean;
}

/** Chosen docking options and per-port overlaps for a bitstring. */
export function bookings(graph: InstanceGraph, bitstring: string | null | undefined): Booking[] {
  const chosen = graph.nodes.filter((n) => bitOf(bitstring, n.id) === 1 && n.port && n.vehicle);
  const out: Booking[] = chosen.map((n) => ({
    node: n,
    port: n.port!,
    vehicle: n.vehicle!,
    start: n.start_slot ?? 0,
    end: n.end_slot ?? (n.start_slot ?? 0) + 1,
    conflict: false,
  }));
  for (let i = 0; i < out.length; i++) {
    for (let j = i + 1; j < out.length; j++) {
      const a = out[i]!;
      const b = out[j]!;
      const samePortOverlap = a.port === b.port && a.start < b.end && b.start < a.end;
      if (samePortOverlap || a.vehicle === b.vehicle) a.conflict = b.conflict = true;
    }
  }
  return out;
}

export function PortTimeline({
  graph,
  metadata,
  bitstring,
  title,
}: {
  graph: InstanceGraph;
  metadata: DockingMeta;
  bitstring: string | null | undefined;
  title?: string;
}) {
  const ports = useMemo(() => {
    const fromMeta = metadata.ports?.map((p) => p.name) ?? [];
    const fromNodes = [...new Set(graph.nodes.map((n) => n.port).filter((p): p is string => Boolean(p)))];
    return fromMeta.length ? fromMeta : fromNodes;
  }, [graph, metadata]);
  const vehicles = useMemo(
    () => metadata.vehicles?.map((v) => v.id) ?? [...new Set(graph.nodes.map((n) => n.vehicle).filter((v): v is string => Boolean(v)))],
    [graph, metadata],
  );
  const nSlots = metadata.horizon?.n_slots ?? Math.max(1, ...graph.nodes.map((n) => n.end_slot ?? 0)) + 1;
  const slotMin = metadata.horizon?.slot_minutes ?? 90;
  const books = useMemo(() => bookings(graph, bitstring), [graph, bitstring]);
  const scheduled = new Set(books.map((b) => b.vehicle));
  const missing = vehicles.filter((v) => !scheduled.has(v));
  const color = (v: string) => PALETTE[Math.max(0, vehicles.indexOf(v)) % PALETTE.length]!;
  const sun = metadata.availability?.sunlit_fraction ?? [];

  const width = 760;
  const rowH = 34;
  const m = { top: 24, right: 12, bottom: 28, left: 72 };
  const height = m.top + m.bottom + rowH * ports.length;
  const x = (slot: number) => m.left + (slot / nSlots) * (width - m.left - m.right);
  const tickEvery = nSlots > 48 ? 8 : nSlots > 16 ? 4 : 1;

  return (
    <div>
      {title ? <p className="mb-1 text-sm font-medium">{title}</p> : null}
      <div className="overflow-x-auto">
        <svg viewBox={`0 0 ${width} ${height}`} className="export-root text-muted-foreground h-auto w-full min-w-[560px]" role="img" aria-label="Docking schedule" data-testid="port-timeline">
          {sun.map((f, s) =>
            f < 1 ? <rect key={s} x={x(s)} y={m.top} width={x(s + 1) - x(s)} height={rowH * ports.length} fill="#0f172a" fillOpacity={0.08 + 0.25 * (1 - f)} /> : null,
          )}
          {ports.map((p, i) => (
            <g key={p}>
              <line x1={m.left} x2={width - m.right} y1={m.top + rowH * (i + 1)} y2={m.top + rowH * (i + 1)} stroke="currentColor" strokeOpacity={0.15} />
              <text x={m.left - 8} y={m.top + rowH * i + rowH / 2} textAnchor="end" dominantBaseline="middle" fontSize={11} fill="currentColor">
                {p}
              </text>
            </g>
          ))}
          {Array.from({ length: Math.floor(nSlots / tickEvery) + 1 }, (_, k) => k * tickEvery).map((s) => (
            <g key={s}>
              <line x1={x(s)} x2={x(s)} y1={m.top} y2={height - m.bottom} stroke="currentColor" strokeOpacity={0.1} />
              <text x={x(s)} y={height - m.bottom + 14} textAnchor="middle" fontSize={9} fill="currentColor">
                {s}
              </text>
            </g>
          ))}
          <text x={width - m.right} y={height - 4} textAnchor="end" fontSize={9} fill="currentColor">
            slot ({slotMin} min each)
          </text>
          {books.map((b) => {
            const row = ports.indexOf(b.port);
            if (row < 0) return null;
            return (
              <g key={b.node.id} data-booking={b.vehicle}>
                <title>{`${b.vehicle} → ${b.port} (${b.node.corridor ?? ""})\nslots ${b.start}–${b.end}${b.conflict ? "\nCONFLICT" : ""}`}</title>
                <rect
                  x={x(b.start)}
                  y={m.top + rowH * row + 5}
                  width={Math.max(2, x(b.end) - x(b.start))}
                  height={rowH - 10}
                  rx={4}
                  fill={color(b.vehicle)}
                  fillOpacity={0.85}
                  stroke={b.conflict ? "#ef4444" : "none"}
                  strokeWidth={b.conflict ? 2.5 : 0}
                />
                <text x={x(b.start) + 6} y={m.top + rowH * row + rowH / 2} dominantBaseline="middle" fontSize={10} fill="white" fontWeight={600}>
                  {b.vehicle}
                </text>
              </g>
            );
          })}
        </svg>
      </div>
      <div className="text-muted-foreground mt-2 flex flex-wrap gap-x-4 gap-y-1 text-xs">
        {vehicles.map((v) => (
          <span key={v} className="inline-flex items-center gap-1.5">
            <span className="size-2.5 rounded-sm" style={{ background: color(v) }} />
            {v}
            {scheduled.has(v) ? "" : " (not scheduled)"}
          </span>
        ))}
        {sun.some((f) => f < 1) ? <span>shaded = station in eclipse</span> : null}
        {books.some((b) => b.conflict) ? <span className="text-destructive">red outline = conflicting bookings</span> : null}
        {bitstring && missing.length === 0 ? <span className="text-emerald-600 dark:text-emerald-400">all vehicles scheduled</span> : null}
      </div>
    </div>
  );
}
