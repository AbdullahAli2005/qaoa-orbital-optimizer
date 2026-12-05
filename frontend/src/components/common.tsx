/** Small shared building blocks: page header, status badges, stat tiles, pager, export menu. */
import { ChevronLeft, ChevronRight, Download, ImageDown } from "lucide-react";
import { useState, type ReactNode, type RefObject } from "react";

import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/misc";
import { downloadCsv, exportPng, exportSvg } from "@/lib/export";
import { cn } from "@/lib/utils";

export function PageHeader({ title, description, actions }: { title: ReactNode; description?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1 className="truncate text-2xl font-semibold tracking-tight">{title}</h1>
        {description ? <p className="text-muted-foreground mt-1 text-sm">{description}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

const STATUS_VARIANT: Record<string, "success" | "warning" | "danger" | "info" | "secondary"> = {
  succeeded: "success",
  completed: "success",
  running: "info",
  queued: "secondary",
  failed: "danger",
  timeout: "warning",
  cancelled: "warning",
  fetched: "success",
  cached: "secondary",
  stale: "warning",
};

export function StatusBadge({ status }: { status: string }) {
  return (
    <Badge variant={STATUS_VARIANT[status] ?? "secondary"} data-status={status}>
      {status === "running" ? <span className="size-1.5 animate-pulse rounded-full bg-current" aria-hidden /> : null}
      {status}
    </Badge>
  );
}

export function FamilyBadge({ family }: { family: string }) {
  const variant = family === "quantum" ? "info" : family === "exact" ? "success" : "secondary";
  return <Badge variant={variant}>{family}</Badge>;
}

export function Stat({ label, value, hint, className }: { label: string; value: ReactNode; hint?: ReactNode; className?: string }) {
  return (
    <div className={cn("bg-card rounded-lg border px-4 py-3", className)}>
      <p className="text-muted-foreground text-xs">{label}</p>
      <p className="mt-1 text-xl font-semibold tabular-nums">{value}</p>
      {hint ? <p className="text-muted-foreground mt-0.5 text-xs">{hint}</p> : null}
    </div>
  );
}

export function Pager({ offset, limit, total, onChange }: { offset: number; limit: number; total: number; onChange: (offset: number) => void }) {
  if (total <= limit) return <p className="text-muted-foreground mt-3 text-xs">{total} total</p>;
  const page = Math.floor(offset / limit) + 1;
  const pages = Math.ceil(total / limit);
  return (
    <div className="mt-3 flex items-center justify-end gap-2 text-sm">
      <span className="text-muted-foreground mr-auto text-xs">{total} total</span>
      <Button size="icon" variant="outline" aria-label="Previous page" disabled={offset === 0} onClick={() => onChange(Math.max(0, offset - limit))}>
        <ChevronLeft />
      </Button>
      <span className="tabular-nums">
        {page} / {pages}
      </span>
      <Button size="icon" variant="outline" aria-label="Next page" disabled={page >= pages} onClick={() => onChange(offset + limit)}>
        <ChevronRight />
      </Button>
    </div>
  );
}

/** PNG/SVG buttons for the first <svg> inside `target` (charts, graphs, timelines). */
export function ChartExport({ target, filename }: { target: RefObject<HTMLElement | null>; filename: string }) {
  const [busy, setBusy] = useState(false);
  const svg = () => target.current?.querySelector("svg.export-root, svg.recharts-surface, svg") as SVGSVGElement | null;
  return (
    <div className="flex gap-1">
      <Button
        size="sm"
        variant="ghost"
        disabled={busy}
        onClick={async () => {
          const el = svg();
          if (!el) return;
          setBusy(true);
          try {
            await exportPng(el, filename);
          } finally {
            setBusy(false);
          }
        }}
      >
        <ImageDown /> PNG
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => {
          const el = svg();
          if (el) exportSvg(el, filename);
        }}
      >
        SVG
      </Button>
    </div>
  );
}

export function CsvButton({ rows, filename, columns, label = "CSV" }: { rows: Record<string, unknown>[]; filename: string; columns?: string[]; label?: string }) {
  return (
    <Button size="sm" variant="outline" disabled={rows.length === 0} onClick={() => downloadCsv(rows, filename, columns)}>
      <Download /> {label}
    </Button>
  );
}

export function KeyValue({ items, className }: { items: [string, ReactNode][]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-[max-content_1fr] gap-x-4 gap-y-1.5 text-sm", className)}>
      {items.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-muted-foreground">{k}</dt>
          <dd className="min-w-0 truncate" title={typeof v === "string" ? v : undefined}>
            {v ?? "—"}
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <code className={cn("bg-muted rounded px-1.5 py-0.5 font-mono text-xs", className)}>{children}</code>;
}
