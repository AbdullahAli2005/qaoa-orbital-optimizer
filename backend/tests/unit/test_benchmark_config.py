from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import REPO_ROOT
from core.benchmark.config import ExperimentConfig, SolverSpec, load_config

BASE = {
    "name": "t",
    "instances": [
        {"kind": "synthetic", "problem": "vertex_cover", "family": "erdos_renyi", "sizes": [6]}
    ],
    "solvers": [{"name": "cpsat"}],
}


def cfg(**overrides: object) -> ExperimentConfig:
    return ExperimentConfig.model_validate({**BASE, **overrides})


@pytest.mark.parametrize(
    "path", sorted((REPO_ROOT / "configs" / "experiments").glob("*.yaml")), ids=lambda p: p.stem
)
def test_shipped_experiment_configs_validate(path: Path) -> None:
    config, text = load_config(path)
    assert config.name == path.stem and text
    assert config.variants()


def test_validation_errors() -> None:
    with pytest.raises(ValidationError, match="slug"):
        cfg(name="Bad Name")
    with pytest.raises(ValidationError):
        cfg(instances=[{"kind": "nope"}])
    with pytest.raises(ValidationError):
        cfg(solvers=[{"name": "qaoa", "grid": {"p": []}}])
    with pytest.raises(ValidationError, match="duplicate solver labels"):
        cfg(solvers=[{"name": "qaoa", "label": "same", "grid": {"p": [1, 2]}}])
    with pytest.raises(ValidationError):
        cfg(typo_field=1)


def test_grid_variants_labels_and_dotted_keys() -> None:
    spec = SolverSpec(
        name="qaoa",
        label="q{p}-e{noise_p2}",
        config={"backend": "aer_noisy", "noise": {"p1": 0.001}},
        grid={"p": [1, 2], "noise.p2": [0.0, 0.01]},
    )
    variants = spec.variants()
    assert {v.label for v in variants} == {"q1-e0.0", "q1-e0.01", "q2-e0.0", "q2-e0.01"}
    chosen = next(v for v in variants if v.params == {"noise.p2": 0.01, "p": 1})
    assert chosen.label == "q1-e0.01"
    assert chosen.config == {"backend": "aer_noisy", "noise": {"p1": 0.001, "p2": 0.01}, "p": 1}
    plain = SolverSpec(name="qaoa", grid={"p": [3]}).variants()
    assert plain[0].label == "qaoa-p3"
    assert SolverSpec(name="cpsat").variants()[0].label == "cpsat"


def test_config_hash_tracks_only_result_relevant_fields() -> None:
    base = cfg()
    assert base.config_hash() == cfg(description="changed").config_hash()
    assert base.config_hash() == cfg(report={"group_by": ["solver_label"]}).config_hash()
    assert base.config_hash() == cfg(options={"workers": 16}).config_hash()
    assert base.config_hash() != cfg(seeds=[0, 1]).config_hash()
    assert base.config_hash() != cfg(options={"timeout_s": 5}).config_hash()


def test_integer_graph_params_stay_integers() -> None:
    c = cfg(
        instances=[
            {
                "kind": "synthetic",
                "problem": "max_independent_set",
                "family": "regular",
                "sizes": [8],
                "params": {"d": 3},
            }
        ]
    )
    assert isinstance(c.instances[0].params["d"], int)  # type: ignore[union-attr]
