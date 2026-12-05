/**
 * Solver parameter form generated from the solver's JSON schema (/meta/solvers) (F-08).
 * Controlled: `value` is the full config; parents send only non-default values.
 */
import { useState } from "react";

import { Checkbox, Field, Input, Select, Textarea } from "@/components/ui/form";
import { getIn, setIn, validateField, type FormField } from "@/lib/jsonschema";
import { cn } from "@/lib/utils";

interface Props {
  fields: FormField[];
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  /** Fields shown first; the rest go under "Advanced". */
  primary?: string[];
  idPrefix?: string;
}

export function ParamForm({ fields, value, onChange, primary, idPrefix = "cfg" }: Props) {
  const [showAdvanced, setShowAdvanced] = useState(false);
  const main = primary ? fields.filter((f) => primary.includes(f.name)) : fields;
  const advanced = primary ? fields.filter((f) => !primary.includes(f.name)) : [];
  const set = (path: string[], v: unknown) => onChange(setIn(value, path, v));

  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        {main.map((f) => (
          <FieldControl key={f.name} field={f} value={value} set={set} idPrefix={idPrefix} />
        ))}
      </div>
      {advanced.length ? (
        <div>
          <button type="button" className="text-muted-foreground hover:text-foreground text-sm underline-offset-4 hover:underline" onClick={() => setShowAdvanced((v) => !v)} aria-expanded={showAdvanced}>
            {showAdvanced ? "Hide" : "Show"} advanced parameters ({advanced.length})
          </button>
          {showAdvanced ? (
            <div className="mt-3 grid gap-4 sm:grid-cols-2">
              {advanced.map((f) => (
                <FieldControl key={f.name} field={f} value={value} set={set} idPrefix={idPrefix} />
              ))}
            </div>
          ) : null}
        </div>
      ) : null}
    </div>
  );
}

function FieldControl({
  field,
  value,
  set,
  idPrefix,
}: {
  field: FormField;
  value: Record<string, unknown>;
  set: (path: string[], v: unknown) => void;
  idPrefix: string;
}) {
  const id = `${idPrefix}-${field.path.join("-")}`;
  const current = getIn(value, field.path);
  const error = validateField(field, current);
  const hint = [field.description, rangeText(field)].filter(Boolean).join(" · ") || undefined;

  if (field.kind === "object" && field.fields) {
    return (
      <fieldset className="col-span-full rounded-lg border p-3">
        <legend className="px-1 text-sm font-medium">{field.label}</legend>
        <div className="grid gap-4 sm:grid-cols-2">
          {field.fields.map((f) => (
            <FieldControl key={f.name} field={f} value={value} set={set} idPrefix={idPrefix} />
          ))}
        </div>
      </fieldset>
    );
  }

  if (field.kind === "boolean") {
    return (
      <label className="flex items-center gap-2 self-end pb-2 text-sm" title={field.description}>
        <Checkbox id={id} checked={Boolean(current)} onChange={(e) => set(field.path, e.target.checked)} />
        {field.label}
      </label>
    );
  }

  let control;
  switch (field.kind) {
    case "enum":
      control = (
        <Select
          id={id}
          value={current === null || current === undefined ? "" : String(current)}
          onChange={(e) => {
            const raw = e.target.value;
            const match = field.options?.find((o) => String(o) === raw);
            set(field.path, raw === "" ? null : (match ?? raw));
          }}
        >
          {field.nullable || current === null ? <option value="">(none)</option> : null}
          {field.options?.map((o) => (
            <option key={String(o)} value={String(o)}>
              {String(o)}
            </option>
          ))}
        </Select>
      );
      break;
    case "number":
    case "integer":
      control = (
        <Input
          id={id}
          type="number"
          inputMode={field.kind === "integer" ? "numeric" : "decimal"}
          step={field.kind === "integer" ? 1 : "any"}
          min={field.min}
          max={field.max}
          value={current === null || current === undefined ? "" : String(current)}
          placeholder={field.nullable ? "auto" : undefined}
          aria-invalid={Boolean(error)}
          onChange={(e) => set(field.path, e.target.value === "" ? null : Number(e.target.value))}
        />
      );
      break;
    case "string":
      control = (
        <Input
          id={id}
          value={current === null || current === undefined ? "" : String(current)}
          placeholder={field.nullable ? "auto" : undefined}
          onChange={(e) => set(field.path, e.target.value === "" && field.nullable ? null : e.target.value)}
        />
      );
      break;
    case "array":
      control = <ArrayInput id={id} field={field} value={current} onChange={(v) => set(field.path, v)} />;
      break;
    default:
      control = <JsonInput id={id} value={current} onChange={(v) => set(field.path, v)} />;
  }

  return (
    <Field label={field.label} htmlFor={id} hint={hint} error={error}>
      {control}
    </Field>
  );
}

function rangeText(f: FormField): string | undefined {
  if (f.min !== undefined && f.max !== undefined) return `${f.min}–${f.max}`;
  if (f.min !== undefined) return `≥ ${f.min}`;
  if (f.max !== undefined) return `≤ ${f.max}`;
  return undefined;
}

function ArrayInput({ id, field, value, onChange }: { id: string; field: FormField; value: unknown; onChange: (v: unknown) => void }) {
  const text = Array.isArray(value) ? value.join(", ") : "";
  const [draft, setDraft] = useState(text);
  return (
    <Input
      id={id}
      value={draft}
      placeholder={field.nullable ? "auto (comma-separated)" : "comma-separated"}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        const parts = draft.split(",").map((s) => s.trim()).filter(Boolean);
        if (parts.length === 0) return onChange(field.nullable ? null : []);
        onChange(field.itemKind === "string" ? parts : parts.map(Number));
      }}
    />
  );
}

function JsonInput({ id, value, onChange }: { id: string; value: unknown; onChange: (v: unknown) => void }) {
  const [draft, setDraft] = useState(value === undefined ? "" : JSON.stringify(value));
  const [bad, setBad] = useState(false);
  return (
    <Textarea
      id={id}
      rows={2}
      value={draft}
      className={cn("min-h-10", bad && "border-destructive")}
      aria-invalid={bad}
      onChange={(e) => setDraft(e.target.value)}
      onBlur={() => {
        try {
          onChange(draft.trim() === "" ? null : JSON.parse(draft));
          setBad(false);
        } catch {
          setBad(true);
        }
      }}
    />
  );
}

/** Most-used parameters per solver, shown before "Advanced". */
export const PRIMARY_PARAMS: Record<string, string[]> = {
  qaoa: ["p", "optimizer", "maxiter", "init", "backend", "shots", "n_restarts"],
  cvar_qaoa: ["p", "alpha", "optimizer", "maxiter", "backend", "shots"],
  warm_start_qaoa: ["p", "epsilon", "optimizer", "maxiter", "backend"],
  simulated_annealing: ["num_reads", "num_sweeps", "schedule"],
  cpsat: ["time_limit_s", "num_workers"],
  pulp_cbc: ["time_limit_s"],
  gurobi: ["time_limit_s", "mip_gap"],
  greedy: ["strategy", "polish"],
  brute_force: ["max_qubits"],
};

/** Config keys the server manages itself (never shown in forms). */
export const HIDDEN_PARAMS = new Set(["track_bitstrings"]);
