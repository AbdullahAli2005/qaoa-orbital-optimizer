"""Conjunction screening: coarse filter → refined TCA and miss distance (O-04).

Pipeline
--------
1. **Altitude-band filter** (:mod:`core.orbital.pruning`): drop objects whose
   ``[perigee, apogee] ± pad`` band overlaps no other object's.
2. **Coarse propagation** of all remaining objects on a regular grid (``step_s``).
3. **KD-tree sweep**: at every grid step keep pairs closer than
   ``R = threshold + v_rel_max · step / 2``. Within a step the closest approach is at most
   ``step/2`` from a sample, and objects move apart by at most ``v_rel_max · step/2`` in that
   time, so any approach below ``threshold`` is guaranteed to leave a sample within ``R``.
   Pairs are also checked against the altitude filter (and optional primaries).
4. **Encounter grouping**: consecutive close steps of one pair form an encounter.
5. **Refinement**: TCA is the root of the range rate ``ṙ = Δr·Δv / |Δr|`` (sign change
   ``-`` → ``+``), solved with Brent's method on exact SGP4 states (sub-millisecond).
6. **Classification**: pairs that stay within ``co_orbiting_max_km`` of each other for most
   of the window (docked vehicles, station modules with their own catalog ids, stacked
   payloads) are reported separately as *co-orbiting* instead of as meaningless "events".
   The test is a fixed physical separation, not the screening radius, so it does not depend
   on ``step_s``; slowly drifting neighbours still get their local minima refined.

Distances are frame-independent, so screening happens in TEME (SGP4's native frame).
TLE-based screening is illustrative only: see :mod:`core.orbital.risk` for the caveats.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Iterable
from datetime import datetime
from typing import Any

import numpy as np
from pydantic import BaseModel, ConfigDict, Field
from scipy.optimize import brentq

from core.ingestion.catalog import Catalog
from core.ingestion.tle import TLE
from core.orbital import pruning
from core.orbital.frames import ric_basis
from core.orbital.propagate import Ephemeris, PointPropagator, propagate
from core.orbital.risk import RiskLevel, RiskModel
from core.orbital.time import TimeGrid

logger = logging.getLogger(__name__)


class ScreeningConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    start: datetime
    duration_hours: float = Field(default=72.0, gt=0, le=24 * 30)
    step_s: float = Field(default=30.0, gt=0, le=600)
    threshold_km: float = Field(default=10.0, gt=0, le=500)
    v_rel_max_km_s: float = Field(default=15.8, gt=0)
    altitude_pad_km: float = Field(
        default=30.0, ge=0, description="extra band padding for SGP4 short-period terms"
    )
    exclude_co_orbiting: bool = True
    co_orbiting_fraction: float = Field(default=0.9, gt=0, le=1)
    co_orbiting_max_km: float = Field(
        default=5.0, gt=0, description="max separation for a pair to count as attached/docked"
    )
    primaries: tuple[int, ...] | None = Field(
        default=None, description="only report pairs involving at least one of these NORAD ids"
    )
    risk: RiskModel = Field(default_factory=RiskModel)

    @property
    def screening_radius_km(self) -> float:
        return self.threshold_km + self.v_rel_max_km_s * self.step_s / 2.0


class ConjunctionEvent(BaseModel):
    model_config = ConfigDict(frozen=True)

    primary_norad: int
    secondary_norad: int
    primary_name: str
    secondary_name: str
    tca: datetime
    miss_distance_km: float
    relative_speed_km_s: float
    radial_km: float
    in_track_km: float
    cross_track_km: float
    primary_age_days: float
    secondary_age_days: float
    sigma_km: float
    pc: float
    risk_score: float
    risk_level: RiskLevel

    @property
    def pair(self) -> tuple[int, int]:
        return self.primary_norad, self.secondary_norad


class CoOrbitingPair(BaseModel):
    model_config = ConfigDict(frozen=True)

    primary_norad: int
    secondary_norad: int
    primary_name: str
    secondary_name: str
    min_distance_km: float
    max_distance_km: float
    fraction_close: float


class ScreeningStats(BaseModel):
    n_objects: int
    n_objects_after_altitude_filter: int
    n_pairs_total: int
    n_pairs_altitude_overlap: int
    n_candidate_pairs: int
    n_encounters: int
    n_events: int
    n_co_orbiting: int
    n_propagation_failures: int
    screening_radius_km: float
    runtime_s: float


class ScreeningResult(BaseModel):
    config: ScreeningConfig
    events: list[ConjunctionEvent]
    co_orbiting: list[CoOrbitingPair]
    propagation_errors: dict[int, str]
    stats: ScreeningStats

    def pairs(self) -> list[tuple[int, int]]:
        """Distinct conjunction pairs (graph edges for problem P1)."""
        return sorted({e.pair for e in self.events})

    def summary(self) -> dict[str, Any]:
        return {
            **self.stats.model_dump(),
            "closest_km": min((e.miss_distance_km for e in self.events), default=None),
            "high_risk_events": sum(e.risk_level == "high" for e in self.events),
        }


def _range_rate_numerator(a: PointPropagator, b: PointPropagator, t: float) -> float:
    ra, va = a.state(t)
    rb, vb = b.state(t)
    return float(np.dot(rb - ra, vb - va))


def _propagator(
    props: dict[int, PointPropagator], idx: int, tles: list[TLE], grid: TimeGrid
) -> PointPropagator:
    prop = props.get(idx)
    if prop is None:
        prop = props[idx] = PointPropagator(tles[idx], grid)
    return prop


def _find_tcas(
    eph: Ephemeris,
    i: int,
    j: int,
    k0: int,
    k1: int,
    grid: TimeGrid,
    props: dict[int, PointPropagator],
    tles: list[TLE],
    threshold_km: float,
) -> list[float]:
    """TCA offsets (s) of local distance minima of pair (i, j) within grid steps [k0, k1].

    Brackets whose distance provably stays above ``threshold_km`` are skipped: within one
    step the distance can drop by at most ``|Δv|_max · step / 2`` below the smaller of the
    two sampled distances.
    """
    dr = eph.r[j, k0 : k1 + 1] - eph.r[i, k0 : k1 + 1]
    dv = eph.v[j, k0 : k1 + 1] - eph.v[i, k0 : k1 + 1]
    g = np.einsum("kd,kd->k", dr, dv)
    brackets = np.flatnonzero((g[:-1] < 0) & (g[1:] >= 0))
    if brackets.size == 0:
        return []
    dist = np.linalg.norm(dr, axis=1)
    speed = np.linalg.norm(dv, axis=1)
    slack = np.maximum(speed[brackets], speed[brackets + 1]) * grid.step_s / 2.0
    lower_bound = np.minimum(dist[brackets], dist[brackets + 1]) - slack
    brackets = brackets[lower_bound <= threshold_km]
    if brackets.size == 0:
        return []
    a = _propagator(props, i, tles, grid)
    b = _propagator(props, j, tles, grid)
    offsets = grid.offsets_s
    tcas = []
    for m in brackets.tolist():
        lo, hi = offsets[k0 + m], offsets[k0 + m + 1]
        if g[m + 1] == 0.0:
            tcas.append(float(hi))
            continue
        tcas.append(float(brentq(lambda t: _range_rate_numerator(a, b, t), lo, hi, xtol=1e-4)))
    return tcas


def _event(
    i: int,
    j: int,
    t: float,
    grid: TimeGrid,
    props: dict[int, PointPropagator],
    tles: list[TLE],
    risk: RiskModel,
) -> ConjunctionEvent:
    ra, va = props[i].state(t)
    rb, vb = props[j].state(t)
    d, dv = rb - ra, vb - va
    radial, in_track, cross = (ric_basis(ra[None], va[None])[0] @ d).tolist()
    tca = grid.at(t)
    age_i = tles[i].age_days(tca)
    age_j = tles[j].age_days(tca)
    miss = float(np.linalg.norm(d))
    sigma, pc, score, level = risk.assess(miss, age_i, age_j)
    return ConjunctionEvent(
        primary_norad=tles[i].norad_id,
        secondary_norad=tles[j].norad_id,
        primary_name=tles[i].name,
        secondary_name=tles[j].name,
        tca=tca,
        miss_distance_km=miss,
        relative_speed_km_s=float(np.linalg.norm(dv)),
        radial_km=radial,
        in_track_km=in_track,
        cross_track_km=cross,
        primary_age_days=age_i,
        secondary_age_days=age_j,
        sigma_km=sigma,
        pc=pc,
        risk_score=score,
        risk_level=level,
    )


def screen(objects: Catalog | Iterable[TLE], config: ScreeningConfig) -> ScreeningResult:
    """Find all close approaches below ``config.threshold_km`` in the screening window."""
    t_start = time.perf_counter()
    all_tles = objects.tles() if isinstance(objects, Catalog) else list(objects)
    # Order by NORAD id so the "primary" of every pair is the lower id (stable output).
    all_tles.sort(key=lambda t: t.norad_id)
    n_all = len(all_tles)
    if n_all < 2:
        raise ValueError("screening needs at least two objects")
    primaries = set(config.primaries) if config.primaries else None

    lo_all, hi_all = pruning.altitude_bands(all_tles, config.threshold_km + config.altitude_pad_km)
    n_pairs_alt = pruning.count_overlapping_pairs(lo_all, hi_all)
    keep = pruning.has_overlap(lo_all, hi_all)
    tles = [t for t, k in zip(all_tles, keep, strict=True) if k]
    lo, hi = lo_all[keep], hi_all[keep]
    n = len(tles)

    grid = TimeGrid(
        config.start, config.step_s, int(config.duration_hours * 3600 / config.step_s) + 1
    )
    if n < 2:
        return ScreeningResult(
            config=config,
            events=[],
            co_orbiting=[],
            propagation_errors={},
            stats=ScreeningStats(
                n_objects=n_all,
                n_objects_after_altitude_filter=n,
                n_pairs_total=n_all * (n_all - 1) // 2,
                n_pairs_altitude_overlap=n_pairs_alt,
                n_candidate_pairs=0,
                n_encounters=0,
                n_events=0,
                n_co_orbiting=0,
                n_propagation_failures=0,
                screening_radius_km=config.screening_radius_km,
                runtime_s=time.perf_counter() - t_start,
            ),
        )

    eph = propagate(tles, grid)
    is_primary = np.array([t.norad_id in primaries for t in tles]) if primaries else None

    # --- KD-tree sweep ---------------------------------------------------------------
    radius = config.screening_radius_km
    codes_per_step: list[np.ndarray] = []
    steps_per_step: list[np.ndarray] = []
    for k in range(grid.n):
        pairs = pruning.close_pairs(eph.r[:, k, :], radius)
        if pairs.size == 0:
            continue
        mask = pruning.bands_overlap(lo, hi, pairs[:, 0], pairs[:, 1])
        if is_primary is not None:
            mask &= is_primary[pairs[:, 0]] | is_primary[pairs[:, 1]]
        pairs = pairs[mask]
        if pairs.size:
            codes_per_step.append(pruning.encode_pairs(pairs, n))
            steps_per_step.append(np.full(len(pairs), k, dtype=np.int64))

    events: list[ConjunctionEvent] = []
    co_orbiting: list[CoOrbitingPair] = []
    n_candidates = n_encounters = 0
    if codes_per_step:
        codes = np.concatenate(codes_per_step)
        steps = np.concatenate(steps_per_step)
        order = np.lexsort((steps, codes))
        codes, steps = codes[order], steps[order]
        pair_starts = np.flatnonzero(np.r_[True, codes[1:] != codes[:-1]])
        pair_ends = np.r_[pair_starts[1:], codes.size]
        n_candidates = int(pair_starts.size)
        props: dict[int, PointPropagator] = {}

        for s, e in zip(pair_starts, pair_ends, strict=True):
            code = int(codes[s])
            i, j = code // n, code % n
            ks = steps[s:e]
            # Docked/attached only if (almost) always within a small fixed separation.
            close = 0.0
            if config.exclude_co_orbiting and ks.size >= config.co_orbiting_fraction * grid.n:
                dist = np.linalg.norm(eph.r[j] - eph.r[i], axis=1)
                close = float(np.mean(dist <= config.co_orbiting_max_km))
            if close >= config.co_orbiting_fraction:
                co_orbiting.append(
                    CoOrbitingPair(
                        primary_norad=tles[i].norad_id,
                        secondary_norad=tles[j].norad_id,
                        primary_name=tles[i].name,
                        secondary_name=tles[j].name,
                        min_distance_km=float(np.nanmin(dist)),
                        max_distance_km=float(np.nanmax(dist)),
                        fraction_close=close,
                    )
                )
                continue
            # Split into runs of consecutive steps (one run per encounter).
            run_breaks = np.flatnonzero(np.diff(ks) > 1)
            run_starts = np.r_[0, run_breaks + 1]
            run_ends = np.r_[run_breaks, ks.size - 1]
            for rs, re_ in zip(run_starts, run_ends, strict=True):
                n_encounters += 1
                k0 = max(int(ks[rs]) - 1, 0)
                k1 = min(int(ks[re_]) + 1, grid.n - 1)
                if not np.isfinite(eph.r[[i, j], k0 : k1 + 1]).all():
                    continue
                for t in _find_tcas(eph, i, j, k0, k1, grid, props, tles, config.threshold_km):
                    ra, _ = props[i].state(t)
                    rb, _ = props[j].state(t)
                    if np.linalg.norm(rb - ra) <= config.threshold_km:
                        events.append(_event(i, j, t, grid, props, tles, config.risk))

    events.sort(key=lambda ev: (ev.tca, ev.primary_norad, ev.secondary_norad))
    errors = eph.errors_summary()
    stats = ScreeningStats(
        n_objects=n_all,
        n_objects_after_altitude_filter=n,
        n_pairs_total=n_all * (n_all - 1) // 2,
        n_pairs_altitude_overlap=n_pairs_alt,
        n_candidate_pairs=n_candidates,
        n_encounters=n_encounters,
        n_events=len(events),
        n_co_orbiting=len(co_orbiting),
        n_propagation_failures=len(errors),
        screening_radius_km=radius,
        runtime_s=time.perf_counter() - t_start,
    )
    logger.info("screening done", extra=stats.model_dump())
    return ScreeningResult(
        config=config,
        events=events,
        co_orbiting=co_orbiting,
        propagation_errors=errors,
        stats=stats,
    )
