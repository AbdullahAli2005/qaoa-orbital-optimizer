/**
 * Typed API client (F-01). Types are generated from the backend's committed OpenAPI
 * snapshot: `pnpm gen:api` (or `make gen-client`).
 */
import createClient, { type Middleware } from "openapi-fetch";

import { useSettings } from "@/store/settings";

import type { components, paths } from "./schema";

export type Schemas = components["schemas"];

/** RFC 7807 problem details returned by every API error. */
export interface Problem {
  type?: string;
  title?: string;
  status?: number;
  detail?: string;
  errors?: { loc?: (string | number)[]; msg?: string }[];
}

export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem;

  constructor(status: number, problem: Problem) {
    super(problem.detail ?? problem.title ?? `HTTP ${status}`);
    this.name = "ApiError";
    this.status = status;
    this.problem = problem;
  }

  /** One line per invalid field for 422 responses. */
  get fieldErrors(): string[] {
    return (this.problem.errors ?? []).map(
      (e) => `${(e.loc ?? []).filter((p) => p !== "body").join(".")}: ${e.msg ?? "invalid"}`,
    );
  }
}

const apiKeyMiddleware: Middleware = {
  onRequest({ request }) {
    const key = useSettings.getState().apiKey;
    if (key && request.method !== "GET") request.headers.set("X-API-Key", key);
    return request;
  },
};

export const api = createClient<paths>({
  baseUrl: apiBase(),
  // Resolve fetch per call so tests can stub it after the client is created.
  fetch: (input: Request) => globalThis.fetch(input),
});
api.use(apiKeyMiddleware);

/** Unwrap an openapi-fetch result, throwing ApiError on failure. */
export async function unwrap<T>(
  promise: Promise<{ data?: unknown; error?: unknown; response: Response }>,
): Promise<T> {
  const { data, error, response } = await promise;
  if (!response.ok) {
    const problem: Problem =
      error && typeof error === "object" ? (error as Problem) : { detail: String(error ?? "") };
    throw new ApiError(response.status, problem);
  }
  return data as T;
}

/** Raw fetch for non-JSON endpoints (CSV export). */
export async function fetchText(path: string): Promise<string> {
  const res = await globalThis.fetch(new Request(new URL(path, apiBase()).toString()));
  if (!res.ok) throw new ApiError(res.status, { detail: await res.text() });
  return res.text();
}

function apiBase(): string {
  return typeof window === "undefined" ? "http://localhost" : window.location.origin;
}

/** WebSocket URL on the same origin (Vite proxies /ws in dev). */
export function wsUrl(path: string): string {
  const base = new URL(apiBase());
  base.protocol = base.protocol === "https:" ? "wss:" : "ws:";
  base.pathname = path;
  return base.toString();
}
