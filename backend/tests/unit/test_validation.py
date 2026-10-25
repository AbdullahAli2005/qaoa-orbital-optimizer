import pytest

from core.ingestion import Catalog, SnapshotStore, load_horizons_vectors
from core.orbital.validation import compare_to_reference
from tests import fixtures as fx


def test_sgp4_vs_horizons_iss_within_documented_tolerance() -> None:
    """O-03: documented in docs/orbital-validation.md (~0.1 km RMS, mostly in-track)."""
    store = SnapshotStore(fx.SNAPSHOTS_DIR)
    iss = Catalog.from_snapshot(store, fx.STATIONS).get(25544)
    assert iss is not None
    report = compare_to_reference(
        iss.tle, load_horizons_vectors(store, fx.HORIZONS_ISS), fx.HORIZONS_ISS
    )
    assert report.n_samples == 73
    assert report.span_hours[0] < -5.9 and report.span_hours[1] > 5.9
    assert report.position_km.rms < 0.2
    assert report.position_km.max_abs < 0.3
    # Frame errors would show up radially/cross-track; these must stay at the tens-of-m level.
    assert report.radial_km.max_abs < 0.05
    assert report.cross_track_km.max_abs < 0.08
    assert report.velocity_m_s.rms < 0.3
    assert "| total position (km) |" in report.markdown()


def test_empty_reference_rejected() -> None:
    store = SnapshotStore(fx.SNAPSHOTS_DIR)
    iss = Catalog.from_snapshot(store, fx.STATIONS).get(25544)
    assert iss is not None
    with pytest.raises(ValueError):
        compare_to_reference(iss.tle, [])
