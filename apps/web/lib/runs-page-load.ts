import "server-only";
import { enterpriseScopeFor } from "./enterprise-scope";
import { loadExperiments, serverLiveApi } from "./experiments";
import type { Role } from "./identity-api";
import type { RunsPageData, RunsQuery } from "./runs-page";
import { loadRunsPageWith } from "./runs-page-load-core";

/**
 * The Runs page's data for this role. `enterprise` is the raw `?enterprise=` value; only a
 * platform admin's validated value reaches the worker.
 */
export function loadRunsPage(
  query: RunsQuery,
  role: Role,
  enterprise?: string,
): Promise<RunsPageData> {
  const scope = enterpriseScopeFor(role, enterprise);
  const api = serverLiveApi(scope);
  return loadRunsPageWith(
    {
      runPage: (before) => api.runPage(before),
      loadExperiments: () => loadExperiments(),
    },
    query,
    role,
    scope,
  ).then((data) => ({ ...data, enterprise: scope }));
}
