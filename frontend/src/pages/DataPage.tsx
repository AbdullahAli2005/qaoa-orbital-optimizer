/** /data: snapshots, fetch dialog, catalog object browser (F-04). */
import { CloudDownload, Search } from "lucide-react";
import { useEffect, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";

import { useFetchSnapshot, useObjects, useSnapshot, useSnapshots, type ObjectFilters } from "@/api/hooks";
import type { FetchSnapshotRequest, Snapshot } from "@/api/types";
import { CsvButton, KeyValue, Mono, PageHeader, Pager, StatusBadge } from "@/components/common";
import { EmptyState, errorMessage, QueryState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/form";
import { Alert, Badge, Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { Dialog, DialogContent, DialogTrigger } from "@/components/ui/overlay";
import { fmtDate, fmtNum } from "@/lib/format";

const SOURCES = ["celestrak", "spacetrack", "horizons", "donki"] as const;

export function FetchDialog({ onFetched }: { onFetched?: (s: Snapshot) => void }) {
  const fetchSnap = useFetchSnapshot();
  const [open, setOpen] = useState(false);
  const [source, setSource] = useState<(typeof SOURCES)[number]>("celestrak");
  const [group, setGroup] = useState("stations");
  const [ids, setIds] = useState("");
  const [format, setFormat] = useState<"json" | "tle">("json");
  const [objectType, setObjectType] = useState<"" | "PAYLOAD" | "ROCKET BODY" | "DEBRIS" | "UNKNOWN">("");
  const [target, setTarget] = useState("iss");
  const [start, setStart] = useState("");
  const [stop, setStop] = useState("");
  const [step, setStep] = useState("10m");
  const [event, setEvent] = useState<FetchSnapshotRequest["event"]>("GST");
  const [result, setResult] = useState<string | null>(null);

  const noradIds = ids
    .split(/[\s,]+/)
    .map((s) => s.trim())
    .filter(Boolean)
    .map(Number)
    .filter(Number.isInteger);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const body: FetchSnapshotRequest = { source, format };
    if (source === "celestrak") {
      if (noradIds.length) body.norad_ids = noradIds;
      else body.group = group;
    } else if (source === "spacetrack") {
      if (noradIds.length) body.norad_ids = noradIds;
      if (objectType) body.object_type = objectType;
    } else if (source === "horizons") {
      Object.assign(body, { target, start: start ? new Date(start).toISOString() : null, stop: stop ? new Date(stop).toISOString() : null, step });
    } else {
      Object.assign(body, { event, start_date: start.slice(0, 10) || null, end_date: stop.slice(0, 10) || null });
    }
    setResult(null);
    fetchSnap.mutate(body, {
      onSuccess: (r) => {
        setResult(`${r.status}: ${r.snapshot.id}${r.error ? ` (${r.error})` : ""}`);
        onFetched?.(r.snapshot);
      },
    });
  };

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button>
          <CloudDownload /> Fetch data
        </Button>
      </DialogTrigger>
      <DialogContent title="Fetch a snapshot" description="Downloads into an immutable, dated snapshot. Same source + group + day is cached. Needs network on the server.">
        <form onSubmit={submit} className="flex flex-col gap-4">
          <Field label="Source" htmlFor="src">
            <Select id="src" value={source} onChange={(e) => setSource(e.target.value as typeof source)}>
              <option value="celestrak">CelesTrak (GP elements)</option>
              <option value="spacetrack">Space-Track (needs credentials)</option>
              <option value="horizons">JPL Horizons (state vectors)</option>
              <option value="donki">NASA DONKI (space weather)</option>
            </Select>
          </Field>
          {source === "celestrak" || source === "spacetrack" ? (
            <>
              {source === "celestrak" ? (
                <Field label="Group" htmlFor="grp" hint="e.g. stations, visual, starlink, cosmos-1408-debris">
                  <Input id="grp" value={group} onChange={(e) => setGroup(e.target.value)} disabled={noradIds.length > 0} />
                </Field>
              ) : (
                <Field label="Object type" htmlFor="otype">
                  <Select id="otype" value={objectType} onChange={(e) => setObjectType(e.target.value as typeof objectType)}>
                    <option value="">(any)</option>
                    <option>PAYLOAD</option>
                    <option>ROCKET BODY</option>
                    <option>DEBRIS</option>
                    <option>UNKNOWN</option>
                  </Select>
                </Field>
              )}
              <Field label="NORAD ids (optional)" htmlFor="ids" hint="comma or space separated, up to 200; overrides the group">
                <Input id="ids" value={ids} onChange={(e) => setIds(e.target.value)} placeholder="25544, 48274" />
              </Field>
              <Field label="Format" htmlFor="fmt">
                <Select id="fmt" value={format} onChange={(e) => setFormat(e.target.value as typeof format)}>
                  <option value="json">OMM JSON (recommended)</option>
                  <option value="tle">TLE</option>
                </Select>
              </Field>
            </>
          ) : null}
          {source === "horizons" ? (
            <Field label="Target" htmlFor="tgt">
              <Input id="tgt" value={target} onChange={(e) => setTarget(e.target.value)} />
            </Field>
          ) : null}
          {source === "donki" ? (
            <Field label="Event type" htmlFor="ev">
              <Select id="ev" value={event} onChange={(e) => setEvent(e.target.value as typeof event)}>
                {["GST", "FLR", "CME", "SEP", "IPS", "MPC", "RBE", "HSS"].map((v) => (
                  <option key={v}>{v}</option>
                ))}
              </Select>
            </Field>
          ) : null}
          {source === "horizons" || source === "donki" ? (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Start" htmlFor="start">
                <Input id="start" type={source === "donki" ? "date" : "datetime-local"} value={start} onChange={(e) => setStart(e.target.value)} required />
              </Field>
              <Field label="Stop" htmlFor="stop">
                <Input id="stop" type={source === "donki" ? "date" : "datetime-local"} value={stop} onChange={(e) => setStop(e.target.value)} required />
              </Field>
              {source === "horizons" ? (
                <Field label="Step" htmlFor="step" hint="e.g. 10m, 1h">
                  <Input id="step" value={step} onChange={(e) => setStep(e.target.value)} />
                </Field>
              ) : null}
            </div>
          ) : null}
          {fetchSnap.isError ? <Alert variant="destructive">{errorMessage(fetchSnap.error)}</Alert> : null}
          {result ? <Alert>{result}</Alert> : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="outline" onClick={() => setOpen(false)}>
              Close
            </Button>
            <Button type="submit" disabled={fetchSnap.isPending}>
              {fetchSnap.isPending ? "Fetching…" : "Fetch"}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}

function ObjectBrowser({ snapshotId }: { snapshotId: string }) {
  const [filters, setFilters] = useState<ObjectFilters>({ limit: 50, offset: 0 });
  const [name, setName] = useState("");
  const objects = useObjects(snapshotId, filters);

  useEffect(() => {
    const t = setTimeout(() => setFilters((f) => (f.name === (name || undefined) ? f : { ...f, name: name || undefined, offset: 0 })), 300);
    return () => clearTimeout(t);
  }, [name]);

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-end gap-3">
        <Field label="Name" htmlFor="obj-name" className="w-56">
          <div className="relative">
            <Search className="text-muted-foreground absolute top-2.5 left-2.5 size-4" />
            <Input id="obj-name" className="pl-8" value={name} onChange={(e) => setName(e.target.value)} placeholder="ISS, STARLINK…" />
          </div>
        </Field>
        <Field label="Type" htmlFor="obj-type" className="w-40">
          <Select id="obj-type" value={filters.object_type ?? ""} onChange={(e) => setFilters((f) => ({ ...f, object_type: (e.target.value || undefined) as ObjectFilters["object_type"], offset: 0 }))}>
            <option value="">All</option>
            <option value="payload">Payload</option>
            <option value="rocket_body">Rocket body</option>
            <option value="debris">Debris</option>
            <option value="unknown">Unknown</option>
          </Select>
        </Field>
        <Field label="Regime" htmlFor="obj-regime" className="w-32">
          <Select id="obj-regime" value={filters.regime ?? ""} onChange={(e) => setFilters((f) => ({ ...f, regime: (e.target.value || undefined) as ObjectFilters["regime"], offset: 0 }))}>
            <option value="">All</option>
            <option value="leo">LEO</option>
            <option value="meo">MEO</option>
            <option value="geo">GEO</option>
            <option value="heo">HEO</option>
          </Select>
        </Field>
        <div className="ml-auto">
          <CsvButton rows={(objects.data?.items ?? []) as unknown as Record<string, unknown>[]} filename={`${snapshotId}-objects`} label="CSV (page)" />
        </div>
      </div>
      <QueryState query={objects} isEmpty={(d) => d.items.length === 0} empty={<EmptyState title="No matching objects" />}>
        {(d) => (
          <>
            <Table>
              <THead>
                <Tr>
                  <Th>NORAD</Th>
                  <Th>Name</Th>
                  <Th>Type</Th>
                  <Th>Regime</Th>
                  <Th className="text-right">Perigee km</Th>
                  <Th className="text-right">Apogee km</Th>
                  <Th className="text-right">Incl °</Th>
                  <Th className="text-right">Period min</Th>
                  <Th>Epoch</Th>
                </Tr>
              </THead>
              <TBody>
                {d.items.map((o) => (
                  <Tr key={o.norad_id}>
                    <Td className="font-mono text-xs">{o.norad_id}</Td>
                    <Td className="max-w-56 truncate">{o.name}</Td>
                    <Td>{o.object_type}</Td>
                    <Td className="uppercase">{o.regime}</Td>
                    <Td className="text-right tabular-nums">{fmtNum(o.perigee_alt_km, 0)}</Td>
                    <Td className="text-right tabular-nums">{fmtNum(o.apogee_alt_km, 0)}</Td>
                    <Td className="text-right tabular-nums">{fmtNum(o.inclination_deg, 2)}</Td>
                    <Td className="text-right tabular-nums">{fmtNum(o.period_min, 1)}</Td>
                    <Td className="text-muted-foreground text-xs">{fmtDate(o.epoch)}</Td>
                  </Tr>
                ))}
              </TBody>
            </Table>
            <Pager offset={d.offset} limit={d.limit} total={d.total} onChange={(offset) => setFilters((f) => ({ ...f, offset }))} />
          </>
        )}
      </QueryState>
    </div>
  );
}

function SnapshotDetailCard({ id }: { id: string }) {
  const snap = useSnapshot(id);
  const isElements = snap.data ? snap.data.format === "tle" || snap.data.format === "omm_json" : false;
  return (
    <Card>
      <CardHeader>
        <div>
          <CardTitle className="font-mono text-sm">{id}</CardTitle>
          <CardDescription>Provenance and contents</CardDescription>
        </div>
      </CardHeader>
      <CardContent className="flex flex-col gap-6">
        <QueryState query={snap}>
          {(s) => (
            <>
              <div className="grid gap-6 md:grid-cols-2">
                <KeyValue
                  items={[
                    ["Source", s.source],
                    ["Group", s.group],
                    ["Date", s.date],
                    ["Fetched", fmtDate(s.fetched_at)],
                    ["Format", s.format],
                    ["Objects", s.n_objects ?? "—"],
                    ["SHA-256", <Mono key="sha">{s.sha256.slice(0, 16)}…</Mono>],
                  ]}
                />
                {s.object_types ? (
                  <div className="flex flex-wrap content-start gap-2">
                    {Object.entries(s.object_types).map(([k, v]) => (
                      <Badge key={k} variant="outline">
                        {k}: {v}
                      </Badge>
                    ))}
                  </div>
                ) : null}
              </div>
              {isElements ? <ObjectBrowser snapshotId={id} /> : <p className="text-muted-foreground text-sm">This snapshot holds {s.format} data (no element sets to browse).</p>}
            </>
          )}
        </QueryState>
      </CardContent>
    </Card>
  );
}

export default function DataPage() {
  const [params, setParams] = useSearchParams();
  const [source, setSource] = useState("");
  const snapshots = useSnapshots(source ? { source } : {});
  const selected = params.get("snapshot") ?? snapshots.data?.[0]?.id ?? null;
  const select = (id: string) => setParams({ snapshot: id }, { replace: true });

  return (
    <>
      <PageHeader title="Data" description="Immutable dated snapshots of orbital elements, ephemerides and space weather." actions={<FetchDialog onFetched={(s) => select(s.id)} />} />
      <Card className="mb-6">
        <CardHeader>
          <CardTitle>Snapshots</CardTitle>
          <Select aria-label="Filter by source" className="w-44" value={source} onChange={(e) => setSource(e.target.value)}>
            <option value="">All sources</option>
            {SOURCES.map((s) => (
              <option key={s}>{s}</option>
            ))}
          </Select>
        </CardHeader>
        <CardContent>
          <QueryState
            query={snapshots}
            isEmpty={(d) => d.length === 0}
            empty={<EmptyState title="No snapshots" description="Fetch data, or run `make data-sample` on the server." />}
          >
            {(rows) => (
              <Table>
                <THead>
                  <Tr>
                    <Th>Source</Th>
                    <Th>Group</Th>
                    <Th>Date</Th>
                    <Th>Format</Th>
                    <Th className="text-right">Objects</Th>
                    <Th>Fetched</Th>
                  </Tr>
                </THead>
                <TBody>
                  {rows.map((s) => (
                    <Tr key={s.id} data-selected={s.id === selected || undefined} className="cursor-pointer" onClick={() => select(s.id)}>
                      <Td>
                        <StatusBadge status={s.source} />
                      </Td>
                      <Td className="font-medium">{s.group}</Td>
                      <Td>{s.date}</Td>
                      <Td>{s.format}</Td>
                      <Td className="text-right tabular-nums">{s.n_objects ?? "—"}</Td>
                      <Td className="text-muted-foreground text-xs">{fmtDate(s.fetched_at)}</Td>
                    </Tr>
                  ))}
                </TBody>
              </Table>
            )}
          </QueryState>
        </CardContent>
      </Card>
      {selected ? <SnapshotDetailCard id={selected} /> : null}
    </>
  );
}
