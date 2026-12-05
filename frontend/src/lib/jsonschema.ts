/**
 * Minimal JSON Schema → form-field model for solver configs (F-08).
 *
 * Handles what Pydantic emits for solver configs: scalar types, enums/Literals,
 * `anyOf [X, null]` (optional), `$ref` into `$defs` (nested models such as the noise
 * config), arrays of scalars and free-form objects (edited as JSON).
 */

export type JsonSchema = {
  type?: string | string[];
  title?: string;
  description?: string;
  default?: unknown;
  enum?: unknown[];
  const?: unknown;
  minimum?: number;
  maximum?: number;
  exclusiveMinimum?: number;
  exclusiveMaximum?: number;
  properties?: Record<string, JsonSchema>;
  items?: JsonSchema;
  anyOf?: JsonSchema[];
  allOf?: JsonSchema[];
  $ref?: string;
  $defs?: Record<string, JsonSchema>;
  [key: string]: unknown;
};

export type FieldKind = "number" | "integer" | "boolean" | "string" | "enum" | "object" | "array" | "json";

export interface FormField {
  name: string;
  path: string[];
  kind: FieldKind;
  label: string;
  description?: string;
  default: unknown;
  nullable: boolean;
  options?: unknown[];
  min?: number;
  max?: number;
  step?: number;
  itemKind?: "number" | "integer" | "string";
  fields?: FormField[];
}

function resolve(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (schema.$ref) {
    const name = schema.$ref.split("/").pop() ?? "";
    const target = root.$defs?.[name];
    if (target) return { ...resolve(target, root), ...omit(schema, ["$ref"]) };
  }
  if (schema.allOf && schema.allOf.length === 1) {
    return { ...resolve(schema.allOf[0]!, root), ...omit(schema, ["allOf"]) };
  }
  return schema;
}

function omit(obj: JsonSchema, keys: string[]): JsonSchema {
  const out: JsonSchema = {};
  for (const [k, v] of Object.entries(obj)) if (!keys.includes(k)) out[k] = v;
  return out;
}

function humanize(name: string): string {
  return name.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export function fieldFor(name: string, raw: JsonSchema, root: JsonSchema, path: string[] = [name]): FormField {
  let schema = resolve(raw, root);
  let nullable = false;
  if (schema.anyOf) {
    const options = schema.anyOf.map((s) => resolve(s, root));
    const nonNull = options.filter((s) => s.type !== "null");
    nullable = nonNull.length < options.length;
    if (nonNull.length === 1) {
      schema = { ...nonNull[0], ...omit(schema, ["anyOf"]) };
    } else if (nonNull.every((s) => s.const !== undefined || s.enum)) {
      schema = { ...omit(schema, ["anyOf"]), enum: nonNull.flatMap((s) => s.enum ?? [s.const]) };
    } else {
      schema = { ...omit(schema, ["anyOf"]), type: "json" };
    }
  }
  const base = {
    name,
    path,
    label: schema.title && schema.title !== humanize(name) ? schema.title : humanize(name),
    description: schema.description,
    default: schema.default ?? null,
    nullable,
  };
  if (schema.enum) return { ...base, kind: "enum", options: schema.enum };
  if (schema.const !== undefined) return { ...base, kind: "enum", options: [schema.const], default: schema.const };
  const type = Array.isArray(schema.type) ? schema.type.find((t) => t !== "null") : schema.type;
  switch (type) {
    case "integer":
    case "number": {
      const min = schema.minimum ?? schema.exclusiveMinimum;
      const max = schema.maximum ?? schema.exclusiveMaximum;
      return { ...base, kind: type, min, max, step: type === "integer" ? 1 : undefined };
    }
    case "boolean":
      return { ...base, kind: "boolean" };
    case "string":
      return { ...base, kind: "string" };
    case "array": {
      const items = schema.items ? resolve(schema.items, root) : {};
      const itemType = items.type;
      if (itemType === "number" || itemType === "integer" || itemType === "string") {
        return { ...base, kind: "array", itemKind: itemType };
      }
      return { ...base, kind: "json" };
    }
    case "object":
      if (schema.properties) {
        return {
          ...base,
          kind: "object",
          fields: Object.entries(schema.properties).map(([k, s]) => fieldFor(k, s, root, [...path, k])),
        };
      }
      return { ...base, kind: "json" };
    default:
      return { ...base, kind: "json" };
  }
}

/** Top-level fields of a solver config schema. */
export function schemaFields(schema: JsonSchema): FormField[] {
  return Object.entries(schema.properties ?? {}).map(([name, s]) => fieldFor(name, s, schema));
}

/** Default config object built from a field list. */
export function defaultsOf(fields: FormField[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const f of fields) {
    out[f.name] =
      f.kind === "object" && f.fields
        ? { ...defaultsOf(f.fields), ...((f.default as Record<string, unknown> | null) ?? {}) }
        : f.default;
  }
  return out;
}

/** Only the values that differ from the defaults (keeps run configs short and readable). */
export function diffFromDefaults(value: Record<string, unknown>, defaults: Record<string, unknown>): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const [k, v] of Object.entries(value)) {
    const d = defaults[k];
    if (v && typeof v === "object" && !Array.isArray(v) && d && typeof d === "object" && !Array.isArray(d)) {
      const nested = diffFromDefaults(v as Record<string, unknown>, d as Record<string, unknown>);
      if (Object.keys(nested).length) out[k] = { ...(d as object), ...(v as object) };
    } else if (JSON.stringify(v) !== JSON.stringify(d)) {
      out[k] = v;
    }
  }
  return out;
}

export function getIn(obj: Record<string, unknown>, path: string[]): unknown {
  return path.reduce<unknown>((acc, k) => (acc && typeof acc === "object" ? (acc as Record<string, unknown>)[k] : undefined), obj);
}

export function setIn(obj: Record<string, unknown>, path: string[], value: unknown): Record<string, unknown> {
  const [head, ...rest] = path;
  if (head === undefined) return obj;
  if (rest.length === 0) return { ...obj, [head]: value };
  const child = (obj[head] && typeof obj[head] === "object" ? obj[head] : {}) as Record<string, unknown>;
  return { ...obj, [head]: setIn(child, rest, value) };
}

/** Client-side bounds check mirroring the schema (the server validates authoritatively). */
export function validateField(field: FormField, value: unknown): string | null {
  if (value === null || value === undefined || value === "") {
    return field.nullable || field.default === null ? null : "required";
  }
  if (field.kind === "number" || field.kind === "integer") {
    if (typeof value !== "number" || Number.isNaN(value)) return "must be a number";
    if (field.kind === "integer" && !Number.isInteger(value)) return "must be an integer";
    if (field.min !== undefined && value < field.min) return `must be ≥ ${field.min}`;
    if (field.max !== undefined && value > field.max) return `must be ≤ ${field.max}`;
  }
  return null;
}
