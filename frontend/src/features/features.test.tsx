import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";

import type { BenchmarkRow, Qubo, ResultGroup } from "@/api/types";
import { reduceStream, type StreamState } from "@/api/ws";
import dockingInstance from "@/test/fixtures/docking_instance.json";
import instance from "@/test/fixtures/instance.json";
import qubo from "@/test/fixtures/qubo.json";
import results from "@/test/fixtures/results_by_size.json";
import solvers from "@/test/fixtures/solvers.json";
import { schemaFields, defaultsOf, type JsonSchema } from "@/lib/jsonschema";
import { parseGraph } from "@/lib/graph";

import { boxesBy, boxStats, summarizeConfig, toSeries, EXAMPLE_CONFIG } from "./benchmarks/transforms";
import { bookings, PortTimeline, type DockingMeta } from "./docking/PortTimeline";
import { GraphView, NODE_COLORS } from "./graph/GraphView";
import { quboMatrix, QuboHeatmap } from "./instances/QuboHeatmap";
import { ParamForm } from "./runs/ParamForm";
import { withRunningBest } from "./runs/charts";

describe("GraphView", () => {
  const graph = parseGraph(instance.graph);

  it("colours nodes by the solution bitstring", () => {
    const { container } = render(<GraphView graph={graph} kind="vertex_cover" bitstring="101001" />);
    const nodes = container.querySelectorAll("[data-node]");
    expect(nodes).toHaveLength(6);
    expect(container.querySelector('[data-node="0"] circle')?.getAttribute("fill")).toBe(NODE_COLORS.chosen);
    expect(container.querySelector('[data-node="1"] circle')?.getAttribute("fill")).toBe(NODE_COLORS.idle);
    expect(container.querySelectorAll("[data-violated]")).toHaveLength(0);
    expect(screen.getByText("maneuver")).toBeInTheDocument();
  });

  it("marks violated edges for infeasible solutions", () => {
    const { container } = render(<GraphView graph={graph} kind="vertex_cover" bitstring="000000" />);
    expect(container.querySelectorAll("[data-violated]")).toHaveLength(graph.edges.length);
  });

  it("diff mode colours agreement", () => {
    const { container } = render(<GraphView graph={graph} kind="vertex_cover" bitstring="110000" compareBitstring="100001" />);
    expect(container.querySelector('[data-node="0"] circle')?.getAttribute("fill")).toBe(NODE_COLORS.both);
    expect(container.querySelector('[data-node="1"] circle')?.getAttribute("fill")).toBe(NODE_COLORS.onlyA);
    expect(container.querySelector('[data-node="5"] circle')?.getAttribute("fill")).toBe(NODE_COLORS.onlyB);
  });
});

describe("QUBO heatmap", () => {
  it("symmetrizes couplings onto a matrix", () => {
    const m = quboMatrix(qubo as unknown as Qubo);
    expect(m).toHaveLength(6);
    expect(m[0]![0]).toBe(-36);
    expect(m[0]![1]).toBe(7);
    expect(m[1]![0]).toBe(7);
  });

  it("renders a cell per non-zero entry and shows values on hover", () => {
    const { container } = render(<QuboHeatmap qubo={qubo as unknown as Qubo} />);
    const cells = container.querySelectorAll("[data-testid=qubo-heatmap] rect");
    // 6 diagonal + 2 × 9 couplings + the frame
    expect(cells).toHaveLength(6 + 18 + 1);
    fireEvent.mouseEnter(cells[0]!);
    expect(screen.getByTestId("qubo-hover")).toHaveTextContent("Q[v0, v0] = -36");
  });
});

describe("ParamForm", () => {
  function Harness() {
    const fields = schemaFields(solvers.find((s) => s.name === "qaoa")!.config_schema as unknown as JsonSchema);
    const [value, setValue] = useState(defaultsOf(fields));
    return (
      <>
        <ParamForm fields={fields} value={value} onChange={setValue} primary={["p", "optimizer"]} />
        <output data-testid="value">{JSON.stringify(value)}</output>
      </>
    );
  }

  it("edits scalar, enum and nested fields from the schema", () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("P"), { target: { value: "3" } });
    fireEvent.change(screen.getByLabelText("Optimizer"), { target: { value: "SPSA" } });
    expect(screen.queryByLabelText("P2")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /advanced parameters/ }));
    fireEvent.change(screen.getByLabelText("P2"), { target: { value: "0.05" } });
    const value = JSON.parse(screen.getByTestId("value").textContent!);
    expect(value.p).toBe(3);
    expect(value.optimizer).toBe("SPSA");
    expect(value.noise.p2).toBe(0.05);
  });

  it("flags out-of-range values", () => {
    render(<Harness />);
    fireEvent.change(screen.getByLabelText("P"), { target: { value: "0" } });
    expect(screen.getByText("must be ≥ 1")).toBeInTheDocument();
  });
});

describe("benchmark transforms", () => {
  it("pivots groups into chart series with CI deltas", () => {
    const { data, series } = toSeries(results.groups as ResultGroup[], "solver_label", "n_qubits", "approx_ratio");
    expect(series).toEqual(["greedy", "qaoa-p1", "qaoa-p2"]);
    expect(data.map((d) => d.x)).toEqual([5, 6]);
    expect(data[0]!.greedy).toBe(1);
    expect(data[0]!["greedy__err"]).toEqual([0, 0]);
  });

  it("computes Tukey box statistics", () => {
    const b = boxStats("x", [1, 2, 3, 4, 100])!;
    expect(b.median).toBe(3);
    expect(b.q1).toBe(2);
    expect(b.q3).toBe(4);
    expect(b.outliers).toEqual([100]);
    expect(b.highWhisker).toBe(4);
  });

  it("groups successful rows only", () => {
    const rows = [
      { solver_label: "a", status: "ok", approx_ratio: 0.9 },
      { solver_label: "a", status: "error", approx_ratio: null },
      { solver_label: "b", status: "ok", approx_ratio: 1 },
    ] as unknown as BenchmarkRow[];
    const boxes = boxesBy(rows, "solver_label", "approx_ratio");
    expect(boxes.map((b) => [b.label, b.n])).toEqual([["a", 1], ["b", 1]]);
  });

  it("validates and estimates experiment YAML", () => {
    const ok = summarizeConfig(EXAMPLE_CONFIG);
    expect(ok.ok).toBe(true);
    expect(ok.nInstanceSpecs).toBe(4);
    // cpsat 1 + greedy 1 + qaoa 3 depths × 2 seeds = 8 variants × 4 instances
    expect(ok.estimate).toBe(32);
    expect(summarizeConfig("name: x\ninstances: []\nsolvers: []").ok).toBe(false);
    expect(summarizeConfig("name: [unclosed").error).toBeTruthy();
  });
});

describe("docking timeline", () => {
  const graph = parseGraph(dockingInstance.graph);
  const meta = dockingInstance.metadata as unknown as DockingMeta;

  it("turns chosen options into bookings and flags conflicts", () => {
    const bits = new Array(graph.nodes.length).fill("0");
    bits[0] = "1"; // CA1 at fwd, slots 1-6
    bits[12] = "1"; // CA2 at fwd, slots 18-27
    const ok = bookings(graph, bits.join(""));
    expect(ok.map((b) => [b.vehicle, b.port, b.conflict])).toEqual([["CA1", "fwd", false], ["CA2", "fwd", false]]);
    bits[1] = "1"; // CA1 again: same vehicle twice → conflict
    expect(bookings(graph, bits.join("")).filter((b) => b.conflict)).toHaveLength(2);
  });

  it("renders port rows and bars", () => {
    const bits = new Array(graph.nodes.length).fill("0");
    bits[0] = "1";
    const { container } = render(<PortTimeline graph={graph} metadata={meta} bitstring={bits.join("")} />);
    expect(container.querySelectorAll("[data-booking]")).toHaveLength(1);
    expect(screen.getByText("aft")).toBeInTheDocument();
    expect(screen.getByText(/CA2 \(not scheduled\)/)).toBeInTheDocument();
  });
});

describe("live stream reducer", () => {
  const empty: StreamState = { connected: true, status: null, points: [], progress: null, done: null };

  it("accumulates progress, drops replayed points and records done", () => {
    let s = reduceStream(empty, { type: "status", status: "running" });
    s = reduceStream(s, { type: "progress", iteration: 0, value: 5, elapsed_s: 0.1 });
    s = reduceStream(s, { type: "progress", iteration: 1, value: 4, elapsed_s: 0.2 });
    s = reduceStream(s, { type: "progress", iteration: 1, value: 4, elapsed_s: 0.2 });
    s = reduceStream(s, { type: "heartbeat" });
    s = reduceStream(s, { type: "done", status: "succeeded", error: null });
    expect(s.points.map((p) => p.iteration)).toEqual([0, 1]);
    expect(s.status).toBe("succeeded");
    expect(s.done?.status).toBe("succeeded");
  });

  it("tracks benchmark progress", () => {
    const s = reduceStream(empty, { type: "progress", completed: 3, total: 10 });
    expect(s.progress).toEqual({ completed: 3, total: 10 });
  });

  it("computes running best for the convergence chart", () => {
    const pts = [5, 3, 4, 1].map((value, iteration) => ({ iteration, value, elapsed_s: 0 }));
    expect(withRunningBest(pts).map((p) => p.best)).toEqual([5, 3, 3, 1]);
    expect(withRunningBest(pts, "max").map((p) => p.best)).toEqual([5, 5, 5, 5]);
  });
});
