import { liveRunsUrl, loadRequestedRuns } from "./experiments";
import { createLiveApi, isLiveRunId } from "./live-api";
import type { DashboardData } from "./experiment-schema";
import type { RunView } from "./unified-runs";

/**
 * One run for its own page or summary, whichever store holds it: the live API is asked first,
 * then saved history. Null means neither has it; no other run is substituted.
 *
 * `data` is the saved history a saved run's page takes its source and warnings from. It is
 * null for a live run: that page shows neither, so it doesn't wait for saved history, and a
 * failed history read can't add a warning that says nothing about the live run.
 */
export async function loadRunView(
  runId: string,
): Promise<{ view: RunView; data: DashboardData | null } | null> {
  if (!isLiveRunId(runId)) return null;
  const live = await createLiveApi(liveRunsUrl()).runSnapshot(runId, 0, {
    limit: 1,
  });
  if (live.ok)
    return { view: { source: "live", snapshot: live.data }, data: null };
  const data = await loadRequestedRuns([runId]);
  const saved = data.experiments.find((run) => run.run_id === runId);
  return saved ? { view: { source: "saved", run: saved }, data } : null;
}
