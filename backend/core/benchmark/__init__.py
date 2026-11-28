"""Benchmark engine: experiment configs, runner, metrics, optima, aggregation, reporting."""

from core.benchmark.config import ExperimentConfig, load_config
from core.benchmark.runner import BenchmarkResult, plan, run_benchmark
from core.benchmark.storage import BenchmarkStore, RunRecord

__all__ = [
    "BenchmarkResult",
    "BenchmarkStore",
    "ExperimentConfig",
    "RunRecord",
    "load_config",
    "plan",
    "run_benchmark",
]
