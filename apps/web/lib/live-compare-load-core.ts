import { isLiveRunId, type LiveApi } from "./live-api";
import { buildLiveComparePage, type LiveSnapshotRead } from "./live-compare";
import type { ComparePageModel } from "./compare-page";

export type LiveCompareApi = Pick<LiveApi, "runPage" | "runSnapshot">;

async function readSnapshot(
  api: LiveCompareApi,
  id: string,
): Promise<LiveSnapshotRead> {
  // A malformed id never reaches the worker, and no other run is read in its place.
  if (!isLiveRunId(id)) return { status: "not-found" };
  // Only the steps are compared, so one record is enough to read the snapshot.
  const result = await api.runSnapshot(id, 0, { limit: 1 });
  if (result.ok) return { status: "ready", snapshot: result.data };
  if (result.kind === "not_found") return { status: "not-found" };
  return { status: "unavailable", message: result.message };
}

/**
 * The member's Compare page: their newest runs for the pickers and the snapshot of each
 * requested id. The worker scopes both reads to the member's enterprise, so a run of another
 * enterprise answers not found exactly like an unknown id. A failed read is reported as
 * unavailable, never as an empty list or a missing run.
 */
export async function loadLiveComparePageWith(
  api: LiveCompareApi,
  requested: { run?: string; baseline?: string },
): Promise<ComparePageModel> {
  const ids = [
    ...new Set(
      [requested.run, requested.baseline]
        .map((id) => id?.trim())
        .filter((id): id is string => Boolean(id)),
    ),
  ];
  const [page, ...reads] = await Promise.all([
    api.runPage(),
    ...ids.map((id) => readSnapshot(api, id)),
  ]);
  return buildLiveComparePage({
    runs: page.ok ? page.data.runs : null,
    listError: page.ok ? null : page.message,
    requested,
    snapshots: new Map(ids.map((id, index) => [id, reads[index]])),
  });
}
