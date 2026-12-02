import "server-only";
import { serverLiveApi } from "./experiments";
import {
  loadLiveOverviewWith,
  type LiveOverviewLoad,
  type LiveOverviewRequest,
} from "./live-overview-load-core";

/**
 * The enterprise Home's data. `enterprise` is the scope `homeAudience` validated (a platform
 * admin's choice; undefined for a member, whom the worker pins to their own enterprise). The
 * session is forwarded on every call, so the worker enforces tenancy.
 */
export function loadLiveOverview(
  enterprise: string | undefined,
  request: LiveOverviewRequest,
): Promise<LiveOverviewLoad> {
  const api = serverLiveApi(enterprise);
  return loadLiveOverviewWith(
    {
      runPage: () => api.runPage(),
      // The snapshot's steps and gaps come from the service, so one record is enough.
      snapshot: (runId) => api.runSnapshot(runId, 0, { limit: 1 }),
      attributions: (runId) => api.attributions(runId),
    },
    request,
  );
}
