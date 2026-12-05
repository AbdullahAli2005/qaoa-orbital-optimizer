"""WebSocket progress streams (B-11).

``/ws/runs/{id}``:        ``{"type": "status", "status": ...}``,
                          ``{"type": "progress", "iteration", "value", "elapsed_s"}``,
                          ``{"type": "done", "status", "error", "result"}``
``/ws/benchmarks/{id}``:  ``{"type": "status", ...}``,
                          ``{"type": "progress", "completed", "total", "last"}``,
                          ``{"type": "done", "status", "error"}``

On connect the client receives a replay of the current state (latest status, recent
progress, and ``done`` if already finished), then live messages; the server closes the
socket after ``done``. Idle connections get ``{"type": "heartbeat"}`` every 15 s. Unknown
ids close with code 4404. Runs that finished before the server's hub knew them (e.g. after
a restart) are answered from the database.
"""

from __future__ import annotations

import asyncio
import contextlib
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.errors import NotFoundError
from app.services.context import AppContext

router = APIRouter(tags=["ws"])
HEARTBEAT_S = 15.0


async def _stream(
    ws: WebSocket, ctx: AppContext, topic: str, fallback_done: dict[str, Any] | None
) -> None:
    queue, replay = ctx.hub.subscribe(topic)
    try:
        if not replay and fallback_done is not None:
            replay = [fallback_done]
        for message in replay:
            await ws.send_json(message)
            if message.get("type") == "done":
                return
        while True:
            try:
                message = await asyncio.wait_for(queue.get(), timeout=HEARTBEAT_S)
            except TimeoutError:
                await ws.send_json({"type": "heartbeat"})
                continue
            await ws.send_json(message)
            if message.get("type") == "done":
                return
    except WebSocketDisconnect:
        return
    finally:
        ctx.hub.unsubscribe(topic, queue)
        with contextlib.suppress(RuntimeError):
            await ws.close()


@router.websocket("/ws/runs/{run_id}")
async def run_stream(ws: WebSocket, run_id: str) -> None:
    ctx: AppContext = ws.app.state.ctx
    await ws.accept()
    try:
        run = await asyncio.to_thread(ctx.runs.get, run_id)
    except NotFoundError:
        await ws.close(code=4404, reason="run not found")
        return
    fallback = None
    if run.status in ("succeeded", "failed", "timeout", "cancelled"):
        fallback = {
            "type": "done",
            "status": run.status,
            "error": run.error,
            "result": {
                "objective": run.objective,
                "feasible": run.feasible,
                "bitstring": run.bitstring,
                "approx_ratio": run.approx_ratio,
                "success_probability": run.success_prob,
                "wall_time_s": run.wall_time_s,
            },
        }
    await _stream(ws, ctx, f"run:{run_id}", fallback)


@router.websocket("/ws/benchmarks/{benchmark_id}")
async def benchmark_stream(ws: WebSocket, benchmark_id: str) -> None:
    ctx: AppContext = ws.app.state.ctx
    await ws.accept()
    try:
        row = await asyncio.to_thread(ctx.benchmarks.get, benchmark_id)
    except NotFoundError:
        await ws.close(code=4404, reason="benchmark not found")
        return
    fallback = None
    if row.status in ("completed", "failed", "cancelled"):
        fallback = {
            "type": "done",
            "status": row.status,
            "error": row.error,
            "completed": row.n_completed,
            "total": row.n_tasks,
        }
    await _stream(ws, ctx, f"benchmark:{benchmark_id}", fallback)
