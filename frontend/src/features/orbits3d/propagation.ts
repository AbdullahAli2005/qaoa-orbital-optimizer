/** In-browser SGP4 via satellite.js from TLE lines returned by the API (F-14). */
import { gstime, propagate, twoline2satrec, type SatRec } from "satellite.js";

export const EARTH_RADIUS_KM = 6378.137;

export interface TrackedObject {
  norad_id: number;
  name: string;
  line1: string;
  line2: string;
}

export interface Sat {
  norad_id: number;
  name: string;
  satrec: SatRec;
  /** Orbital period in minutes. */
  periodMin: number;
}

export function toSats(objects: TrackedObject[]): Sat[] {
  const out: Sat[] = [];
  for (const o of objects) {
    try {
      const satrec = twoline2satrec(o.line1, o.line2);
      // twoline2satrec does not reject garbage: require a sane mean motion and a finite
      // position at the element set's own epoch.
      if (satrec.error || !Number.isFinite(satrec.no) || satrec.no <= 0) continue;
      const sat = { norad_id: o.norad_id, name: o.name, satrec, periodMin: (2 * Math.PI) / satrec.no };
      const epochMs = (satrec.jdsatepoch - 2440587.5) * 86_400_000;
      if (!Number.isFinite(epochMs) || positionKm(sat, new Date(epochMs)) === null) continue;
      out.push(sat);
    } catch {
      // malformed TLE: skip
    }
  }
  return out;
}

/** TEME position in km at `date`, or null if propagation fails (decayed, bad elements). */
export function positionKm(sat: Sat, date: Date): [number, number, number] | null {
  const pv = propagate(sat.satrec, date);
  const p = pv?.position;
  if (!p || typeof p !== "object") return null;
  if (![p.x, p.y, p.z].every(Number.isFinite)) return null;
  return [p.x, p.y, p.z];
}

/** Positions for all sats, scaled to Earth radii (flat array xyz…; NaN where unavailable). */
export function positionsAt(sats: Sat[], date: Date, out?: Float32Array): Float32Array {
  const arr = out && out.length === sats.length * 3 ? out : new Float32Array(sats.length * 3);
  sats.forEach((sat, i) => {
    const p = positionKm(sat, date);
    arr[3 * i] = p ? p[0] / EARTH_RADIUS_KM : NaN;
    arr[3 * i + 1] = p ? p[1] / EARTH_RADIUS_KM : NaN;
    arr[3 * i + 2] = p ? p[2] / EARTH_RADIUS_KM : NaN;
  });
  return arr;
}

/** One revolution of positions (Earth radii) centred on `date`. */
export function orbitPath(sat: Sat, date: Date, samples = 120): [number, number, number][] {
  const out: [number, number, number][] = [];
  const periodMs = sat.periodMin * 60_000;
  for (let i = 0; i <= samples; i++) {
    const t = new Date(date.getTime() + (i / samples - 0.5) * periodMs);
    const p = positionKm(sat, t);
    if (p) out.push([p[0] / EARTH_RADIUS_KM, p[1] / EARTH_RADIUS_KM, p[2] / EARTH_RADIUS_KM]);
  }
  return out;
}

/** Greenwich sidereal angle (radians): rotates the Earth mesh into the inertial frame. */
export function earthRotation(date: Date): number {
  return gstime(date);
}

export function distanceKm(a: Sat, b: Sat, date: Date): number | null {
  const pa = positionKm(a, date);
  const pb = positionKm(b, date);
  if (!pa || !pb) return null;
  return Math.hypot(pa[0] - pb[0], pa[1] - pb[1], pa[2] - pb[2]);
}
