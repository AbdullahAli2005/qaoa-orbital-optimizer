import { describe, expect, it } from "vitest";

import solvers from "@/test/fixtures/solvers.json";
import instance from "@/test/fixtures/instance.json";

import { toCsv } from "./export";
import { fmtDuration, fmtNum, fmtPct, parseDate } from "./format";
import { bitOf, chosenIds, layoutGraph, parseGraph, violatedEdges } from "./graph";
import { defaultsOf, diffFromDefaults, schemaFields, setIn, validateField, type JsonSchema } from "./jsonschema";

describe("format", () => {
  it("formats numbers, percents and durations", () => {
    expect(fmtNum(1.23456)).toBe("1.235");
    expect(fmtNum(null)).toBe("—");
    expect(fmtNum(1e-7)).toBe("1.00e-7");
    expect(fmtPct(0.0475)).toBe("4.8%");
    expect(fmtDuration(0.0005)).toBe("500 µs");
    expect(fmtDuration(2.5)).toBe("2.50 s");
    expect(fmtDuration(600)).toBe("10 min 0 s");
  });

  it("treats naive API timestamps as UTC", () => {
    expect(parseDate("2026-11-29T13:22:45").toISOString()).toBe("2026-11-29T13:22:45.000Z");
    expect(parseDate("2026-11-29T13:22:45+00:00").toISOString()).toBe("2026-11-29T13:22:45.000Z");
  });
});

describe("csv export", () => {
  it("quotes cells and unions columns", () => {
    const csv = toCsv([{ a: 1, b: "x,y" }, { a: 2, c: 'say "hi"' }]);
    expect(csv).toBe('a,b,c\n1,"x,y",\n2,,"say ""hi"""\n');
  });

  it("respects explicit columns and serializes objects", () => {
    expect(toCsv([{ a: 1, b: { k: 2 } }], ["b"])).toBe('b\n"{""k"":2}"\n');
  });
});

describe("json schema → form fields", () => {
  const qaoa = solvers.find((s) => s.name === "qaoa")!.config_schema as unknown as JsonSchema;
  const fields = schemaFields(qaoa);
  const byName = Object.fromEntries(fields.map((f) => [f.name, f]));

  it("maps pydantic types", () => {
    expect(byName.p?.kind).toBe("integer");
    expect(byName.p?.min).toBe(1);
    expect(byName.optimizer?.kind).toBe("enum");
    expect(byName.optimizer?.options).toContain("COBYLA");
    expect(byName.normalize?.kind).toBe("boolean");
    expect(byName.initial_point?.nullable).toBe(true);
  });

  it("resolves $ref into nested objects", () => {
    const noise = byName.noise!;
    expect(noise.kind).toBe("object");
    expect(noise.fields?.map((f) => f.name)).toEqual(expect.arrayContaining(["kind", "p1", "p2", "readout"]));
    expect(noise.fields?.find((f) => f.name === "p2")?.path).toEqual(["noise", "p2"]);
  });

  it("builds defaults and sends only changes", () => {
    const defaults = defaultsOf(fields);
    expect(defaults.p).toBe(1);
    expect((defaults.noise as Record<string, unknown>).p2).toBe(0.01);
    const edited = setIn(setIn(defaults, ["p"], 3), ["noise", "p2"], 0.05);
    const diff = diffFromDefaults(edited, defaults);
    expect(diff.p).toBe(3);
    expect((diff.noise as Record<string, unknown>).p2).toBe(0.05);
    expect(Object.keys(diff)).toEqual(["p", "noise"]);
  });

  it("validates bounds", () => {
    expect(validateField(byName.p!, 0)).toMatch(/≥ 1/);
    expect(validateField(byName.p!, 1.5)).toMatch(/integer/);
    expect(validateField(byName.p!, 2)).toBeNull();
  });
});

describe("graph helpers", () => {
  const graph = parseGraph(instance.graph);

  it("decodes bitstrings by qubit index", () => {
    expect(bitOf("101001", 0)).toBe(1);
    expect(bitOf("101001", 1)).toBe(0);
    expect(bitOf("10", 5)).toBeNull();
    expect(chosenIds("101001")).toEqual([0, 2, 5]);
  });

  it("finds violated constraints", () => {
    expect(violatedEdges(graph, instance.optimum.bitstring, "vertex_cover").size).toBe(0);
    expect(violatedEdges(graph, "000000", "vertex_cover").size).toBe(graph.edges.length);
    expect(violatedEdges(graph, "111111", "max_independent_set").size).toBe(graph.edges.length);
  });

  it("lays nodes out deterministically inside the box", () => {
    const a = layoutGraph(graph, 400, 300);
    const b = layoutGraph(graph, 400, 300);
    expect(a.map((n) => [n.x, n.y])).toEqual(b.map((n) => [n.x, n.y]));
    for (const n of a) {
      expect(n.x).toBeGreaterThanOrEqual(0);
      expect(n.x).toBeLessThanOrEqual(400);
      expect(n.y).toBeGreaterThanOrEqual(0);
      expect(n.y).toBeLessThanOrEqual(300);
    }
  });
});
