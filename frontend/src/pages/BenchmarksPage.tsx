/** /benchmarks — experiment list + YAML config editor (F-11). */
import { Play } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";

import { useBenchmarks, useCreateBenchmark } from "@/api/hooks";
import type { BenchmarkStatus } from "@/api/types";
import { PageHeader, Pager, StatusBadge } from "@/components/common";
import { EmptyState, errorMessage, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/form";
import { Alert, Progress, Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { ConfigEditor } from "@/features/benchmarks/ConfigEditor";
import { EXAMPLE_CONFIG, summarizeConfig } from "@/features/benchmarks/transforms";
import { fmtDuration, fmtRelative, parseDate } from "@/lib/format";
import { useNow } from "@/lib/useNow";

const DRAFT_KEY = "qaoa-benchmark-draft";

function loadDraft(): string {
  try {
    return window.localStorage.getItem(DRAFT_KEY) ?? EXAMPLE_CONFIG;
  } catch {
    return EXAMPLE_CONFIG;
  }
}

export default function BenchmarksPage() {
  const navigate = useNavigate();
  const [status, setStatus] = useState<BenchmarkStatus | "">("");
  const [offset, setOffset] = useState(0);
  const benchmarks = useBenchmarks({ status: status || undefined, offset, limit: 20 });
  const create = useCreateBenchmark();
  const [yaml, setYaml] = useState(loadDraft);
  const [workers, setWorkers] = useState("");
  const summary = summarizeConfig(yaml);
  const now = useNow(5000);

  const updateYaml = (v: string) => {
    setYaml(v);
    try {
      window.localStorage.setItem(DRAFT_KEY, v);
    } catch {
      // storage unavailable: keep the draft in memory only
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    create.mutate(
      { config_yaml: yaml, workers: workers ? Number(workers) : null },
      { onSuccess: (b) => navigate(`/benchmarks/${b.id}`) },
    );
  };

  return (
    <>
      <PageHeader title="Benchmarks" description="Experiments: instances × solver variants × seeds, with resumable results and bootstrap confidence intervals." />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
        <Card>
          <CardHeader>
            <CardTitle>Experiments</CardTitle>
            <Select aria-label="Status" className="w-40" value={status} onChange={(e) => { setStatus(e.target.value as BenchmarkStatus | ""); setOffset(0); }}>
              <option value="">Any status</option>
              {["queued", "running", "completed", "failed", "cancelled"].map((s) => (
                <option key={s}>{s}</option>
              ))}
            </Select>
          </CardHeader>
          <CardContent>
            <QueryState query={benchmarks} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No experiments yet" description="Edit the example config and press Start." />}>
              {(d) => (
                <>
                  <Table>
                    <THead>
                      <Tr>
                        <Th>Name</Th>
                        <Th>Status</Th>
                        <Th className="w-40">Progress</Th>
                        <Th>Duration</Th>
                        <Th>Created</Th>
                      </Tr>
                    </THead>
                    <TBody>
                      {d.items.map((b) => (
                        <Tr key={b.id}>
                          <Td>
                            <Link to={`/benchmarks/${b.id}`} className="font-medium hover:underline">
                              {b.name}
                            </Link>
                            <p className="text-muted-foreground font-mono text-xs">{b.config_hash}</p>
                          </Td>
                          <Td>
                            <StatusBadge status={b.status} />
                          </Td>
                          <Td>
                            <div className="flex items-center gap-2">
                              <Progress value={b.progress ?? 0} className="h-1.5" />
                              <span className="text-muted-foreground text-xs tabular-nums">
                                {b.n_completed}/{b.n_tasks ?? "?"}
                              </span>
                            </div>
                            {b.n_failed ? <p className="text-destructive text-xs">{b.n_failed} failed</p> : null}
                          </Td>
                          <Td className="text-xs tabular-nums">
                            {b.started_at ? fmtDuration(((b.finished_at ? parseDate(b.finished_at).getTime() : now) - parseDate(b.started_at).getTime()) / 1000) : "—"}
                          </Td>
                          <Td className="text-muted-foreground text-xs">{fmtRelative(b.created_at)}</Td>
                        </Tr>
                      ))}
                    </TBody>
                  </Table>
                  <Pager offset={d.offset} limit={d.limit} total={d.total} onChange={setOffset} />
                </>
              )}
            </QueryState>
          </CardContent>
        </Card>

        <Card>
          <CardHeader>
            <div>
              <CardTitle>New experiment</CardTitle>
              <CardDescription>
                Same format as <code>configs/experiments/*.yaml</code>. Re-submitting an identical config resumes its results.
              </CardDescription>
            </div>
          </CardHeader>
          <CardContent>
            <form onSubmit={submit} className="flex flex-col gap-4">
              <ConfigEditor value={yaml} onChange={updateYaml} />
              <div className="flex flex-wrap items-end gap-3">
                <Field label="Workers" htmlFor="workers" hint="override options.workers (0 = in-process)" className="w-48">
                  <Input id="workers" type="number" min={0} max={64} value={workers} onChange={(e) => setWorkers(e.target.value)} placeholder="from config" />
                </Field>
                <Button type="submit" className="ml-auto" disabled={!summary.ok || create.isPending}>
                  <Play /> {create.isPending ? "Starting…" : "Start experiment"}
                </Button>
              </div>
              {create.isError ? <Alert variant="destructive">{errorMessage(create.error)}</Alert> : null}
            </form>
          </CardContent>
        </Card>
      </div>
    </>
  );
}
