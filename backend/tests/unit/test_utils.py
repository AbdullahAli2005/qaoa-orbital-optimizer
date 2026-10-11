import json
import logging
import random
import time
from pathlib import Path

import numpy as np
import pytest

from core.utils import (
    SeedBundle,
    Timer,
    config_hash,
    derive_seed,
    file_sha256,
    library_versions,
    log_context,
    seed_everything,
    timed,
)
from core.utils.log import JsonFormatter

# --- seeding ---


def test_derive_seed_is_stable_and_label_sensitive() -> None:
    assert derive_seed(42, "a") == derive_seed(42, "a")
    assert derive_seed(42, "a") != derive_seed(42, "b")
    assert derive_seed(42, "a") != derive_seed(43, "a")
    assert 0 <= derive_seed(42, "a") < 2**32


def test_seed_everything_reproduces_global_streams() -> None:
    seed_everything(7)
    first = (random.random(), np.random.rand())
    seed_everything(7)
    assert (random.random(), np.random.rand()) == first


def test_seed_bundle_subseeds_are_distinct() -> None:
    b = SeedBundle.from_base(1)
    subs = [b.numpy, b.python, b.simulator, b.transpiler, b.optimizer, b.sampler]
    assert len(set(subs)) == len(subs)
    assert b.rng().integers(1_000_000) == SeedBundle.from_base(1).rng().integers(1_000_000)


@pytest.mark.parametrize("bad", [-1, 2**32])
def test_seed_everything_rejects_out_of_range(bad: int) -> None:
    with pytest.raises(ValueError):
        seed_everything(bad)


# --- timing ---


def test_timer_measures_and_freezes() -> None:
    with Timer() as t:
        time.sleep(0.01)
    elapsed = t.elapsed_s
    assert elapsed >= 0.009
    assert t.elapsed_s == elapsed


def test_timer_unstarted_raises() -> None:
    with pytest.raises(RuntimeError):
        _ = Timer().elapsed_s


def test_timed_decorator() -> None:
    result, elapsed = timed(lambda x: x * 2)(21)
    assert result == 42
    assert elapsed >= 0


# --- hashing ---


def test_config_hash_ignores_key_order() -> None:
    assert config_hash({"a": 1, "b": [1, 2]}) == config_hash({"b": [1, 2], "a": 1})
    assert config_hash({"a": 1}) != config_hash({"a": 2})
    assert len(config_hash({"a": 1})) == 16


def test_config_hash_handles_numpy_and_sets() -> None:
    assert config_hash({"x": np.array([1, 2])}) == config_hash({"x": [1, 2]})
    assert config_hash({"s": {3, 1}}) == config_hash({"s": [1, 3]})


def test_file_sha256(tmp_path: Path) -> None:
    f = tmp_path / "x.txt"
    f.write_bytes(b"abc")
    assert file_sha256(f) == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


def test_library_versions_reports_python_and_missing() -> None:
    v = library_versions(["definitely-not-installed-pkg"])
    assert v["python"]
    assert v["definitely-not-installed-pkg"] is None


# --- logging ---


def test_json_formatter_includes_context_and_extras() -> None:
    record = logging.makeLogRecord({"msg": "hello", "levelname": "INFO", "name": "t", "iter": 3})
    with log_context(run_id="run_1"):
        payload = json.loads(JsonFormatter().format(record))
    assert payload["msg"] == "hello"
    assert payload["run_id"] == "run_1"
    assert payload["iter"] == 3
    assert "run_id" not in json.loads(JsonFormatter().format(record))
