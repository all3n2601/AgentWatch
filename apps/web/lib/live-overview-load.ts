import "server-only";
import { serverLiveApi } from "./experiments";
import {
  createLiveHomeGate,
  homeCooldownMs,
  type LiveOverviewLoad,
  type LiveOverviewRequest,
} from "./live-overview-load-core";

/**
 * Per server process. `AGENTWATCH_HOME_COOLDOWN_SECONDS` sets how long a successful load is
 * reused for the same user, scope and group (default 5; 0 turns the reuse off).
 */
const gate = createLiveHomeGate({
  nowMs: () => performance.now(),
  cooldownMs: homeCooldownMs(process.env.AGENTWATCH_HOME_COOLDOWN_SECONDS),
});

/**
 * The enterprise Home's data. `enterprise` is the scope `homeAudience` validated (a platform
 * admin's choice; undefined for a member, whom the worker pins to their own enterprise). The
 * session is forwarded on every call, so the worker enforces tenancy. `userId` is the verified
 * session's user: the page has already re-checked the session (`requirePageSession`) before
 * calling this, so a revoked session never reaches the short reuse window. A user runs one
 * load at a time; a request that cannot share it comes back `busy` without any worker read.
 */
export function loadLiveOverview(
  userId: string,
  enterprise: string | undefined,
  request: LiveOverviewRequest,
): Promise<LiveOverviewLoad> {
  return gate.load({ userId, enterprise }, request, () => {
    const api = serverLiveApi(enterprise);
    return {
      runPage: () => api.runPage(),
      runCounts: () => api.runStateCounts(),
      // The snapshot's steps and gaps come from the service, so one record is enough.
      snapshot: (runId) => api.runSnapshot(runId, 0, { limit: 1 }),
      attributions: (runId) => api.attributions(runId),
    };
  });
}
