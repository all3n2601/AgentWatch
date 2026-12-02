import type { DashboardData } from "./experiment-schema";
import type { Role } from "./identity-api";
import type { LiveApiResult } from "./live-api";
import type { LiveRunPage } from "./live-api-schema";
import { liveRunSummaries } from "./live-feed-data";
import { canReadSavedHistory } from "./saved-history-access";
import {
  liveRow,
  savedRow,
  type LiveRunsResult,
  type RunsPageData,
  type RunsQuery,
} from "./runs-page";

export type RunsPageDeps = {
  runPage: (before?: number) => Promise<LiveApiResult<LiveRunPage>>;
  loadExperiments: () => Promise<DashboardData>;
};

async function loadLiveRows(
  deps: RunsPageDeps,
  query: RunsQuery,
): Promise<LiveRunsResult> {
  if (query.liveBeforeError)
    return { status: "unavailable", reason: query.liveBeforeError };
  const result = await deps.runPage(query.liveBefore ?? undefined);
  return result.ok
    ? {
        status: "ready",
        rows: liveRunSummaries(result.data).map(liveRow),
        nextCursor: result.data.next_cursor,
      }
    : { status: "unavailable", reason: result.message };
}

/**
 * The first page of saved history and one page of live runs, read together. An enterprise
 * member gets live runs only: saved history is platform research data (the worker refuses it
 * and the local-file fallback must not stand in for it), so the page says it does not apply
 * rather than showing an empty history.
 */
export async function loadRunsPageWith(
  deps: RunsPageDeps,
  query: RunsQuery,
  role: Role,
  /** A platform admin's validated enterprise filter (`enterpriseScopeFor`), if any. */
  enterprise?: string,
): Promise<RunsPageData> {
  if (!canReadSavedHistory(role))
    return {
      saved: { rows: [], source: "restricted", warnings: [], nextCursor: null },
      live: await loadLiveRows(deps, query),
      liveBefore: query.liveBefore,
    };
  // Saved project history has no enterprise and the worker cannot filter it, so under any
  // enterprise filter (including `unassigned`, which names live runs by platform principals)
  // it is left out rather than mixed in, and the page says so.
  if (enterprise !== undefined)
    return {
      saved: {
        rows: [],
        source: "filtered_out",
        warnings: [],
        nextCursor: null,
      },
      live: await loadLiveRows(deps, query),
      liveBefore: query.liveBefore,
    };
  const [history, live] = await Promise.all([
    deps.loadExperiments(),
    loadLiveRows(deps, query),
  ]);
  return {
    saved: {
      rows: history.experiments.map(savedRow),
      source: history.source ?? "local",
      warnings: history.warnings,
      nextCursor: history.nextCursor ?? null,
    },
    live,
    liveBefore: query.liveBefore,
  };
}
