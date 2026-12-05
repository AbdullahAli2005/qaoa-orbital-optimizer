"""Experiment profiles: the same study at different statistical scales.

``full`` is the experiment as written (the ARCHITECTURE §8.3 standard: >= 20 instances per
size/problem, >= 5 seeds) and is meant for a workstation or server. ``quick`` subsamples
instances, seeds and sizes and caps optimizer iterations so the whole suite runs in about
an hour on a laptop; its numbers are preliminary.

A profile is a transformation of the config, so the derived experiment has its own name
(``<name>-quick``) and config hash, and its results never mix with the full run's.
"""

from __future__ import annotations

from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from core.benchmark.config import ExperimentConfig

ProfileName = Literal["quick", "full"]
QUANTUM_SOLVERS = {"qaoa", "cvar_qaoa", "warm_start_qaoa"}


class Profile(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: ProfileName
    max_instances_per_group: int | None = None
    max_seeds: int | None = None
    max_qubits: int | None = None
    maxiter_cap: int | None = None
    default_maxiter: int = Field(default=200, description="set on quantum solvers without one")


PROFILES: dict[str, Profile] = {
    "quick": Profile(
        name="quick", max_instances_per_group=8, max_seeds=3, max_qubits=14, maxiter_cap=200
    ),
    "full": Profile(name="full"),
}


def _filter_sizes(spec: dict[str, Any], key: str, max_qubits: int) -> bool:
    """Drop sizes above the cap; False if nothing is left (spec should be removed)."""
    values = spec.get(key)
    if values is None:
        return True
    kept = [v for v in values if v is None or v <= max_qubits]
    spec[key] = kept
    return bool(kept)


def apply_profile(config: ExperimentConfig, profile: Profile | str) -> ExperimentConfig:
    prof = PROFILES[profile] if isinstance(profile, str) else profile
    if prof.name == "full":
        return config
    data = config.model_dump(mode="json")
    data["name"] = f"{config.name}-{prof.name}"
    data["description"] = f"[{prof.name} profile] {config.description}".strip()
    if prof.max_seeds:
        data["seeds"] = data["seeds"][: prof.max_seeds]
    instances = []
    for spec in data["instances"]:
        keep = True
        if prof.max_qubits is not None:
            key = "target_qubits" if spec["kind"] == "p2" else "sizes"
            keep = _filter_sizes(spec, key, prof.max_qubits)
        for seed_key in ("extraction_seeds", "scenario_seeds", "seeds"):
            if prof.max_instances_per_group and spec.get(seed_key):
                spec[seed_key] = spec[seed_key][: max(prof.max_instances_per_group, 1) * 2]
        if spec["kind"] == "library" and prof.max_instances_per_group:
            cap = spec.get("max_per_group") or prof.max_instances_per_group
            spec["max_per_group"] = min(cap, prof.max_instances_per_group)
        if keep:
            instances.append(spec)
    if not instances:
        raise ValueError(f"{config.name}: no instance sizes left under the {prof.name} profile")
    data["instances"] = instances
    for solver in data["solvers"]:
        if prof.max_seeds and solver.get("seeds"):
            solver["seeds"] = solver["seeds"][: prof.max_seeds]
        if solver["name"] in QUANTUM_SOLVERS and prof.maxiter_cap:
            current = solver["config"].get("maxiter", prof.default_maxiter)
            solver["config"]["maxiter"] = min(int(current), prof.maxiter_cap)
    if prof.max_instances_per_group:
        cap = data["options"].get("max_instances_per_group") or prof.max_instances_per_group
        data["options"]["max_instances_per_group"] = min(cap, prof.max_instances_per_group)
    return ExperimentConfig.model_validate(data)


def profile_text(config: ExperimentConfig, source_text: str, profile: str) -> str:
    """YAML for a derived config (stored as the run's config.yaml), noting its origin."""
    if profile == "full":
        return source_text
    body = yaml.safe_dump(config.model_dump(mode="json", exclude_defaults=True), sort_keys=False)
    return f"# Derived by the '{profile}' profile (core/benchmark/profiles.py).\n{body}"
