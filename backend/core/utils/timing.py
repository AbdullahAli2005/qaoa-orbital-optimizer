"""Wall-clock timing helpers based on ``time.perf_counter``."""

from __future__ import annotations

import functools
import time
from collections.abc import Callable
from types import TracebackType
from typing import ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")


class Timer:
    """Context manager measuring elapsed wall time.

    >>> with Timer() as t:
    ...     pass
    >>> t.elapsed_s >= 0
    True
    """

    def __init__(self) -> None:
        self._start: float | None = None
        self._end: float | None = None

    def __enter__(self) -> Timer:
        self._start = time.perf_counter()
        self._end = None
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self._end = time.perf_counter()

    @property
    def elapsed_s(self) -> float:
        """Elapsed seconds; live while running, frozen after exit."""
        if self._start is None:
            raise RuntimeError("Timer has not been started")
        end = self._end if self._end is not None else time.perf_counter()
        return end - self._start


def timed(func: Callable[P, R]) -> Callable[P, tuple[R, float]]:
    """Decorate ``func`` so it returns ``(result, elapsed_seconds)``."""

    @functools.wraps(func)
    def wrapper(*args: P.args, **kwargs: P.kwargs) -> tuple[R, float]:
        with Timer() as t:
            result = func(*args, **kwargs)
        return result, t.elapsed_s

    return wrapper
