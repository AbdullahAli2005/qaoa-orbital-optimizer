"""In-process publish/subscribe hub for live progress (B-11).

Producers are worker threads (job runner, benchmark runner); consumers are WebSocket
handlers on the event loop. :meth:`ProgressHub.publish` is thread-safe: it hands messages
to the loop with ``call_soon_threadsafe``.

Each topic (``run:<id>``, ``benchmark:<id>``) keeps a small replay buffer — the latest
status, the last progress messages and the terminal ``done`` message — so a client that
connects late (or reconnects) immediately sees the current state.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from typing import Any

REPLAY_PROGRESS = 200
TERMINAL = "done"


class _Topic:
    __slots__ = ("done", "progress", "status", "subscribers")

    def __init__(self) -> None:
        self.status: dict[str, Any] | None = None
        self.progress: deque[dict[str, Any]] = deque(maxlen=REPLAY_PROGRESS)
        self.done: dict[str, Any] | None = None
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def replay(self) -> list[dict[str, Any]]:
        out = [self.status] if self.status else []
        out += list(self.progress)
        if self.done:
            out.append(self.done)
        return out


class ProgressHub:
    def __init__(self) -> None:
        self._topics: dict[str, _Topic] = {}
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def _topic(self, name: str) -> _Topic:
        with self._lock:
            return self._topics.setdefault(name, _Topic())

    def publish(self, topic: str, message: dict[str, Any]) -> None:
        """Record ``message`` for replay and deliver it to current subscribers (any thread)."""
        t = self._topic(topic)
        with self._lock:
            kind = message.get("type")
            if kind == "status":
                t.status = message
            elif kind == TERMINAL:
                t.done = message
            else:
                t.progress.append(message)
            subscribers = list(t.subscribers)
        loop = self._loop
        if loop is None or loop.is_closed() or not subscribers:
            return
        for queue in subscribers:
            try:
                loop.call_soon_threadsafe(queue.put_nowait, message)
            except RuntimeError:  # loop shutting down
                return

    def subscribe(self, topic: str) -> tuple[asyncio.Queue[dict[str, Any]], list[dict[str, Any]]]:
        """New queue for ``topic`` plus the replay of what happened so far."""
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        t = self._topic(topic)
        with self._lock:
            t.subscribers.add(queue)
            replay = t.replay()
        return queue, replay

    def unsubscribe(self, topic: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        with self._lock:
            t = self._topics.get(topic)
            if t is not None:
                t.subscribers.discard(queue)

    def is_done(self, topic: str) -> bool:
        with self._lock:
            t = self._topics.get(topic)
            return bool(t and t.done)
