/**
 * WebSocket progress streams with reconnect (F-03).
 *
 * The server replays the current state on (re)connect, so a dropped connection only
 * needs to reconnect; duplicate progress points are de-duplicated by iteration.
 */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { wsUrl } from "./client";
import { keys } from "./hooks";
import type { TracePoint } from "./types";

export type StreamMessage =
  | { type: "status"; status: string }
  | { type: "progress"; iteration?: number; value?: number; elapsed_s?: number; completed?: number; total?: number; last?: unknown }
  | { type: "done"; status: string; error: string | null; result?: Record<string, unknown> }
  | { type: "heartbeat" };

export interface StreamState {
  connected: boolean;
  status: string | null;
  points: TracePoint[];
  progress: { completed: number; total: number } | null;
  done: Extract<StreamMessage, { type: "done" }> | null;
}

const INITIAL: StreamState = { connected: false, status: null, points: [], progress: null, done: null };
const MAX_BACKOFF_MS = 10_000;
const MAX_LIVE_POINTS = 5_000;

export function reduceStream(state: StreamState, msg: StreamMessage): StreamState {
  switch (msg.type) {
    case "status":
      return { ...state, status: msg.status };
    case "progress": {
      if (msg.completed !== undefined && msg.total !== undefined) {
        return { ...state, progress: { completed: msg.completed, total: msg.total } };
      }
      if (msg.iteration === undefined || msg.value === undefined) return state;
      const last = state.points.at(-1);
      if (last && last.iteration >= msg.iteration) return state; // replayed point
      const point = { iteration: msg.iteration, value: msg.value, elapsed_s: msg.elapsed_s ?? 0 };
      return { ...state, points: [...state.points, point].slice(-MAX_LIVE_POINTS) };
    }
    case "done":
      return { ...state, status: msg.status, done: msg };
    default:
      return state;
  }
}

/**
 * Subscribe to `/ws/runs/{id}` or `/ws/benchmarks/{id}`. Pass `enabled=false` once the job
 * is known to be finished to skip the connection.
 */
export function useJobStream(kind: "runs" | "benchmarks", id: string | undefined, enabled = true) {
  const qc = useQueryClient();
  const key = `${kind}:${id ?? ""}`;
  // State is keyed by job so switching ids starts from a clean slate without an effect reset.
  const [keyed, setKeyed] = useState<{ key: string; state: StreamState }>({ key, state: INITIAL });
  const state = keyed.key === key ? keyed.state : INITIAL;

  useEffect(() => {
    if (!id || !enabled || typeof WebSocket === "undefined") return;
    const streamKey = `${kind}:${id}`;
    const setState = (update: (s: StreamState) => StreamState) =>
      setKeyed((prev) => ({ key: streamKey, state: update(prev.key === streamKey ? prev.state : INITIAL) }));
    let socket: WebSocket | null = null;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let attempt = 0;
    let closed = false;

    const connect = () => {
      socket = new WebSocket(wsUrl(`/ws/${kind}/${encodeURIComponent(id)}`));
      socket.onopen = () => {
        attempt = 0;
        setState((s) => ({ ...s, connected: true }));
      };
      socket.onmessage = (event) => {
        let msg: StreamMessage;
        try {
          msg = JSON.parse(String(event.data)) as StreamMessage;
        } catch {
          return;
        }
        setState((s) => reduceStream(s, msg));
        if (msg.type === "status") {
          void qc.invalidateQueries({ queryKey: kind === "runs" ? keys.run(id) : keys.benchmark(id) });
        }
        if (msg.type === "done") {
          closed = true;
          if (kind === "runs") {
            void qc.invalidateQueries({ queryKey: keys.run(id) });
            void qc.invalidateQueries({ queryKey: keys.trace(id) });
            void qc.invalidateQueries({ queryKey: ["distribution", id] });
            void qc.invalidateQueries({ queryKey: ["runs"] });
          } else {
            void qc.invalidateQueries({ queryKey: keys.benchmark(id) });
            void qc.invalidateQueries({ queryKey: ["results", id] });
            void qc.invalidateQueries({ queryKey: keys.rows(id) });
            void qc.invalidateQueries({ queryKey: ["benchmarks"] });
          }
        }
      };
      socket.onclose = (event) => {
        setState((s) => ({ ...s, connected: false }));
        // 4404 = unknown id: do not retry. After "done" the server closes normally.
        if (closed || event.code === 4404) return;
        const delay = Math.min(MAX_BACKOFF_MS, 500 * 2 ** attempt++);
        timer = setTimeout(connect, delay);
      };
    };

    connect();
    return () => {
      closed = true;
      clearTimeout(timer);
      socket?.close();
    };
  }, [kind, id, enabled, qc]);

  return state;
}
