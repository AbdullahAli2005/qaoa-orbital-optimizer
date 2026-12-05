/** Display formatting helpers. */

export function fmtNum(value: number | null | undefined, digits = 3): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (value !== 0 && (Math.abs(value) >= 1e5 || Math.abs(value) < 10 ** -digits)) {
    return value.toExponential(2);
  }
  return Number(value.toFixed(digits)).toString();
}

export function fmtPct(value: number | null | undefined, digits = 1): string {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  return `${(value * 100).toFixed(digits)}%`;
}

export function fmtDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined) return "—";
  if (seconds < 1e-3) return `${(seconds * 1e6).toFixed(0)} µs`;
  if (seconds < 1) return `${(seconds * 1e3).toFixed(1)} ms`;
  if (seconds < 120) return `${seconds.toFixed(2)} s`;
  const m = Math.floor(seconds / 60);
  if (m < 120) return `${m} min ${Math.round(seconds % 60)} s`;
  return `${(m / 60).toFixed(1)} h`;
}

/** API timestamps are UTC; naive ones (SQLite) get a Z appended. */
export function parseDate(value: string): Date {
  return new Date(/[zZ]|[+-]\d\d:?\d\d$/.test(value) ? value : `${value}Z`);
}

export function fmtDate(value: string | null | undefined): string {
  if (!value) return "—";
  const d = parseDate(value);
  return Number.isNaN(d.getTime())
    ? value
    : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function fmtUtc(value: string | Date): string {
  const d = typeof value === "string" ? parseDate(value) : value;
  return `${d.toISOString().slice(0, 19).replace("T", " ")} UTC`;
}

export function fmtRelative(value: string | null | undefined, now = Date.now()): string {
  if (!value) return "—";
  const diff = (now - parseDate(value).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  return `${Math.floor(diff / 86400)} d ago`;
}

export function titleCase(value: string): string {
  return value.replace(/[_-]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
}

export const KIND_LABEL: Record<string, string> = {
  vertex_cover: "Vertex cover",
  max_independent_set: "Max independent set",
};

export const SOURCE_LABEL: Record<string, string> = {
  real: "P1 · collision avoidance",
  docking: "P2 · docking",
  synthetic: "Synthetic",
  upload: "Uploaded",
};
