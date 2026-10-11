import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "./App";

describe("App", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("shows API status from /health", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({
        ok: true,
        json: async () => ({ status: "ok", versions: { qiskit: "2.5.2" } }),
      }),
    );
    render(<App />);
    expect(await screen.findByText("API online · Qiskit 2.5.2")).toBeInTheDocument();
  });

  it("reports when the API is down", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("offline")));
    render(<App />);
    expect(await screen.findByText("API unreachable")).toBeInTheDocument();
  });
});
