/** Export tables as CSV and charts (any <svg>) as SVG or PNG (F-16). */

type Cell = string | number | boolean | null | undefined;

function csvCell(value: Cell): string {
  if (value === null || value === undefined) return "";
  const text = String(value);
  return /[",\n\r]/.test(text) ? `"${text.replace(/"/g, '""')}"` : text;
}

/** Rows of objects → CSV; columns default to the union of keys in first-seen order. */
export function toCsv(rows: Record<string, unknown>[], columns?: string[]): string {
  const cols =
    columns ??
    rows.reduce<string[]>((acc, row) => {
      for (const k of Object.keys(row)) if (!acc.includes(k)) acc.push(k);
      return acc;
    }, []);
  const lines = [cols.map(csvCell).join(",")];
  for (const row of rows) {
    lines.push(
      cols
        .map((c) => {
          const v = row[c];
          return csvCell(typeof v === "object" && v !== null ? JSON.stringify(v) : (v as Cell));
        })
        .join(","),
    );
  }
  return lines.join("\n") + "\n";
}

export function downloadBlob(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function downloadText(text: string, filename: string, type = "text/plain"): void {
  downloadBlob(new Blob([text], { type: `${type};charset=utf-8` }), filename);
}

export function downloadCsv(rows: Record<string, unknown>[], filename: string, columns?: string[]): void {
  downloadText(toCsv(rows, columns), filename.endsWith(".csv") ? filename : `${filename}.csv`, "text/csv");
}

const COMPUTED_PROPS = ["fill", "stroke", "stroke-width", "stroke-dasharray", "opacity", "font-size", "font-family", "font-weight", "text-anchor", "dominant-baseline"];

/** Serialize an SVG with computed styles inlined (so CSS variables/classes survive export). */
export function serializeSvg(svg: SVGSVGElement): string {
  const clone = svg.cloneNode(true) as SVGSVGElement;
  const src = svg.querySelectorAll("*");
  const dst = clone.querySelectorAll("*");
  src.forEach((node, i) => {
    const target = dst[i] as SVGElement | undefined;
    if (!target || typeof window.getComputedStyle !== "function") return;
    const style = window.getComputedStyle(node);
    const inline = COMPUTED_PROPS.map((p) => {
      const v = style.getPropertyValue(p);
      return v ? `${p}:${v}` : "";
    })
      .filter(Boolean)
      .join(";");
    if (inline) target.setAttribute("style", `${inline};${target.getAttribute("style") ?? ""}`);
  });
  const { width, height } = svg.getBoundingClientRect();
  clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
  if (width && height) {
    clone.setAttribute("width", String(width));
    clone.setAttribute("height", String(height));
  }
  const bg = window.getComputedStyle?.(document.body).backgroundColor;
  if (bg) clone.style.backgroundColor = bg;
  return new XMLSerializer().serializeToString(clone);
}

export function exportSvg(svg: SVGSVGElement, filename: string): void {
  downloadText(serializeSvg(svg), `${filename}.svg`, "image/svg+xml");
}

export async function exportPng(svg: SVGSVGElement, filename: string, scale = 2): Promise<void> {
  const text = serializeSvg(svg);
  const { width, height } = svg.getBoundingClientRect();
  const img = new Image();
  const url = URL.createObjectURL(new Blob([text], { type: "image/svg+xml;charset=utf-8" }));
  try {
    await new Promise<void>((resolve, reject) => {
      img.onload = () => resolve();
      img.onerror = () => reject(new Error("could not render SVG"));
      img.src = url;
    });
    const canvas = document.createElement("canvas");
    canvas.width = Math.max(1, Math.round(width * scale));
    canvas.height = Math.max(1, Math.round(height * scale));
    const ctx = canvas.getContext("2d");
    if (!ctx) throw new Error("canvas unavailable");
    ctx.scale(scale, scale);
    ctx.drawImage(img, 0, 0, width, height);
    const blob = await new Promise<Blob | null>((r) => canvas.toBlob(r, "image/png"));
    if (blob) downloadBlob(blob, `${filename}.png`);
  } finally {
    URL.revokeObjectURL(url);
  }
}

/** Export a <canvas> (e.g. the 3D scene) as PNG. */
export function exportCanvasPng(canvas: HTMLCanvasElement, filename: string): void {
  canvas.toBlob((blob) => blob && downloadBlob(blob, `${filename}.png`), "image/png");
}
