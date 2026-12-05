/** Instance creation: real P1 (snapshot) / P2 docking / synthetic / upload (F-05). */
import { useState, type FormEvent } from "react";

import { useCreateInstance, useSnapshots } from "@/api/hooks";
import type { CreateInstanceRequest, InstanceDetail } from "@/api/types";
import { errorMessage } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/form";
import { Alert } from "@/components/ui/misc";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/overlay";

type Source = "real" | "docking" | "synthetic" | "upload";

const num = (v: string): number | undefined => (v.trim() === "" ? undefined : Number(v));

export function InstanceForm({ onCreated }: { onCreated: (inst: InstanceDetail, created: boolean) => void }) {
  const create = useCreateInstance();
  const snapshots = useSnapshots();
  const elementSnapshots = (snapshots.data ?? []).filter((s) => s.format === "tle" || s.format === "omm_json");

  const [source, setSource] = useState<Source>("synthetic");
  // synthetic
  const [kind, setKind] = useState<"vertex_cover" | "max_independent_set">("vertex_cover");
  const [family, setFamily] = useState<"erdos_renyi" | "regular" | "barabasi_albert">("erdos_renyi");
  const [n, setN] = useState("10");
  const [seed, setSeed] = useState("0");
  const [weights, setWeights] = useState<"uniform_int" | "uniform" | "unit">("uniform_int");
  const [graphParam, setGraphParam] = useState("");
  // P1
  const [snapshotId, setSnapshotId] = useState("");
  const [windowHours, setWindowHours] = useState("24");
  const [screeningKm, setScreeningKm] = useState("10");
  const [targetQubits, setTargetQubits] = useState("12");
  const [extraction, setExtraction] = useState<"bfs" | "dense" | "component">("bfs");
  // P2
  const [vehicles, setVehicles] = useState("2");
  const [p2Target, setP2Target] = useState("16");
  const [p2Snapshot, setP2Snapshot] = useState("");
  const [groundContact, setGroundContact] = useState(false);
  // upload
  const [uploadText, setUploadText] = useState("");
  const [uploadError, setUploadError] = useState<string | null>(null);
  // common
  const [penalty, setPenalty] = useState("");
  const [computeOptimum, setComputeOptimum] = useState(true);

  const paramKey = family === "erdos_renyi" ? "p" : family === "regular" ? "d" : "m";
  const paramHint = family === "erdos_renyi" ? "edge probability p (default 0.3)" : family === "regular" ? "degree d (default 3)" : "attachments m (default 2)";

  const build = (): CreateInstanceRequest | null => {
    const common = { penalty_multiplier: num(penalty) ?? null, compute_optimum: computeOptimum };
    switch (source) {
      case "synthetic":
        return {
          ...common,
          spec: {
            source: "synthetic",
            kind,
            family,
            n: Number(n),
            seed: Number(seed),
            weights,
            params: graphParam.trim() ? { [paramKey]: Number(graphParam) } : {},
          },
        };
      case "real":
        return {
          ...common,
          spec: {
            source: "real",
            snapshot_id: snapshotId || elementSnapshots[0]?.id || "",
            window_hours: Number(windowHours),
            screening_km: Number(screeningKm),
            target_qubits: num(targetQubits) ?? null,
            extraction,
          },
        };
      case "docking":
        return {
          ...common,
          spec: {
            source: "docking",
            vehicles: Number(vehicles),
            target_qubits: num(p2Target) ?? null,
            snapshot_id: p2Snapshot || null,
            require_ground_contact: groundContact,
          },
        };
      case "upload":
        try {
          const doc = JSON.parse(uploadText) as Record<string, unknown>;
          setUploadError(null);
          return { ...common, spec: { source: "upload", instance: doc } };
        } catch (e) {
          setUploadError(`Invalid JSON: ${(e as Error).message}`);
          return null;
        }
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const body = build();
    if (!body) return;
    create.mutate(body, {
      onSuccess: (inst) => onCreated(inst, true),
    });
  };

  return (
    <form onSubmit={submit} className="flex flex-col gap-4" aria-label="Create instance">
      <Tabs value={source} onValueChange={(v) => setSource(v as Source)}>
        <TabsList>
          <TabsTrigger value="synthetic">Synthetic</TabsTrigger>
          <TabsTrigger value="real">P1 · real conjunctions</TabsTrigger>
          <TabsTrigger value="docking">P2 · docking</TabsTrigger>
          <TabsTrigger value="upload">Upload</TabsTrigger>
        </TabsList>

        <TabsContent value="synthetic" className="grid gap-4 sm:grid-cols-2">
          <Field label="Problem" htmlFor="kind">
            <Select id="kind" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)}>
              <option value="vertex_cover">Weighted vertex cover (P1-like)</option>
              <option value="max_independent_set">Weighted max independent set (P2-like)</option>
            </Select>
          </Field>
          <Field label="Graph family" htmlFor="family">
            <Select id="family" value={family} onChange={(e) => setFamily(e.target.value as typeof family)}>
              <option value="erdos_renyi">Erdős–Rényi</option>
              <option value="regular">Random regular</option>
              <option value="barabasi_albert">Barabási–Albert</option>
            </Select>
          </Field>
          <Field label="Nodes (qubits)" htmlFor="n" hint="2–200; QAOA simulation handles up to ~22">
            <Input id="n" type="number" min={2} max={200} value={n} onChange={(e) => setN(e.target.value)} required />
          </Field>
          <Field label="Seed" htmlFor="seed">
            <Input id="seed" type="number" min={0} value={seed} onChange={(e) => setSeed(e.target.value)} required />
          </Field>
          <Field label="Weights" htmlFor="weights">
            <Select id="weights" value={weights} onChange={(e) => setWeights(e.target.value as typeof weights)}>
              <option value="uniform_int">Integers 1–10</option>
              <option value="uniform">Uniform [1, 10)</option>
              <option value="unit">All 1</option>
            </Select>
          </Field>
          <Field label={`Graph parameter (${paramKey})`} htmlFor="gparam" hint={paramHint}>
            <Input id="gparam" type="number" step="any" value={graphParam} onChange={(e) => setGraphParam(e.target.value)} />
          </Field>
        </TabsContent>

        <TabsContent value="real" className="grid gap-4 sm:grid-cols-2">
          <Field label="Snapshot" htmlFor="snap" className="sm:col-span-2" hint="Conjunctions are screened from this element set">
            <Select id="snap" value={snapshotId} onChange={(e) => setSnapshotId(e.target.value)}>
              {elementSnapshots.length === 0 ? <option value="">No TLE/OMM snapshots — fetch one on the Data page</option> : null}
              {elementSnapshots.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.group} · {s.date} ({s.n_objects ?? "?"} objects)
                </option>
              ))}
            </Select>
          </Field>
          <Field label="Screening window (hours)" htmlFor="win">
            <Input id="win" type="number" min={1} max={336} step="any" value={windowHours} onChange={(e) => setWindowHours(e.target.value)} />
          </Field>
          <Field label="Screening distance (km)" htmlFor="km">
            <Input id="km" type="number" min={0.1} max={200} step="any" value={screeningKm} onChange={(e) => setScreeningKm(e.target.value)} />
          </Field>
          <Field label="Target qubits" htmlFor="tq" hint="Extract a subgraph of this size (blank = full conflict graph)">
            <Input id="tq" type="number" min={1} max={200} value={targetQubits} onChange={(e) => setTargetQubits(e.target.value)} />
          </Field>
          <Field label="Extraction" htmlFor="ext">
            <Select id="ext" value={extraction} onChange={(e) => setExtraction(e.target.value as typeof extraction)}>
              <option value="bfs">BFS from the riskiest event</option>
              <option value="dense">Densest region</option>
              <option value="component">Largest component</option>
            </Select>
          </Field>
        </TabsContent>

        <TabsContent value="docking" className="grid gap-4 sm:grid-cols-2">
          <Field label="Visiting vehicles" htmlFor="veh" hint="1–12 synthetic arrivals">
            <Input id="veh" type="number" min={1} max={12} value={vehicles} onChange={(e) => setVehicles(e.target.value)} />
          </Field>
          <Field label="Target qubits" htmlFor="p2tq" hint="Trim options to this size (blank = all)">
            <Input id="p2tq" type="number" min={1} max={200} value={p2Target} onChange={(e) => setP2Target(e.target.value)} />
          </Field>
          <Field label="Station lighting from snapshot" htmlFor="p2snap" className="sm:col-span-2" hint="Optional: real sunlight / ground-contact windows from the station's TLE">
            <Select id="p2snap" value={p2Snapshot} onChange={(e) => setP2Snapshot(e.target.value)}>
              <option value="">None (unconstrained slots)</option>
              {elementSnapshots.map((s) => (
                <option key={s.id} value={s.id}>
                  {s.group} · {s.date}
                </option>
              ))}
            </Select>
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <Checkbox checked={groundContact} onChange={(e) => setGroundContact(e.target.checked)} />
            Require ground-station contact at arrival
          </label>
        </TabsContent>

        <TabsContent value="upload">
          <Field label="Instance JSON" htmlFor="upload" hint="A document from `cli.py problem export` or GraphProblem.to_dict()" error={uploadError}>
            <Textarea id="upload" rows={8} value={uploadText} onChange={(e) => setUploadText(e.target.value)} placeholder='{"kind": "vertex_cover", "graph": {...}, ...}' />
          </Field>
          <Input
            type="file"
            accept="application/json,.json"
            className="mt-2"
            aria-label="Load JSON file"
            onChange={async (e) => {
              const file = e.target.files?.[0];
              if (file) setUploadText(await file.text());
            }}
          />
        </TabsContent>
      </Tabs>

      <div className="grid gap-4 border-t pt-4 sm:grid-cols-2">
        <Field label="Penalty multiplier" htmlFor="pen" hint="penalty = multiplier × max weight (default 2; below 1 may be invalid)">
          <Input id="pen" type="number" min={0.01} step="any" value={penalty} onChange={(e) => setPenalty(e.target.value)} placeholder="2" />
        </Field>
        <label className="flex items-center gap-2 self-end pb-2 text-sm">
          <Checkbox checked={computeOptimum} onChange={(e) => setComputeOptimum(e.target.checked)} />
          Compute exact optimum now (≤ 60 qubits)
        </label>
      </div>

      {create.isError ? <Alert variant="destructive">{errorMessage(create.error)}</Alert> : null}
      <div className="flex justify-end">
        <Button type="submit" disabled={create.isPending || (source === "real" && elementSnapshots.length === 0)}>
          {create.isPending ? "Creating…" : "Create instance"}
        </Button>
      </div>
    </form>
  );
}
