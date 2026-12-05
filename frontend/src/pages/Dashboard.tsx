import { BarChart3, Boxes, Database, Play } from "lucide-react";
import { Link } from "react-router";

import { useBenchmarks, useHealth, useInstances, useRuns, useSnapshots } from "@/api/hooks";
import { PageHeader, Stat, StatusBadge } from "@/components/common";
import { EmptyState, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Progress } from "@/components/ui/misc";
import { RunsTable } from "@/features/runs/RunsTable";
import { fmtRelative } from "@/lib/format";

export default function Dashboard() {
  const health = useHealth();
  const snapshots = useSnapshots();
  const instances = useInstances({ limit: 1 });
  const runs = useRuns({ limit: 8 });
  const succeeded = useRuns({ status: "succeeded", limit: 1 });
  const benchmarks = useBenchmarks({ limit: 5 });

  return (
    <>
      <PageHeader
        title="Dashboard"
        description="Real orbital data → scheduling problems → QAOA vs classical solvers."
        actions={
          <>
            <Button asChild variant="outline">
              <Link to="/instances">
                <Boxes /> New instance
              </Link>
            </Button>
            <Button asChild>
              <Link to="/run">
                <Play /> New run
              </Link>
            </Button>
          </>
        }
      />

      <div className="grid grid-cols-2 gap-3 lg:grid-cols-5">
        <Stat label="API" value={health.isError ? "offline" : (health.data?.status ?? "…")} hint={health.data ? `executor: ${health.data.job_executor}` : undefined} />
        <Stat label="Snapshots" value={snapshots.data?.length ?? "…"} hint={snapshots.data?.[0] ? `latest ${snapshots.data[0].date}` : undefined} />
        <Stat label="Instances" value={instances.data?.total ?? "…"} />
        <Stat label="Runs" value={runs.data?.total ?? "…"} hint={succeeded.data ? `${succeeded.data.total} succeeded` : undefined} />
        <Stat label="Active jobs" value={health.data ? health.data.active_runs + health.data.active_benchmarks : "…"} hint={health.data ? `${health.data.active_runs} runs · ${health.data.active_benchmarks} benchmarks` : undefined} />
      </div>

      <div className="mt-6 grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader>
            <CardTitle>Latest runs</CardTitle>
            <Button asChild size="sm" variant="ghost">
              <Link to="/runs">All runs</Link>
            </Button>
          </CardHeader>
          <CardContent>
            <QueryState
              query={runs}
              isEmpty={(d) => d.items.length === 0}
              empty={
                <EmptyState
                  title="No runs yet"
                  description="Create an instance, then run QAOA or a classical solver on it."
                  action={
                    <Button asChild size="sm">
                      <Link to="/run">Start a run</Link>
                    </Button>
                  }
                />
              }
            >
              {(d) => <RunsTable runs={d.items} />}
            </QueryState>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <CardTitle>Benchmarks</CardTitle>
            <Button asChild size="sm" variant="ghost">
              <Link to="/benchmarks">All</Link>
            </Button>
          </CardHeader>
          <CardContent>
            <QueryState
              query={benchmarks}
              isEmpty={(d) => d.items.length === 0}
              empty={<EmptyState title="No experiments" description="Run a YAML experiment to compare solvers with confidence intervals." />}
            >
              {(d) => (
                <ul className="flex flex-col gap-3">
                  {d.items.map((b) => (
                    <li key={b.id}>
                      <Link to={`/benchmarks/${b.id}`} className="flex items-center justify-between gap-2 hover:underline">
                        <span className="truncate font-medium">{b.name}</span>
                        <StatusBadge status={b.status} />
                      </Link>
                      <div className="mt-1 flex items-center gap-2">
                        <Progress value={b.progress ?? 0} className="h-1.5" />
                        <span className="text-muted-foreground shrink-0 text-xs tabular-nums">
                          {b.n_completed}/{b.n_tasks ?? "?"}
                        </span>
                      </div>
                      <p className="text-muted-foreground text-xs">{fmtRelative(b.created_at)}</p>
                    </li>
                  ))}
                </ul>
              )}
            </QueryState>
          </CardContent>
        </Card>
      </div>

      <div className="mt-6 grid gap-3 sm:grid-cols-3">
        {[
          { to: "/data", icon: Database, title: "Data", text: "CelesTrak / Space-Track / Horizons snapshots and catalog objects." },
          { to: "/orbits", icon: BarChart3, title: "Orbits", text: "3D scene, conjunction screening, time scrubber." },
          { to: "/compare", icon: BarChart3, title: "Quantum vs classical", text: "Side-by-side solutions on the same instance." },
        ].map(({ to, icon: Icon, title, text }) => (
          <Link key={to} to={to} className="hover:bg-accent/50 rounded-lg border p-4 transition-colors">
            <Icon className="text-primary mb-2 size-5" />
            <p className="font-medium">{title}</p>
            <p className="text-muted-foreground text-sm">{text}</p>
          </Link>
        ))}
      </div>
    </>
  );
}
