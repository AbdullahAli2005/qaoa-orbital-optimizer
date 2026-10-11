import { RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Health = { status: "checking" | "ok" | "down"; qiskit?: string | null };

const STATUS_DOT: Record<Health["status"], string> = {
  ok: "bg-emerald-500",
  down: "bg-destructive",
  checking: "bg-muted-foreground",
};

async function loadHealth(): Promise<Health> {
  try {
    const res = await fetch("/api/v1/health");
    if (!res.ok) throw new Error(String(res.status));
    const body = (await res.json()) as { versions: Record<string, string | null> };
    return { status: "ok", qiskit: body.versions.qiskit };
  } catch {
    return { status: "down" };
  }
}

// Phase 0 placeholder. The real app shell (routing, layout, theme) lands in F-02.
export default function App() {
  const [health, setHealth] = useState<Health>({ status: "checking" });

  useEffect(() => {
    let cancelled = false;
    void loadHealth().then((h) => {
      if (!cancelled) setHealth(h);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const recheck = () => {
    setHealth({ status: "checking" });
    void loadHealth().then(setHealth);
  };

  const label =
    health.status === "ok"
      ? `API online · Qiskit ${health.qiskit ?? "?"}`
      : health.status === "down"
        ? "API unreachable"
        : "Checking API…";

  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-6 px-4">
      <h1 className="text-3xl font-semibold tracking-tight">QAOA Orbital Optimizer</h1>
      <p className="text-muted-foreground">
        Quantum vs classical benchmarks for spacecraft collision-avoidance and docking scheduling.
      </p>
      <div className="flex items-center gap-3 rounded-lg border p-4">
        <span aria-hidden className={cn("size-2.5 rounded-full", STATUS_DOT[health.status])} />
        <span className="flex-1 text-sm">{label}</span>
        <Button variant="outline" size="sm" onClick={recheck}>
          <RefreshCw /> Recheck
        </Button>
      </div>
    </main>
  );
}
