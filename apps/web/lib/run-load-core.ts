import type { DashboardData } from "./experiment-schema";
import type { Role } from "./identity-api";
import { isLiveRunId, type LiveApiResult } from "./live-api";
import type { LiveRunSnapshot } from "./live-api-schema";
import { canReadSavedHistory, noSavedHistory } from "./saved-history-access";
import type { RunView } from "./unified-runs";

/**
 * A member's run could not be read because the live API failed, which says nothing about whether
 * the run exists. It is thrown, not returned as null, so the page shows the route error and not
 * a 404 for a run that is there.
 */
export class RunUnavailableError extends Error {
  constructor(message: string) {
    super(message);
    this.name = "RunUnavailableError";
  }
}

export type RunLoadDeps = {
  liveSnapshot: (runId: string) => Promise<LiveApiResult<LiveRunSnapshot>>;
  loadExperiments: () => Promise<DashboardData>;
  loadRequestedRuns: (ids: string[]) => Promise<DashboardData>;
};

/**
 * One run for its own page or summary, whichever store holds it: the live API is asked first,
 * then saved history. Null means neither has it; no other run is substituted. An enterprise
 * member's run is read from the live API only, which scopes it to their enterprise: saved
 * history and local artifact files are platform research data and are never consulted. For a
 * member, null means the live API answered not found; any other failure throws
 * `RunUnavailableError`.
 */
export async function loadRunViewWith(
  deps: RunLoadDeps,
  runId: string,
  role: Role,
): Promise<{ view: RunView; data: DashboardData } | null> {
  if (!isLiveRunId(runId)) return null;
  const live = await deps.liveSnapshot(runId);
  if (!canReadSavedHistory(role)) {
    if (live.ok)
      return {
        view: { source: "live", snapshot: live.data },
        data: noSavedHistory(),
      };
    if (live.kind === "not_found") return null;
    throw new RunUnavailableError(live.message);
  }
  // A live run needs no saved-run lookup, and a failed lookup would add a misleading warning.
  const data = live.ok
    ? await deps.loadExperiments()
    : await deps.loadRequestedRuns([runId]);
  if (live.ok) return { view: { source: "live", snapshot: live.data }, data };
  const saved = data.experiments.find((run) => run.run_id === runId);
  return saved ? { view: { source: "saved", run: saved }, data } : null;
}
