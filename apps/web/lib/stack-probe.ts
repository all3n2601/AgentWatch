import { z } from "zod";

// A timed check of one of the worker's own health routes (services/worker/src/agentwatch_worker/
// app.py): `GET /healthz` says the process answers, `GET /readyz` says its PostgreSQL database is
// reachable (503 when it is not). The elapsed time is measured by the web server, on a monotonic
// clock, so it includes the network between the two; it is not the worker's own timing.

export const PROBE_TIMEOUT_MS = 3000;

export type ProbeResult =
  /** Answered 2xx with the body the worker sends. */
  | { state: "ok"; elapsedMs: number }
  /** Answered 503: the worker is up but its database is not reachable. */
  | { state: "unavailable"; elapsedMs: number }
  /** Answered, but with another status or a body that is not the worker's. */
  | { state: "unexpected"; elapsedMs: number; httpStatus: number }
  /** No answer inside the timeout, or the connection failed. */
  | { state: "unreachable" };

const BODY = {
  "/healthz": z.object({ status: z.literal("ok") }),
  "/readyz": z.object({ status: z.literal("ready") }),
} as const;

const DATABASE_UNAVAILABLE_STATUS = 503;

export async function probeWorker(
  baseUrl: string,
  path: keyof typeof BODY,
  {
    fetchImpl = fetch,
    timeoutMs = PROBE_TIMEOUT_MS,
    clock = () => performance.now(),
  }: {
    fetchImpl?: typeof fetch;
    timeoutMs?: number;
    clock?: () => number;
  } = {},
): Promise<ProbeResult> {
  const started = clock();
  let response: Response;
  try {
    response = await fetchImpl(`${baseUrl.replace(/\/+$/, "")}${path}`, {
      cache: "no-store",
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    return { state: "unreachable" };
  }
  const elapsedMs = Math.max(0, Math.round(clock() - started));
  if (response.status === DATABASE_UNAVAILABLE_STATUS)
    return { state: "unavailable", elapsedMs };
  const unexpected = {
    state: "unexpected" as const,
    elapsedMs,
    httpStatus: response.status,
  };
  if (!response.ok) return unexpected;
  try {
    return BODY[path].safeParse(await response.json()).success
      ? { state: "ok", elapsedMs }
      : unexpected;
  } catch {
    return unexpected;
  }
}
