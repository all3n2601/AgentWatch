import type { DashboardData } from "./experiment-schema";
import type { Role } from "./identity-api";
import { isLiveRunId, type LiveApiResult } from "./live-api";
import type { LiveRunSnapshot } from "./live-api-schema";
import { canReadSavedHistory, noSavedHistory } from "./saved-history-access";
import type { RunView } from "./unified-runs";

export type RunLoadDeps = {
  liveSnapshot: (runId: string) => Promise<LiveApiResult<LiveRunSnapshot>>;
  loadExperiments: () => Promise<DashboardData>;
  loadRequestedRuns: (ids: string[]) => Promise<DashboardData>;
};

/**
 * One run for its own page or summary, whichever store holds it: the live API is asked first,
 * then saved history. Null means neither has it; no other run is substituted. An enterprise
 * member's run is read from the live API only, which scopes it to their enterprise: saved
 * history and local artifact files are platform research data and are never consulted.
 */
export async function loadRunViewWith(
  deps: RunLoadDeps,
  runId: string,
  role: Role,
): Promise<{ view: RunView; data: DashboardData } | null> {
  if (!isLiveRunId(runId)) return null;
  const live = await deps.liveSnapshot(runId);
  if (!canReadSavedHistory(role))
    return live.ok
      ? {
          view: { source: "live", snapshot: live.data },
          data: noSavedHistory(),
        }
      : null;
  // A live run needs no saved-run lookup, and a failed lookup would add a misleading warning.
  const data = live.ok
    ? await deps.loadExperiments()
    : await deps.loadRequestedRuns([runId]);
  if (live.ok) return { view: { source: "live", snapshot: live.data }, data };
  const saved = data.experiments.find((run) => run.run_id === runId);
  return saved ? { view: { source: "saved", run: saved }, data } : null;
}
