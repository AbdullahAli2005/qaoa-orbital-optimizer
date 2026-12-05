/** /run — pick an instance and solver, set parameters from its schema, launch (F-08). */
import { Rocket } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { Link, useSearchParams } from "react-router";

import { useCreateRun, useInstance, useInstances, useSolvers } from "@/api/hooks";
import type { SolverMeta } from "@/api/types";
import { FamilyBadge, PageHeader } from "@/components/common";
import { EmptyState, errorMessage, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/form";
import { Alert } from "@/components/ui/misc";
import { LiveRunPanel } from "@/features/runs/LiveRunPanel";
import { HIDDEN_PARAMS, ParamForm, PRIMARY_PARAMS } from "@/features/runs/ParamForm";
import { KIND_LABEL } from "@/lib/format";
import { defaultsOf, diffFromDefaults, schemaFields, validateField, getIn, type FormField, type JsonSchema } from "@/lib/jsonschema";
import { cn } from "@/lib/utils";

const FAMILY_ORDER = ["quantum", "exact", "heuristic"] as const;

/** Effective qubit limit: a `max_qubits` config value, else the solver's catalog limit. */
export function qubitLimit(solver: SolverMeta, config: Record<string, unknown>): number | null {
  const v = config.max_qubits;
  return typeof v === "number" ? v : solver.max_qubits;
}

function allErrors(fields: FormField[], value: Record<string, unknown>): string[] {
  return fields.flatMap((f) =>
    f.kind === "object" && f.fields ? allErrors(f.fields, value) : validateField(f, getIn(value, f.path)) ? [f.label] : [],
  );
}

export default function RunPage() {
  const [params, setParams] = useSearchParams();
  const instanceId = params.get("instance") ?? "";
  const solverName = params.get("solver") ?? "qaoa";
  const instances = useInstances({ limit: 200 });
  const instance = useInstance(instanceId || undefined);
  const solvers = useSolvers();
  const create = useCreateRun();
  const [seed, setSeed] = useState(0);
  const [launched, setLaunched] = useState<string[]>([]);

  const solver = solvers.data?.find((s) => s.name === solverName);
  const fields = useMemo(
    () => (solver ? schemaFields(solver.config_schema as JsonSchema).filter((f) => !HIDDEN_PARAMS.has(f.name)) : []),
    [solver],
  );
  const defaults = useMemo(() => defaultsOf(fields), [fields]);
  // Keyed by solver: picking another solver starts from its defaults.
  const [edited, setEdited] = useState<{ solver: string; config: Record<string, unknown> } | null>(null);
  const config = edited && edited.solver === solverName ? edited.config : defaults;
  const setConfig = (next: Record<string, unknown>) => setEdited({ solver: solverName, config: next });

  const setParam = (key: string, value: string) => {
    const next = new URLSearchParams(params);
    next.set(key, value);
    setParams(next, { replace: true });
  };

  const limit = solver ? qubitLimit(solver, config) : null;
  const n = instance.data?.n_qubits;
  const tooBig = limit !== null && n !== undefined && n > limit;
  const invalid = allErrors(fields, config);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (!instanceId || !solver) return;
    create.mutate(
      { instance_id: instanceId, solver: solver.name, config: diffFromDefaults(config, defaults), seed },
      { onSuccess: (run) => setLaunched((ids) => [run.id, ...ids].slice(0, 5)) },
    );
  };

  return (
    <>
      <PageHeader title="New run" description="Run one solver on one instance. Progress streams live; results are stored and comparable." />
      <form onSubmit={submit} className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="flex flex-col gap-6">
          <Card>
            <CardHeader>
              <CardTitle>1 · Instance</CardTitle>
            </CardHeader>
            <CardContent>
              <QueryState
                query={instances}
                isEmpty={(d) => d.items.length === 0}
                empty={
                  <EmptyState
                    title="No instances yet"
                    action={
                      <Button asChild size="sm">
                        <Link to="/instances">Create one</Link>
                      </Button>
                    }
                  />
                }
              >
                {(d) => (
                  <Field label="Instance" htmlFor="instance">
                    <Select id="instance" value={instanceId} onChange={(e) => setParam("instance", e.target.value)} required>
                      <option value="">Select an instance…</option>
                      {d.items.map((i) => (
                        <option key={i.id} value={i.id}>
                          {i.name} — {KIND_LABEL[i.kind] ?? i.kind}, {i.n_qubits} qubits
                        </option>
                      ))}
                    </Select>
                  </Field>
                )}
              </QueryState>
            </CardContent>
          </Card>

          <Card>
            <CardHeader>
              <CardTitle>2 · Solver</CardTitle>
            </CardHeader>
            <CardContent>
              <QueryState query={solvers}>
                {(list) => (
                  <div className="flex flex-col gap-4" role="radiogroup" aria-label="Solver">
                    {FAMILY_ORDER.map((family) => (
                      <div key={family}>
                        <p className="text-muted-foreground mb-2 text-xs font-medium uppercase">{family}</p>
                        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                          {list
                            .filter((s) => s.family === family)
                            .map((s) => {
                              const lim = s.max_qubits;
                              const over = lim !== null && n !== undefined && n > lim && s.name !== solverName;
                              return (
                                <button
                                  type="button"
                                  key={s.name}
                                  role="radio"
                                  aria-checked={s.name === solverName}
                                  disabled={!s.available}
                                  onClick={() => setParam("solver", s.name)}
                                  title={s.available ? s.description : (s.reason ?? "unavailable")}
                                  className={cn(
                                    "rounded-lg border p-3 text-left text-sm transition-colors disabled:cursor-not-allowed disabled:opacity-50",
                                    s.name === solverName ? "border-primary ring-primary/30 ring-2" : "hover:bg-accent/50",
                                  )}
                                >
                                  <span className="flex items-center justify-between gap-2">
                                    <span className="font-medium">{s.name}</span>
                                    <FamilyBadge family={s.family} />
                                  </span>
                                  <span className="text-muted-foreground mt-1 line-clamp-2 block text-xs">{s.available ? s.description : (s.reason ?? "unavailable")}</span>
                                  {over ? <span className="text-destructive mt-1 block text-xs">max {lim} qubits</span> : null}
                                </button>
                              );
                            })}
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </QueryState>
            </CardContent>
          </Card>

          {solver ? (
            <Card>
              <CardHeader>
                <div>
                  <CardTitle>3 · Parameters</CardTitle>
                  <CardDescription>Generated from the solver's config schema. Only changed values are sent.</CardDescription>
                </div>
                <Button type="button" size="sm" variant="ghost" onClick={() => setConfig(defaults)}>
                  Reset
                </Button>
              </CardHeader>
              <CardContent>
                <ParamForm key={solver.name} fields={fields} value={config} onChange={setConfig} primary={PRIMARY_PARAMS[solver.name]} />
              </CardContent>
            </Card>
          ) : null}
        </div>

        <div className="flex flex-col gap-4 lg:sticky lg:top-6 lg:self-start">
          <Card>
            <CardHeader>
              <CardTitle>Launch</CardTitle>
            </CardHeader>
            <CardContent className="flex flex-col gap-3">
              <Field label="Seed" htmlFor="seed" hint="Same seed + config = reproducible result">
                <Input id="seed" type="number" min={0} value={seed} onChange={(e) => setSeed(Number(e.target.value))} />
              </Field>
              {tooBig ? (
                <Alert variant="destructive">
                  {solver?.name} supports at most {limit} qubits; this instance has {n}.
                </Alert>
              ) : null}
              {invalid.length ? <Alert variant="destructive">Fix: {invalid.join(", ")}</Alert> : null}
              {create.isError ? <Alert variant="destructive">{errorMessage(create.error)}</Alert> : null}
              <pre className="bg-muted max-h-40 overflow-auto rounded p-2 text-xs" aria-label="Config preview">
                {JSON.stringify(diffFromDefaults(config, defaults), null, 1)}
              </pre>
              <Button type="submit" disabled={!instanceId || !solver || tooBig || invalid.length > 0 || create.isPending}>
                <Rocket /> {create.isPending ? "Starting…" : "Run"}
              </Button>
            </CardContent>
          </Card>
        </div>
      </form>

      {launched.length ? (
        <div className="mt-6 flex flex-col gap-4">
          {launched.map((id) => (
            <Card key={id}>
              <CardHeader>
                <CardTitle className="font-mono text-sm">{id}</CardTitle>
              </CardHeader>
              <CardContent>
                <LiveRunPanel runId={id} showLink />
              </CardContent>
            </Card>
          ))}
        </div>
      ) : null}
    </>
  );
}
