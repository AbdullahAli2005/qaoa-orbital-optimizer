from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest

from core.ingestion.errors import IngestionError
from core.ingestion.http import RetryPolicy
from core.ingestion.spice import KERNEL_SETS, KERNELS, KernelManager, SpiceSession
from tests.conftest import Recorder
from tests.fixtures import KERNELS_DIR

MockHttp = Callable[..., tuple[httpx.Client, Recorder]]


@pytest.fixture
def lsk() -> Path:
    return KERNELS_DIR / "naif0012.tls"


def test_registry_is_consistent() -> None:
    for names in KERNEL_SETS.values():
        assert set(names) <= set(KERNELS)
    assert all(spec.url.startswith("https://naif.jpl.nasa.gov/") for spec in KERNELS.values())


def test_utc_et_conversion_with_real_lsk(lsk: Path) -> None:
    with SpiceSession([lsk]) as s:
        # J2000 epoch: 2000-01-01T12:00:00 TT = 11:58:55.816 UTC → ET 0 (to ~1 ms).
        assert s.utc_to_et(datetime(2000, 1, 1, 11, 58, 55, 816000, tzinfo=UTC)) == pytest.approx(
            0.0, abs=1e-3
        )
        # 2000-01-01T12:00:00 UTC is 64.184 s after J2000 (32 leap s + 32.184 s TT-TAI).
        assert s.utc_to_et(datetime(2000, 1, 1, 12, tzinfo=UTC)) == pytest.approx(64.184, abs=1e-3)
        dt = datetime(2026, 10, 18, 11, 12, 47, 40768, tzinfo=UTC)
        assert abs((s.et_to_utc(s.utc_to_et(dt)) - dt).total_seconds()) < 1e-5


def test_session_unloads_kernels(lsk: Path) -> None:
    import spiceypy as spice

    before = spice.ktotal("ALL")
    with SpiceSession([lsk]):
        assert spice.ktotal("ALL") == before + 1
    assert spice.ktotal("ALL") == before


def test_naive_datetime_rejected(lsk: Path) -> None:
    with SpiceSession([lsk]) as s, pytest.raises(ValueError):
        s.utc_to_et(datetime(2026, 1, 1))


def test_download_records_index(tmp_path: Path, mock_http: MockHttp, lsk: Path) -> None:
    client, rec = mock_http(httpx.Response(200, content=lsk.read_bytes()))
    manager = KernelManager(tmp_path, client, retry=RetryPolicy(max_retries=0))
    path = manager.download("naif0012.tls")
    assert path.read_bytes() == lsk.read_bytes()
    assert rec.requests[0].url == KERNELS["naif0012.tls"].url
    entry = manager.index()["naif0012.tls"]
    assert entry["bytes"] == lsk.stat().st_size and len(entry["sha256"]) == 64
    assert not list(tmp_path.glob("*.part"))
    # Present kernels are not re-downloaded (the mock would fail on a second request).
    assert manager.ensure(["naif0012.tls"]) == [path]


def test_session_from_manager_downloads_set(tmp_path: Path, mock_http: MockHttp, lsk: Path) -> None:
    client, _ = mock_http(httpx.Response(200, content=lsk.read_bytes()))
    manager = KernelManager(tmp_path, client, retry=RetryPolicy(max_retries=0))
    with manager.session("time") as s:
        assert s.utc_to_et(datetime(2000, 1, 1, 12, tzinfo=UTC)) == pytest.approx(64.184, abs=1e-3)


def test_errors(tmp_path: Path) -> None:
    manager = KernelManager(tmp_path)
    with pytest.raises(IngestionError, match="unknown kernel"):
        manager.download("nope.bsp")
    with pytest.raises(IngestionError, match="unknown kernel set"):
        manager.ensure_set("nope")
    with pytest.raises(IngestionError, match="missing"):
        manager.ensure(["naif0012.tls"], download=False)


def test_metakernel(lsk: Path, tmp_path: Path) -> None:
    out = KernelManager(KERNELS_DIR).write_metakernel("time", tmp_path / "time.tm")
    text = out.read_text()
    assert "KERNELS_TO_LOAD" in text and lsk.resolve().as_posix() in text
