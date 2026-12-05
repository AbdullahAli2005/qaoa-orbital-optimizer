/** Instance-graph helpers: parsing, bitstring decoding, force layout (F-06, F-10). */
import { forceCenter, forceCollide, forceLink, forceManyBody, forceSimulation, type SimulationNodeDatum } from "d3-force";

import type { GraphEdge, GraphNode, InstanceGraph } from "@/api/types";

export function parseGraph(raw: Record<string, unknown> | undefined): InstanceGraph {
  const nodes = (Array.isArray(raw?.nodes) ? raw.nodes : []) as GraphNode[];
  const edges = (Array.isArray(raw?.edges) ? raw.edges : Array.isArray(raw?.links) ? raw.links : []) as GraphEdge[];
  return { nodes: [...nodes].sort((a, b) => a.id - b.id), edges };
}

/** Bit for qubit/node `id` ("1" = chosen: maneuver for P1, scheduled for P2). */
export function bitOf(bitstring: string | null | undefined, id: number): 0 | 1 | null {
  if (!bitstring || id < 0 || id >= bitstring.length) return null;
  return bitstring[id] === "1" ? 1 : 0;
}

export function chosenIds(bitstring: string | null | undefined): number[] {
  if (!bitstring) return [];
  const out: number[] = [];
  for (let i = 0; i < bitstring.length; i++) if (bitstring[i] === "1") out.push(i);
  return out;
}

/** Edges a solution leaves violated (vertex cover: neither end chosen; MIS: both chosen). */
export function violatedEdges(graph: InstanceGraph, bitstring: string | null | undefined, kind: string): Set<number> {
  const bad = new Set<number>();
  if (!bitstring) return bad;
  graph.edges.forEach((e, i) => {
    const a = bitOf(bitstring, e.source);
    const b = bitOf(bitstring, e.target);
    if (a === null || b === null) return;
    if (kind === "vertex_cover" ? a === 0 && b === 0 : a === 1 && b === 1) bad.add(i);
  });
  return bad;
}

export interface LaidOutNode extends GraphNode {
  x: number;
  y: number;
}

interface SimNode extends SimulationNodeDatum {
  id: number;
}

/**
 * Deterministic force layout (fixed initial circle + fixed tick count), normalized to
 * [pad, size-pad]. Runs synchronously: instances are at most a few hundred nodes.
 */
export function layoutGraph(graph: InstanceGraph, width: number, height: number, pad = 24): LaidOutNode[] {
  const n = graph.nodes.length;
  if (n === 0) return [];
  const sim: SimNode[] = graph.nodes.map((node, i) => ({
    id: node.id,
    x: Math.cos((2 * Math.PI * i) / n) * 100,
    y: Math.sin((2 * Math.PI * i) / n) * 100,
  }));
  const ids = new Set(sim.map((s) => s.id));
  const links = graph.edges
    .filter((e) => ids.has(e.source) && ids.has(e.target))
    .map((e) => ({ source: e.source, target: e.target }));
  const simulation = forceSimulation(sim)
    .force("link", forceLink<SimNode, { source: number; target: number }>(links).id((d) => d.id).distance(40))
    .force("charge", forceManyBody().strength(-120))
    .force("center", forceCenter(0, 0))
    .force("collide", forceCollide(10))
    .stop();
  const ticks = Math.min(400, 120 + n * 2);
  for (let i = 0; i < ticks; i++) simulation.tick();

  const xs = sim.map((s) => s.x ?? 0);
  const ys = sim.map((s) => s.y ?? 0);
  const [minX, maxX, minY, maxY] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
  const sx = maxX - minX || 1;
  const sy = maxY - minY || 1;
  const scale = Math.min((width - 2 * pad) / sx, (height - 2 * pad) / sy);
  const ox = (width - sx * scale) / 2;
  const oy = (height - sy * scale) / 2;
  return graph.nodes.map((node, i) => ({
    ...node,
    x: ox + ((sim[i]!.x ?? 0) - minX) * scale,
    y: oy + ((sim[i]!.y ?? 0) - minY) * scale,
  }));
}

/** Edge risk in [0, 1] for coloring P1 conflict graphs (falls back to 0). */
export function edgeRisk(edge: GraphEdge): number {
  const r = edge.max_risk_score;
  return typeof r === "number" && Number.isFinite(r) ? Math.max(0, Math.min(1, r)) : 0;
}
