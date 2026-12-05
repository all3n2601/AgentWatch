import type { Role } from "./identity-api";
import {
  loadExperiments,
  loadRequestedRuns,
  serverLiveApi,
} from "./experiments";
import { loadRunViewWith } from "./run-load-core";

/** One run for its own page or summary, as `loadRunViewWith` reads it for this role. */
export const loadRunView = (runId: string, role: Role) =>
  loadRunViewWith(
    {
      liveSnapshot: (id) => serverLiveApi().runSnapshot(id, 0, { limit: 1 }),
      loadExperiments: () => loadExperiments(),
      loadRequestedRuns,
    },
    runId,
    role,
  );
