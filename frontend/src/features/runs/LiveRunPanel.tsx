/** Live status + convergence for a run, driven by the WebSocket stream (F-09). */
import { Square } from "lucide-react";
import { Link } from "react-router";

import { useCancelRun, useInstance, useRun, useTrace } from "@/api/hooks";
import { TERMINAL_RUN } from "@/api/types";
import { useJobStream } from "@/api/ws";
import { StatusBadge } from "@/components/common";
import { errorMessage, Spinner } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Alert } from "@/components/ui/misc";
import { fmtDuration, fmtNum } from "@/lib/format";

import { ConvergenceChart } from "./charts";

export function LiveRunPanel({ runId, showLink = false }: { runId: string; showLink?: boolean }) {
  const run = useRun(runId);
  const finished = run.data ? TERMINAL_RUN.has(run.data.status) : false;
  const stream = useJobStream("runs", runId, Boolean(run.data) && !finished);
  const trace = useTrace(runId, finished);
  const instance = useInstance(run.data?.instance_id);
  const cancel = useCancelRun();

  if (run.isPending) return <Spinner />;
  if (run.isError) return <Alert variant="destructive">{errorMessage(run.error)}</Alert>;
  const r = run.data;
  const status = finished ? r.status : (stream.status ?? r.status);
  const points = finished && trace.data ? trace.data.points : stream.points;
  const kind = trace.data?.kind ?? (r.solver.includes("qaoa") ? "energy" : "objective");
  const reference = kind === "energy" ? instance.data?.optimum?.ground_energy : instance.data?.optimum?.objective;
  const sense = kind === "objective" && instance.data?.kind === "max_independent_set" ? "max" : "min";
  const elapsed = points.at(-1)?.elapsed_s;

  return (
    <div className="flex flex-col gap-3" data-testid="live-run">
      <div className="flex flex-wrap items-center gap-3">
        <StatusBadge status={status} />
        <span className="text-sm">
          {r.solver} on{" "}
          <Link to={`/instances/${r.instance_id}`} className="font-mono text-xs hover:underline">
            {r.instance_id}
          </Link>
        </span>
        {!finished ? (
          <span className="text-muted-foreground text-xs">
            {stream.connected ? "streaming" : "connecting…"} · {points.length} evaluations{elapsed !== undefined ? ` · ${fmtDuration(elapsed)}` : ""}
          </span>
        ) : (
          <span className="text-muted-foreground text-xs">
            objective {fmtNum(r.objective)} · ratio {fmtNum(r.approx_ratio)} · {fmtDuration(r.wall_time_s)}
          </span>
        )}
        <div className="ml-auto flex gap-2">
          {!finished ? (
            <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate(runId)}>
              <Square /> Cancel
            </Button>
          ) : null}
          {showLink ? (
            <Button asChild size="sm">
              <Link to={`/runs/${runId}`}>Open result</Link>
            </Button>
          ) : null}
        </div>
      </div>
      {cancel.isError ? <Alert variant="destructive">{errorMessage(cancel.error)}</Alert> : null}
      {r.error ? <Alert variant="destructive">{r.error}</Alert> : null}
      {points.length > 0 ? (
        <ConvergenceChart points={points} kind={kind} reference={reference} referenceLabel={kind === "energy" ? "ground energy" : "optimum"} live={!finished} sense={sense} filename={`${runId}-convergence`} />
      ) : (
        <p className="text-muted-foreground py-6 text-center text-sm">
          {finished ? "This solver records no optimizer trace." : status === "queued" ? "Waiting for a worker…" : "Waiting for the first evaluation…"}
        </p>
      )}
    </div>
  );
}
