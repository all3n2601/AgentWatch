import { z } from "zod";

// A timed check of the worker's readiness route (services/worker/src/agentwatch_worker/app.py):
// `GET /readyz` answers 200 `{"status": "ready"}` when PostgreSQL is reachable and 503
// `{"detail": "Database unavailable"}` when it is not, so one request shows both that the process
// answers and whether its database is reachable. `/healthz` is not used: Cloud Run reserves that
// path and answers 404 from its front end, so the request never reaches the worker there.
// The elapsed time is measured by the web server, on a monotonic clock, so it includes the network
// between the two; it is not the worker's own timing.

export const PROBE_TIMEOUT_MS = 3000;

export type ProbeResult =
  /** Answered 2xx with the body the worker sends. */
  | { state: "ok"; elapsedMs: number }
  /** Answered 503 with the worker's own body: the worker is up but its database is not reachable. */
  | { state: "unavailable"; elapsedMs: number }
  /** Answered, but with another status (a platform 404 or 503, a 500) or a body that is not the worker's. */
  | { state: "unexpected"; elapsedMs: number; httpStatus: number }
  /** No answer inside the timeout, or the connection failed. */
  | { state: "unreachable" };

const READY_BODY = z.object({ status: z.literal("ready") });
const DATABASE_UNAVAILABLE_BODY = z.object({
  detail: z.literal("Database unavailable"),
});

const READINESS_PATH = "/readyz";
const DATABASE_UNAVAILABLE_STATUS = 503;

export async function probeWorker(
  baseUrl: string,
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
    response = await fetchImpl(
      `${baseUrl.replace(/\/+$/, "")}${READINESS_PATH}`,
      {
        cache: "no-store",
        signal: AbortSignal.timeout(timeoutMs),
      },
    );
  } catch {
    return { state: "unreachable" };
  }
  const elapsedMs = Math.max(0, Math.round(clock() - started));
  const unexpected = {
    state: "unexpected" as const,
    elapsedMs,
    httpStatus: response.status,
  };
  // A 503 counts as the worker's database being down only with the worker's own body: Cloud Run
  // answers 503 itself when no instance can take the request, and that says nothing about the
  // database.
  const expected =
    response.status === DATABASE_UNAVAILABLE_STATUS
      ? DATABASE_UNAVAILABLE_BODY
      : response.ok
        ? READY_BODY
        : null;
  if (expected === null) return unexpected;
  try {
    if (!expected.safeParse(await response.json()).success) return unexpected;
  } catch {
    return unexpected;
  }
  return response.ok
    ? { state: "ok", elapsedMs }
    : { state: "unavailable", elapsedMs };
}
