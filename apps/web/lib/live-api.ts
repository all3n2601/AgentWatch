import { z } from "zod";
import {
  attributionPageSchema,
  type AttributionPageData,
} from "./attribution-schema";
import {
  LIVE_RUN_STATES,
  MAX_LIVE_CURSOR,
  runPageSchema,
  runSnapshotSchema,
  runStateCountsSchema,
  type LiveRunPage,
  type LiveRunSnapshot,
  type LiveRunState,
  type LiveRunStateCounts,
} from "./live-api-schema";

// Reads the B01 live read API. The base URL and fetch are passed in so route handlers keep
// the server-only configuration and tests can substitute the transport.

/** Covers the service's 3 s lock and 5 s statement timeouts without hanging a poll forever. */
export const LIVE_API_TIMEOUT_MS = 8_000;
export const LIVE_RUN_LIST_LIMIT = 50;
export const LIVE_RECORD_PAGE_LIMIT = 256;
/** Longest live-run search the worker accepts (`MAX_RUN_SEARCH_LENGTH`). */
export const MAX_LIVE_SEARCH_LENGTH = 200;
/** B03's largest attribution page; fewer requests to drain a run of up to 1,000 steps. */
export const ATTRIBUTION_PAGE_LIMIT = 256;

export type LiveApiFailure = {
  kind: "not_found" | "invalid_request" | "unavailable" | "invalid_response";
  message: string;
};
export type LiveApiResult<T> =
  { ok: true; data: T } | ({ ok: false } & LiveApiFailure);

/** HTTP status a web route returns for each failure kind. */
export const failureStatus: Record<LiveApiFailure["kind"], number> = {
  not_found: 404,
  invalid_request: 422,
  unavailable: 503,
  invalid_response: 502,
};

const cursor = z.coerce.number().int().nonnegative().max(MAX_LIVE_CURSOR);
const snapshotQuerySchema = z.object({
  after: cursor.default(0),
  limit: z.coerce
    .number()
    .int()
    .min(1)
    .max(LIVE_RECORD_PAGE_LIMIT)
    .default(LIVE_RECORD_PAGE_LIMIT),
});
/**
 * Filters for the live run list, applied by the worker across the caller's whole scope:
 * `search` matches a run id prefix or the task id or model label; `states` keeps those
 * recorded states. `includeCounts` asks for the scope's total and the filter's matches.
 */
export type LiveRunListFilter = {
  search?: string;
  states?: readonly LiveRunState[];
  includeCounts?: boolean;
};

// The worker refuses control characters (PostgreSQL text cannot hold NUL); refusing them here
// returns a 400 from the web route instead of forwarding a request the worker will reject.
const hasControlCharacter = (value: string) =>
  [...value].some((char) => {
    const code = char.charCodeAt(0);
    return code < 0x20 || code === 0x7f;
  });
const listQuerySchema = z.object({
  before: cursor.positive().optional(),
  q: z
    .string()
    .max(MAX_LIVE_SEARCH_LENGTH)
    .refine((value) => !hasControlCharacter(value))
    .optional(),
  state: z
    .array(z.enum(LIVE_RUN_STATES))
    .max(LIVE_RUN_STATES.length)
    .optional(),
  include_counts: z.literal("true").optional(),
});
const attributionQuerySchema = z.object({
  after: cursor.default(0),
  limit: z.coerce
    .number()
    .int()
    .min(1)
    .max(ATTRIBUTION_PAGE_LIMIT)
    .default(ATTRIBUTION_PAGE_LIMIT),
});

const present = (params: URLSearchParams, names: string[]) =>
  Object.fromEntries(
    names.flatMap((name) => {
      const value = params.get(name);
      return value === null || value === "" ? [] : [[name, value]];
    }),
  );

export function parseSnapshotQuery(params: URLSearchParams) {
  return snapshotQuerySchema.safeParse(present(params, ["after", "limit"]));
}
export function parseAttributionQuery(params: URLSearchParams) {
  return attributionQuerySchema.safeParse(present(params, ["after", "limit"]));
}
/** A run-list request's cursor and filters, validated before they reach the worker. */
export function parseListQuery(params: URLSearchParams) {
  const states = params.getAll("state");
  const parsed = listQuerySchema.safeParse({
    ...present(params, ["before", "q", "include_counts"]),
    ...(states.length > 0 ? { state: states } : {}),
  });
  if (!parsed.success) return parsed;
  const { before, q, state, include_counts } = parsed.data;
  const filter: LiveRunListFilter = {
    search: q,
    states: state,
    includeCounts: include_counts === "true",
  };
  return { success: true as const, data: { before, filter } };
}
export const isLiveRunId = (value: string) => z.uuid().safeParse(value).success;

const failureKinds = Object.keys(failureStatus) as LiveApiFailure["kind"][];
const routeErrorSchema = z.object({
  error: z.string(),
  kind: z.enum(failureKinds),
});

function statusFailure(status: number): LiveApiFailure {
  if (status === 404)
    return { kind: "not_found", message: "The live API has no such run." };
  if (status === 400 || status === 422)
    return {
      kind: "invalid_request",
      message: "The live API rejected the request parameters.",
    };
  return {
    kind: "unavailable",
    message: `The live API responded with HTTP ${status}.`,
  };
}

/** Prefers the failure a web route already classified; B01 errors are mapped by status. */
async function failureOf(response: Response): Promise<LiveApiFailure> {
  try {
    const routed = routeErrorSchema.safeParse(await response.json());
    if (routed.success)
      return { kind: routed.data.kind, message: routed.data.error };
  } catch {
    // An unreadable error body is classified by its status alone.
  }
  return statusFailure(response.status);
}

/**
 * One GET of a live API resource at `url`, validated with `schema`. Never throws: a timeout,
 * an unreachable service, an error status or a body that does not match is a failure result.
 */
export async function liveGet<T>(
  url: string,
  schema: z.ZodType<T>,
  {
    fetchImpl = fetch,
    timeoutMs = LIVE_API_TIMEOUT_MS,
    signal,
  }: {
    fetchImpl?: typeof fetch;
    timeoutMs?: number;
    signal?: AbortSignal;
  } = {},
): Promise<LiveApiResult<T>> {
  const timeout = AbortSignal.timeout(timeoutMs);
  let response: Response;
  try {
    response = await fetchImpl(url, {
      cache: "no-store",
      signal: signal ? AbortSignal.any([timeout, signal]) : timeout,
    });
  } catch {
    return {
      ok: false,
      kind: "unavailable",
      message: timeout.aborted
        ? `The live API did not respond within ${timeoutMs / 1000} s.`
        : "The live API could not be reached.",
    };
  }
  if (!response.ok) return { ok: false, ...(await failureOf(response)) };
  let body: unknown;
  try {
    body = await response.json();
  } catch {
    return {
      ok: false,
      kind: "invalid_response",
      message: "The live API returned a body that is not JSON.",
    };
  }
  const parsed = schema.safeParse(body);
  return parsed.success
    ? { ok: true, data: parsed.data }
    : {
        ok: false,
        kind: "invalid_response",
        message: `The live API response does not match live-contracts-v1 (${parsed.error.issues.length} issue${parsed.error.issues.length === 1 ? "" : "s"}).`,
      };
}

/** The query string of one run-list request; the same for the worker and this app's route. */
export function liveListQuery(
  before: number | undefined,
  { search, states = [], includeCounts = false }: LiveRunListFilter,
  enterprise?: string,
): URLSearchParams {
  const query = new URLSearchParams({ limit: String(LIVE_RUN_LIST_LIMIT) });
  if (before !== undefined) query.set("before", String(before));
  if (enterprise !== undefined) query.set("enterprise", enterprise);
  const needle = search?.trim();
  if (needle) query.set("q", needle);
  for (const state of [...new Set(states)].sort()) query.append("state", state);
  if (includeCounts) query.set("include_counts", "true");
  return query;
}

/**
 * A client for the live runs collection at `runsUrl`: B01's `/v1/live/runs` on the server,
 * or this app's `/api/live/runs` routes in the browser, which return the same bodies.
 */
export function createLiveApi(
  runsUrl: string,
  {
    fetchImpl = fetch,
    timeoutMs = LIVE_API_TIMEOUT_MS,
    enterprise,
  }: {
    fetchImpl?: typeof fetch;
    timeoutMs?: number;
    /**
     * Filters the run list to one enterprise or `unassigned`, a platform admin's view; callers
     * pass a value validated by `parseEnterpriseScope`. The worker pins members to their own
     * enterprise and ignores it, so callers do not send it for members.
     */
    enterprise?: string;
  } = {},
) {
  const get = <T>(path: string, schema: z.ZodType<T>, signal?: AbortSignal) =>
    liveGet(`${runsUrl}${path}`, schema, { fetchImpl, timeoutMs, signal });

  return {
    /**
     * One page of live runs, newest first; `before` continues from a previous page read with
     * the same `filter`.
     */
    runPage(
      before?: number,
      signal?: AbortSignal,
      filter: LiveRunListFilter = {},
    ): Promise<LiveApiResult<LiveRunPage>> {
      return get(
        `?${liveListQuery(before, filter, enterprise)}`,
        runPageSchema,
        signal,
      );
    },
    /** The run's current snapshot with one page of records after `after`. */
    runSnapshot(
      runId: string,
      after = 0,
      {
        limit = LIVE_RECORD_PAGE_LIMIT,
        signal,
      }: { limit?: number; signal?: AbortSignal } = {},
    ): Promise<LiveApiResult<LiveRunSnapshot>> {
      const query = new URLSearchParams({
        after: String(after),
        limit: String(limit),
      });
      return get(
        `/${encodeURIComponent(runId)}?${query}`,
        runSnapshotSchema,
        signal,
      );
    },
    /** One page of the run's stored step attributions after `after` (B03), oldest first. */
    attributions(
      runId: string,
      after = 0,
      {
        limit = ATTRIBUTION_PAGE_LIMIT,
        signal,
      }: { limit?: number; signal?: AbortSignal } = {},
    ): Promise<LiveApiResult<AttributionPageData>> {
      const query = new URLSearchParams({
        after: String(after),
        limit: String(limit),
      });
      return get(
        `/${encodeURIComponent(runId)}/attributions?${query}`,
        attributionPageSchema,
        signal,
      );
    },
    /**
     * Every run in the same scope as `runPage` (the `enterprise` filter included), counted by
     * state in one worker statement: all-time totals, not one page.
     */
    runStateCounts(
      signal?: AbortSignal,
    ): Promise<LiveApiResult<LiveRunStateCounts>> {
      const query =
        enterprise === undefined
          ? ""
          : `?${new URLSearchParams({ enterprise })}`;
      return get(`/counts${query}`, runStateCountsSchema, signal);
    },
  };
}
export type LiveApi = ReturnType<typeof createLiveApi>;
