/** /orbits — 3D scene with conjunction highlights, solution overlay and time scrubber (F-14). */
import { Camera, Pause, Play, Radar } from "lucide-react";
import { lazy, Suspense, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";

import { useConjunctions, useInstance, useInstances, useObjects, usePropagate, useRuns, useSnapshots } from "@/api/hooks";
import type { ConjunctionEvent, ConjunctionRequest } from "@/api/types";
import { CsvButton, PageHeader, Stat } from "@/components/common";
import { EmptyState, ErrorState, LoadingBlock, Spinner } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Field, Input, Select } from "@/components/ui/form";
import { Badge, Table, TBody, Td, Th, THead, Tr } from "@/components/ui/misc";
import { distanceKm, toSats, type TrackedObject } from "@/features/orbits3d/propagation";
import { exportCanvasPng } from "@/lib/export";
import { fmtNum, fmtUtc, parseDate } from "@/lib/format";
import { bitOf, parseGraph } from "@/lib/graph";

const OrbitScene = lazy(() => import("@/features/orbits3d/OrbitScene").then((m) => ({ default: m.OrbitScene })));
const SceneLegend = lazy(() => import("@/features/orbits3d/OrbitScene").then((m) => ({ default: m.SceneLegend })));

const MAX_OBJECTS = 200;
const SPEEDS = [10, 60, 300, 1200];

const RISK_VARIANT = { high: "danger", medium: "warning", low: "secondary" } as const;

export default function OrbitsPage() {
  const [params, setParams] = useSearchParams();
  const snapshots = useSnapshots();
  const elementSnaps = useMemo(() => (snapshots.data ?? []).filter((s) => s.format === "tle" || s.format === "omm_json"), [snapshots.data]);
  const snapshotId = params.get("snapshot") ?? elementSnaps[0]?.id ?? "";

  // ---------------------------------------------------------------- screening
  const [hours, setHours] = useState("6");
  const [threshold, setThreshold] = useState("10");
  const [request, setRequest] = useState<ConjunctionRequest | null>(null);
  const conj = useConjunctions(request);
  const events = useMemo(
    () => [...((conj.data?.events ?? []) as unknown as ConjunctionEvent[])].sort((a, b) => b.risk_score - a.risk_score || a.miss_distance_km - b.miss_distance_km),
    [conj.data],
  );
  const screen = (e?: FormEvent) => {
    e?.preventDefault();
    if (snapshotId) setRequest({ snapshot_id: snapshotId, hours: Number(hours), threshold_km: Number(threshold), step_s: 30, max_objects: 2000 });
  };
  // Screen automatically once a snapshot is known.
  useEffect(() => {
    if (snapshotId && request?.snapshot_id !== snapshotId) {
      setRequest({ snapshot_id: snapshotId, hours: Number(hours), threshold_km: Number(threshold), step_s: 30, max_objects: 2000 });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only re-screen when the snapshot changes
  }, [snapshotId]);

  // ---------------------------------------------------------------- solution overlay (P1 runs)
  const p1Instances = useInstances({ source: "real", limit: 200 });
  const overlayInstances = (p1Instances.data?.items ?? []).filter((i) => i.snapshot_id === snapshotId);
  const overlayInstanceId = params.get("instance") ?? "";
  const overlayInstance = useInstance(overlayInstanceId || undefined);
  const overlayRuns = useRuns({ instance_id: overlayInstanceId || undefined, status: "succeeded", limit: 100 }, { enabled: Boolean(overlayInstanceId) });
  const runId = params.get("run") ?? "";
  const run = overlayRuns.data?.items.find((r) => r.id === runId);
  const bitstring = run?.bitstring ?? (runId === "optimum" ? overlayInstance.data?.optimum?.bitstring : null);
  const maneuverIds = useMemo(() => {
    const ids = new Set<number>();
    if (!overlayInstance.data || !bitstring) return ids;
    for (const node of parseGraph(overlayInstance.data.graph).nodes) {
      if (bitOf(bitstring, node.id) === 1 && typeof node.norad_id === "number") ids.add(node.norad_id);
    }
    return ids;
  }, [overlayInstance.data, bitstring]);

  // ---------------------------------------------------------------- objects to draw
  const background = useObjects(snapshotId || undefined, { limit: MAX_OBJECTS, offset: 0 });
  const conjunctionIds = useMemo(() => new Set(events.flatMap((e) => [e.primary_norad, e.secondary_norad])), [events]);
  const noradIds = useMemo(() => {
    const ids = new Set<number>([...maneuverIds, ...conjunctionIds]);
    for (const o of background.data?.items ?? []) {
      if (ids.size >= MAX_OBJECTS) break;
      ids.add(o.norad_id);
    }
    return [...ids].slice(0, MAX_OBJECTS).sort((a, b) => a - b);
  }, [maneuverIds, conjunctionIds, background.data]);
  const tles = usePropagate(snapshotId && noradIds.length ? { snapshot_id: snapshotId, norad_ids: noradIds, hours: 0.01, step_s: 3600, frame: "teme" } : null);
  const sats = useMemo(() => toSats((tles.data?.objects ?? []) as TrackedObject[]), [tles.data]);

  // ---------------------------------------------------------------- time
  const cfg = conj.data?.config as { start?: string; duration_hours?: number } | undefined;
  const windowStart = useMemo(() => (cfg?.start ? parseDate(cfg.start) : tles.data?.times[0] ? parseDate(tles.data.times[0]) : new Date()), [cfg?.start, tles.data]);
  const windowS = (cfg?.duration_hours ?? Number(hours)) * 3600;
  const [offset, setOffset] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [speed, setSpeed] = useState(60);
  const [selected, setSelected] = useState<ConjunctionEvent | null>(null);
  const time = useMemo(() => new Date(windowStart.getTime() + offset * 1000), [windowStart, offset]);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    if (!playing) return;
    let last = performance.now();
    let raf = requestAnimationFrame(function step(now) {
      const dt = (now - last) / 1000;
      last = now;
      setOffset((o) => (o + dt * speed) % Math.max(1, windowS));
      raf = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(raf);
  }, [playing, speed, windowS]);

  const selectEvent = (e: ConjunctionEvent) => {
    setSelected(e);
    setPlaying(false);
    setOffset(Math.max(0, Math.min(windowS, (parseDate(e.tca).getTime() - windowStart.getTime()) / 1000)));
  };
  const pair: [number, number] | null = selected ? [selected.primary_norad, selected.secondary_norad] : null;
  const pairDistance = useMemo(() => {
    if (!selected) return null;
    const a = sats.find((s) => s.norad_id === selected.primary_norad);
    const b = sats.find((s) => s.norad_id === selected.secondary_norad);
    return a && b ? distanceKm(a, b, time) : null;
  }, [selected, sats, time]);

  const set = (k: string, v: string) => {
    const next = new URLSearchParams(params);
    if (v) next.set(k, v);
    else next.delete(k);
    if (k === "snapshot") {
      next.delete("instance");
      next.delete("run");
      setSelected(null);
      setOffset(0);
    }
    if (k === "instance") next.delete("run");
    setParams(next, { replace: true });
  };

  if (snapshots.isPending) return <LoadingBlock />;
  if (snapshots.isError) return <ErrorState error={snapshots.error} />;
  if (elementSnaps.length === 0) return <EmptyState title="No element-set snapshots" description="Fetch a CelesTrak group on the Data page first." />;

  return (
    <>
      <PageHeader title="Orbits" description="In-browser SGP4 (satellite.js) from the snapshot's element sets; conjunctions screened by the backend." />
      <div className="grid gap-6 xl:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-4">
          <Card>
            <CardContent className="flex flex-col gap-3">
              <Suspense fallback={<div className="h-[520px]"><Spinner label="Loading 3D engine…" /></div>}>
                <OrbitScene sats={sats} time={time} conjunctionIds={conjunctionIds} maneuverIds={maneuverIds} selectedPair={pair} onCanvas={(c) => (canvasRef.current = c)} />
              </Suspense>
              <div className="flex flex-wrap items-center gap-3">
                <Button size="icon" variant="outline" aria-label={playing ? "Pause" : "Play"} onClick={() => setPlaying((p) => !p)}>
                  {playing ? <Pause /> : <Play />}
                </Button>
                <Select aria-label="Playback speed" className="w-24" value={speed} onChange={(e) => setSpeed(Number(e.target.value))}>
                  {SPEEDS.map((s) => (
                    <option key={s} value={s}>
                      ×{s}
                    </option>
                  ))}
                </Select>
                <input
                  type="range"
                  aria-label="Time"
                  className="accent-primary min-w-40 flex-1"
                  min={0}
                  max={Math.max(1, windowS)}
                  step={10}
                  value={offset}
                  onChange={(e) => {
                    setPlaying(false);
                    setOffset(Number(e.target.value));
                  }}
                />
                <span className="font-mono text-xs tabular-nums" data-testid="scene-time">
                  {fmtUtc(time)}
                </span>
                <Button size="sm" variant="ghost" onClick={() => canvasRef.current && exportCanvasPng(canvasRef.current, `orbits-${snapshotId}`)}>
                  <Camera /> PNG
                </Button>
              </div>
              <Suspense fallback={null}>
                <SceneLegend />
              </Suspense>
              {tles.isError ? <ErrorState error={tles.error} /> : null}
              {tles.isFetching ? <Spinner label="Loading element sets…" /> : null}
            </CardContent>
          </Card>

          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Stat label="Objects drawn" value={sats.length} hint={`of ${background.data?.total ?? "?"} in snapshot`} />
            <Stat label="Conjunctions" value={conj.isFetching ? "…" : events.length} hint={`< ${threshold} km in ${hours} h`} />
            <Stat label="High-risk events" value={events.filter((e) => e.risk_level === "high").length} />
            <Stat label="Selected pair distance" value={pairDistance !== null ? `${fmtNum(pairDistance, 2)} km` : "—"} hint={selected ? `TCA miss ${fmtNum(selected.miss_distance_km, 2)} km` : "select an event"} />
          </div>
        </div>

        <div className="flex flex-col gap-4">
          <Card>
            <CardHeader>
              <CardTitle>Scene</CardTitle>
            </CardHeader>
            <CardContent>
              <form onSubmit={screen} className="flex flex-col gap-3">
                <Field label="Snapshot" htmlFor="orb-snap">
                  <Select id="orb-snap" value={snapshotId} onChange={(e) => set("snapshot", e.target.value)}>
                    {elementSnaps.map((s) => (
                      <option key={s.id} value={s.id}>
                        {s.group} · {s.date} ({s.n_objects ?? "?"})
                      </option>
                    ))}
                  </Select>
                </Field>
                <div className="grid grid-cols-2 gap-3">
                  <Field label="Window (h)" htmlFor="orb-h">
                    <Input id="orb-h" type="number" min={0.5} max={168} step="any" value={hours} onChange={(e) => setHours(e.target.value)} />
                  </Field>
                  <Field label="Threshold (km)" htmlFor="orb-km">
                    <Input id="orb-km" type="number" min={0.1} max={200} step="any" value={threshold} onChange={(e) => setThreshold(e.target.value)} />
                  </Field>
                </div>
                <Button type="submit" variant="outline" disabled={conj.isFetching}>
                  <Radar /> {conj.isFetching ? "Screening…" : "Screen conjunctions"}
                </Button>
                <Field label="Overlay a P1 solution" htmlFor="orb-inst" hint={overlayInstances.length ? "Maneuvering satellites turn green" : "No P1 instances from this snapshot yet"}>
                  <Select id="orb-inst" value={overlayInstanceId} onChange={(e) => set("instance", e.target.value)} disabled={!overlayInstances.length}>
                    <option value="">(none)</option>
                    {overlayInstances.map((i) => (
                      <option key={i.id} value={i.id}>
                        {i.name}
                      </option>
                    ))}
                  </Select>
                </Field>
                {overlayInstanceId ? (
                  <Select aria-label="Solution" value={runId} onChange={(e) => set("run", e.target.value)}>
                    <option value="">(choose a solution)</option>
                    {overlayInstance.data?.optimum?.bitstring ? <option value="optimum">Exact optimum</option> : null}
                    {overlayRuns.data?.items.map((r) => (
                      <option key={r.id} value={r.id}>
                        {r.solver} · ratio {fmtNum(r.approx_ratio)}
                      </option>
                    ))}
                  </Select>
                ) : null}
                {maneuverIds.size ? <p className="text-xs text-emerald-600 dark:text-emerald-400">{maneuverIds.size} satellites maneuver in this solution</p> : null}
              </form>
            </CardContent>
          </Card>

          <Card className="min-h-0">
            <CardHeader>
              <div>
                <CardTitle>Conjunction events</CardTitle>
                <CardDescription>Click an event to jump to its TCA.</CardDescription>
              </div>
              <CsvButton rows={events as unknown as Record<string, unknown>[]} filename={`conjunctions-${snapshotId}`} />
            </CardHeader>
            <CardContent>
              {conj.isError ? <ErrorState error={conj.error} onRetry={() => void conj.refetch()} /> : null}
              {conj.isFetching ? <LoadingBlock rows={4} /> : events.length === 0 && conj.data ? (
                <EmptyState title="No close approaches" description="Increase the window or the threshold." />
              ) : (
                <div className="max-h-[28rem] overflow-y-auto">
                  <Table>
                    <THead>
                      <Tr>
                        <Th>Pair</Th>
                        <Th className="text-right">Miss km</Th>
                        <Th>Risk</Th>
                      </Tr>
                    </THead>
                    <TBody>
                      {events.slice(0, 300).map((e, i) => (
                        <Tr key={`${e.primary_norad}-${e.secondary_norad}-${e.tca}-${i}`} className="cursor-pointer" data-selected={selected === e || undefined} onClick={() => selectEvent(e)}>
                          <Td className="max-w-48">
                            <p className="truncate text-xs font-medium">{e.primary_name}</p>
                            <p className="text-muted-foreground truncate text-xs">{e.secondary_name}</p>
                            <p className="text-muted-foreground font-mono text-[10px]">{fmtUtc(e.tca)}</p>
                          </Td>
                          <Td className="text-right tabular-nums">{fmtNum(e.miss_distance_km, 2)}</Td>
                          <Td>
                            <Badge variant={RISK_VARIANT[e.risk_level] ?? "secondary"}>{e.risk_level}</Badge>
                          </Td>
                        </Tr>
                      ))}
                    </TBody>
                  </Table>
                </div>
              )}
            </CardContent>
          </Card>
        </div>
      </div>
    </>
  );
}
