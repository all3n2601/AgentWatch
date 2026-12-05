import { liveGet, LIVE_API_TIMEOUT_MS, type LiveApiResult } from "./live-api";
import {
  pathReportSchema,
  slowRunReportSchema,
  type PathReportData,
  type SlowRunReportData,
} from "./run-analysis-schema";

// Reads the worker's run analyses (`/v1/live/analysis`). The base URL and fetch are passed in
// so the server keeps its configuration and tests can substitute the transport.

/** The worker's limit on a task or model server id (`IDENTIFIER_LENGTH`). */
export const MAX_ANALYSIS_IDENTIFIER_LENGTH = 128;

/**
 * A task or model server id the worker would accept: 1 to 128 characters, not blank and free
 * of control characters. Anything else is dropped before a request is made.
 */
export function analysisIdentifier(value: unknown): string | undefined {
  if (typeof value !== "string") return undefined;
  if (value.length > MAX_ANALYSIS_IDENTIFIER_LENGTH || value.trim() === "")
    return undefined;
  return [...value].some((char) => {
    const code = char.charCodeAt(0);
    return code < 0x20 || code === 0x7f;
  })
    ? undefined
    : value;
}

export function createAnalysisApi(
  analysisUrl: string,
  {
    fetchImpl = fetch,
    timeoutMs = LIVE_API_TIMEOUT_MS,
    enterprise,
  }: {
    fetchImpl?: typeof fetch;
    timeoutMs?: number;
    /** A platform admin's validated scope; the worker pins members to their enterprise. */
    enterprise?: string;
  } = {},
) {
  const query = (params: Record<string, string | undefined>) => {
    const search = new URLSearchParams();
    for (const [name, value] of Object.entries({ ...params, enterprise }))
      if (value !== undefined) search.set(name, value);
    const text = search.toString();
    return text ? `?${text}` : "";
  };
  return {
    /** Unusually slow ended runs in the scope and where their extra seconds went. */
    slowRuns(signal?: AbortSignal): Promise<LiveApiResult<SlowRunReportData>> {
      return liveGet(
        `${analysisUrl}/slow-runs${query({})}`,
        slowRunReportSchema,
        {
          fetchImpl,
          timeoutMs,
          signal,
        },
      );
    },
    /** The scope's tasks and, for `task`, its passed and failed step paths side by side. */
    paths(
      task?: string,
      modelServer?: string,
      signal?: AbortSignal,
    ): Promise<LiveApiResult<PathReportData>> {
      return liveGet(
        `${analysisUrl}/paths${query({ task, model_server: modelServer })}`,
        pathReportSchema,
        { fetchImpl, timeoutMs, signal },
      );
    },
  };
}
export type AnalysisApi = ReturnType<typeof createAnalysisApi>;
