/**
 * QUBO matrix heatmap (F-07): diagonal = linear terms, off-diagonal = couplings
 * (symmetrized). Diverging color scale centred on zero, so penalty couplings (positive)
 * and rewards (negative) read at a glance. SVG for export; hover shows the exact value.
 */
import { useMemo, useState } from "react";

import type { Qubo } from "@/api/types";
import { fmtNum } from "@/lib/format";

export function quboMatrix(qubo: Pick<Qubo, "n_qubits" | "linear" | "quadratic">): number[][] {
  const n = qubo.n_qubits;
  const m = Array.from({ length: n }, () => new Array<number>(n).fill(0));
  qubo.linear.forEach((v, i) => {
    if (i < n) m[i]![i] = v;
  });
  for (const [a, b, v] of qubo.quadratic) {
    if (a >= n || b >= n) continue;
    if (a === b) {
      m[a]![a]! += v;
    } else {
      m[a]![b]! += v / 2;
      m[b]![a]! += v / 2;
    }
  }
  return m;
}

/** Diverging blue (negative) – neutral – red (positive), magnitude relative to `max`. */
export function divergingColor(value: number, max: number): string {
  if (max <= 0 || value === 0) return "rgba(148,163,184,0.12)";
  const t = Math.min(1, Math.abs(value) / max);
  const alpha = 0.15 + 0.85 * Math.sqrt(t);
  return value > 0 ? `rgba(239,68,68,${alpha.toFixed(3)})` : `rgba(59,130,246,${alpha.toFixed(3)})`;
}

export function QuboHeatmap({ qubo }: { qubo: Qubo }) {
  const matrix = useMemo(() => quboMatrix(qubo), [qubo]);
  const n = qubo.n_qubits;
  const max = useMemo(() => Math.max(0, ...matrix.flat().map(Math.abs)), [matrix]);
  const [hover, setHover] = useState<[number, number] | null>(null);
  const cell = Math.max(3, Math.min(28, Math.floor(560 / Math.max(1, n))));
  const showLabels = n <= 24;
  const margin = showLabels ? 56 : 8;
  const size = n * cell;

  if (n === 0) return <p className="text-muted-foreground text-sm">Empty QUBO.</p>;
  const hv = hover ? matrix[hover[0]]![hover[1]]! : null;

  return (
    <div>
      <div className="overflow-auto">
        <svg
          width={size + margin + 8}
          height={size + margin + 8}
          className="export-root"
          role="img"
          aria-label={`QUBO matrix ${n} by ${n}`}
          data-testid="qubo-heatmap"
          onMouseLeave={() => setHover(null)}
        >
          <g transform={`translate(${margin},${margin})`}>
            {matrix.map((row, i) =>
              row.map((v, j) =>
                v === 0 && i !== j ? null : (
                  <rect
                    key={`${i}-${j}`}
                    x={j * cell}
                    y={i * cell}
                    width={cell}
                    height={cell}
                    fill={divergingColor(v, max)}
                    stroke={i === j ? "rgba(100,116,139,0.6)" : "none"}
                    strokeWidth={i === j ? 0.6 : 0}
                    onMouseEnter={() => setHover([i, j])}
                  />
                ),
              ),
            )}
            <rect width={size} height={size} fill="none" stroke="rgba(100,116,139,0.5)" />
            {showLabels
              ? qubo.labels.slice(0, n).map((label, i) => (
                  <g key={label + i}>
                    <text x={-4} y={i * cell + cell / 2} textAnchor="end" dominantBaseline="middle" fontSize={9} className="fill-muted-foreground">
                      {label.slice(0, 9)}
                    </text>
                    <text
                      transform={`translate(${j2x(i, cell)},-4) rotate(-60)`}
                      fontSize={9}
                      className="fill-muted-foreground"
                    >
                      {label.slice(0, 9)}
                    </text>
                  </g>
                ))
              : null}
          </g>
        </svg>
      </div>
      <div className="text-muted-foreground mt-2 flex flex-wrap items-center gap-4 text-xs">
        <span className="inline-flex items-center gap-1.5">
          <span className="size-3 rounded-sm" style={{ background: divergingColor(-max, max) }} /> negative (reward)
        </span>
        <span className="inline-flex items-center gap-1.5">
          <span className="size-3 rounded-sm" style={{ background: divergingColor(max, max) }} /> positive (penalty)
        </span>
        <span>|max| = {fmtNum(max)} · offset {fmtNum(qubo.offset)} · penalty {fmtNum(qubo.penalty)}</span>
        {hover && hv !== null ? (
          <span className="text-foreground font-mono" data-testid="qubo-hover">
            Q[{qubo.labels[hover[0]] ?? hover[0]}, {qubo.labels[hover[1]] ?? hover[1]}] = {fmtNum(hv, 4)}
          </span>
        ) : null}
      </div>
    </div>
  );
}

function j2x(j: number, cell: number): number {
  return j * cell + cell / 2;
}
