import type { DashboardData } from "./experiment-schema";
import type { Role } from "./identity-api";
import type { LiveApi } from "./live-api";
import { canReadSavedHistory } from "./saved-history-access";
import { savedRow, type RunsPageData, type RunsQuery } from "./runs-page";
import {
  liveListFilter,
  readLivePage,
  type LiveRunsResult,
} from "./runs-live-list";

export type RunsPageDeps = {
  runPage: LiveApi["runPage"];
  loadExperiments: () => Promise<DashboardData>;
};

/** The live page the URL names, searched and state-filtered by the worker. */
async function loadLiveRows(
  deps: RunsPageDeps,
  query: RunsQuery,
): Promise<LiveRunsResult> {
  const filter = liveListFilter(query);
  if (query.liveBeforeError)
    return { status: "unavailable", reason: query.liveBeforeError, filter };
  return readLivePage(deps.runPage, filter, query.liveBefore ?? undefined);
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
