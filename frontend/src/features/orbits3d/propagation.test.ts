import { describe, expect, it } from "vitest";

import propagate from "@/test/fixtures/propagate.json";

import { distanceKm, EARTH_RADIUS_KM, orbitPath, positionKm, positionsAt, toSats } from "./propagation";

describe("in-browser SGP4", () => {
  const sats = toSats(propagate.objects);
  const iss = sats[0]!;
  const epoch = new Date(propagate.times[0]!);

  it("parses TLEs and propagates to LEO radius", () => {
    expect(sats).toHaveLength(1);
    expect(iss.periodMin).toBeGreaterThan(90);
    expect(iss.periodMin).toBeLessThan(94);
    const p = positionKm(iss, epoch)!;
    const r = Math.hypot(...p);
    expect(r - EARTH_RADIUS_KM).toBeGreaterThan(380);
    expect(r - EARTH_RADIUS_KM).toBeLessThan(450);
  });

  it("agrees with the backend's SGP4 (TEME vs GCRS) to within a few km", () => {
    // Backend positions are GCRS; TEME differs by precession/nutation (~tens of km at most).
    const backend = propagate.objects[0]!.positions[0]! as number[];
    const local = positionKm(iss, epoch)!;
    const d = Math.hypot(local[0] - backend[0]!, local[1] - backend[1]!, local[2] - backend[2]!);
    expect(d).toBeLessThan(60);
  });

  it("produces scaled position buffers, orbit paths and distances", () => {
    const buf = positionsAt(sats, epoch);
    expect(buf).toHaveLength(3);
    expect(Math.hypot(buf[0]!, buf[1]!, buf[2]!)).toBeCloseTo(1.065, 1);
    expect(orbitPath(iss, epoch, 60)).toHaveLength(61);
    expect(distanceKm(iss, iss, epoch)).toBe(0);
  });

  it("skips malformed element sets", () => {
    expect(toSats([{ norad_id: 1, name: "bad", line1: "1 garbage", line2: "2 garbage" }])).toHaveLength(0);
  });
});
