import "server-only";
import { serverLiveApi } from "./experiments";
import {
  liveLoadKey,
  loadLiveOverviewWith,
  shareInFlightLoad,
  type InFlightLoads,
  type LiveOverviewLoad,
  type LiveOverviewRequest,
} from "./live-overview-load-core";

/** Per server process; entries live only while their load is running. */
const inFlightLoads: InFlightLoads = new Map();

/**
 * The enterprise Home's data. `enterprise` is the scope `homeAudience` validated (a platform
 * admin's choice; undefined for a member, whom the worker pins to their own enterprise). The
 * session is forwarded on every call, so the worker enforces tenancy. `userId` is the verified
 * session's user: concurrent identical requests by the same user for the same scope and group
 * share one load, and no load is ever shared across users or scopes.
 */
export function loadLiveOverview(
  userId: string,
  enterprise: string | undefined,
  request: LiveOverviewRequest,
): Promise<LiveOverviewLoad> {
  const key = liveLoadKey({
    userId,
    enterprise,
    model: request.model,
    unlabelled: request.unlabelled ?? false,
  });
  return shareInFlightLoad(inFlightLoads, key, () => {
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
  });
}
