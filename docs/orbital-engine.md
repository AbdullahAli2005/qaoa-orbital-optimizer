# Orbital engine: methods, validation, and limits

This note covers `backend/core/orbital/` (Phase 2): what it computes, how it was checked,
and what it does **not** claim. Everything here runs offline; no SPICE kernels or IERS
downloads are needed.

## What it computes

| Capability | Module | Method |
|---|---|---|
| Propagation | `propagate.py` | SGP4 via `sgp4.api.SatrecArray` (all objects × all epochs in one C call). OMM element sets propagate at full OMM precision. |
| Frames | `frames.py` | TEME → GCRS with IAU-76/80 precession-nutation and the equation of the equinoxes (ERFA). TEME → ITRS (ECEF) with GMST-82. WGS-84 geodetic conversion. |
| Sun position | `frames.py` | ERFA `epv00` Earth ephemeris (no kernel file needed). |
| Conjunctions | `conjunction.py` | Altitude-band filter → coarse grid + KD-tree → time of closest approach (TCA) = root of range rate, solved with Brent's method on exact SGP4 states. |
| Pruning | `pruning.py` | Apogee/perigee band overlap in O(n log n); `scipy.spatial.cKDTree` proximity per step. |
| Risk proxy | `risk.py` | 2-D isotropic probability of collision (Pc) with TLE-age-dependent σ (see below). |
| Lighting | `windows.py` | Conical umbra/penumbra of a spherical Earth; boundaries refined with Brent's method. |
| Ground passes | `windows.py` | Topocentric elevation from ECEF; rise/set refined, peak via bounded minimization. |
| Validation | `validation.py` | SGP4 (TEME → GCRS) minus a reference trajectory, split into radial/in-track/cross-track (RIC). |

### Why the coarse grid can't miss an approach

At each step, pairs closer than `R = threshold + v_rel_max · step / 2` are kept. The closest
approach inside a step is at most `step/2` from a sample, and in that time two objects
separate by at most `v_rel_max · step/2`. So any approach below `threshold` leaves a
sample within `R`. With the defaults (`threshold` = 10 km, `step` = 30 s,
`v_rel_max` = 15.8 km/s), `R` = 247 km.

### Co-orbiting pairs

Docked vehicles and station modules have their own catalog numbers (for example ISS ×
POISK, ISS × NAUKA, ISS × a docked Progress). They would otherwise produce a "conjunction"
on every time step. A pair counts as co-orbiting when it stays within 5 km of each other
for ≥ 90 % of the window. Such pairs are reported separately and not as events. The test
uses a fixed physical separation, not the screening radius, so results do not depend on
the step size.

## Validation

All checks are automated tests that run on the committed fixtures.

| Check | Reference | Result |
|---|---|---|
| Conjunction completeness and accuracy | Brute force: all 7,140 Starlink pairs, 1 s steps, linearized closest approach (no KD-tree, no filters) | Same event set; miss distances agree to ≤ 20 m, TCAs to < 1 s |
| TCA is a true minimum | Exact SGP4 at TCA ± 0.5 s | Holds for every event |
| Step-size invariance | 30 s vs 60 s grid (4 h); 30 s vs 10 s (72 h, 3 catalogs) | Identical events |
| TEME → GCRS | astropy (IAU 2006 + IERS) | < 2 m (residual is the ignored ~23 mas frame bias) |
| TEME → ITRS | astropy, same UT1−UTC | < 30 m position, < 0.1 m/s velocity (residual is polar motion, ignored by design) |
| Ground-station passes (ISS over Houston, 24 h) | skyfield `find_events` | Rise/set < 0.5 s; peak elevation < 0.02° |
| Sun direction | Equinox/solstice instants 2026, of-date axes | RA < 0.05°, Dec < 0.01° |
| Lighting | Shadow function at refined edges | \|f\| < 1e-5 rad; ISS umbra 25-40 min, penumbra ~10 s |

### SGP4 vs JPL Horizons (ISS) — O-03

Fixture: CelesTrak ISS element set (epoch 2026-10-18 11:12:47 UTC) against Horizons
geocentric ICRF vectors (`TIME_TYPE=UT`), every 10 min from −6 h to +6 h (73 samples).

| Component | RMS | Max abs | Mean |
|---|---|---|---|
| Total position (km) | 0.107 | 0.148 | +0.102 |
| Radial (km) | 0.016 | 0.023 | +0.000 |
| In-track (km) | 0.101 | 0.146 | +0.096 |
| Cross-track (km) | 0.029 | 0.041 | +0.001 |
| Velocity (m/s) | 0.116 | 0.148 | +0.115 |

How to read this:

- **The frame chain is consistent.** Radial and cross-track differences stay at 16-29 m
  RMS; a frame or time-scale error would show up there.
- **The ~0.1 km residual is an almost constant in-track offset.** Shifting the reference
  epochs by −13 ms cuts total RMS from 107 m to 46 m. A constant along-track offset is what
  you get from two slightly different element sets.
- **This is not an accuracy measurement of SGP4.** Horizons' ISS trajectory is itself
  TLE-based (its header says so), and it was probably fitted to a different element set.
  The comparison verifies the implementation, not the physics. Published TLE accuracy for
  LEO is roughly 1 km at epoch, growing by about 1-3 km per day.

Reproduce: `python -m cli orbit validate --tle-snapshot <stations> --horizons-snapshot <horizons>`.

## Simplifications (deliberate)

- **No covariance.** TLEs have none. The risk proxy assumes isotropic Gaussian
  uncertainty per object, `σ = 1 km + 1 km/day · |TCA − epoch|`, and a combined hard-body
  radius of 20 m. At TCA the miss vector lies in the encounter plane, so the 2-D Pc is
  `ncx2.cdf((HBR/σc)², 2, (d/σc)²)`. This makes events *rankable*; it is **not**
  operational Pc, which needs CDMs from Space-Track/18 SDS.
- **Risk levels:** high when Pc ≥ 1e-4 (common maneuver threshold), medium when Pc ≥ 1e-6.
  `risk_score` maps log10(Pc) from [−10, −3] onto [0, 1] for use as a graph edge weight.
- **Earth-fixed frame:** polar motion is ignored (~10-20 m) and UT1−UTC defaults to 0
  (it is a parameter). The error is ≤ ~0.4 km along the ground track for |dut1| ≤ 0.9 s.
  This only affects ground-station geometry, not conjunctions or eclipses.
- **Shadow model:** spherical Earth (equatorial radius), no atmosphere/refraction. Errors
  are a few seconds in eclipse timing.
- **Sampling:** windows shorter than the grid step can fall between samples. The defaults
  are 30 s for lighting and 20 s for passes. Choose a smaller step for very short events.
- **Ground stations** in `configs/ground_stations.yaml` are approximate public locations
  and model direct line of sight. Real ISS communications go mostly through TDRS relay
  satellites.

## Performance (dev laptop, single core)

| Catalog | Objects | 72 h @ 30 s | Events < 10 km |
|---|---|---|---|
| `stations` | 21 | ~1-2 s | 0 (38 co-orbiting pairs) |
| Starlink shell sample | 120 | ~4-10 s | 210 (closest 0.63 km) |
| `visual` (bright objects) | 155 | ~5-11 s | 48 (closest 0.71 km) |

Cost is roughly linear in time steps and in KD-tree hits. Most of it is the per-step
KD-tree, one vectorized SGP4 call, and the TCA refinement.
