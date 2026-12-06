import type { Route } from "next";
import type { SelectionParam } from "./runs-page";

/**
 * Every page URL the app links to, in one place. Literal paths are checked by
 * Next's typed routes (`typedRoutes` in next.config.ts); builders with
 * parameters return `Route`, the documented cast for computed hrefs, so a
 * renamed page breaks the typecheck instead of a link.
 */

/** Run page tabs (components/pages/run-detail/run-tabs.tsx). */
export const RUN_TABS = [
  "diagnosis",
  "summary",
  "timeline",
  "agent",
  "resources",
  "evidence",
  // A live run's connection, state and totals; saved runs have no such tab.
  "status",
  // A live run's served step attributions (B03); saved runs have none.
  "attribution",
] as const;
export type RunTab = (typeof RUN_TABS)[number];

/** Dashboard sections that have their own top-level route. */
export const SECTION_PATHS = {
  overview: "/",
  runs: "/runs",
  experiments: "/experiments",
  compare: "/compare",
  quality: "/quality",
  controls: "/controls",
  settings: "/settings",
  live: "/live",
  analysis: "/analysis",
} as const satisfies Record<string, Route>;

export type Section = keyof typeof SECTION_PATHS;

/**
 * The platform admin area (app/(workspace)/admin). Deliberately not in `SECTION_PATHS`, which
 * holds single-segment workspace sections.
 */
export const ADMIN_PATHS = {
  admin: "/admin",
  newEnterprise: "/admin/enterprises/new",
  overview: "/admin/overview",
  users: "/admin/users",
  keys: "/admin/keys",
  health: "/admin/health",
  load: "/admin/load",
  audit: "/admin/audit",
} as const satisfies Record<string, Route>;

/** Pages that work without a session (proxy-core.ts `PUBLIC_PATHS`). */
export const AUTH_PATHS = {
  login: "/login",
  acceptInvite: "/accept-invite",
  resetPassword: "/reset-password",
} as const satisfies Record<string, Route>;

/** Query parameters of the Runs page link; typed from the selection so they cannot drift. */
export type RunsQueryParams = Partial<Record<SelectionParam, string>> & {
  liveBefore?: string;
  /** A platform admin's enterprise filter (lib/enterprise-scope.ts). */
  enterprise?: string;
};

const withQuery = (path: string, query: Record<string, string | undefined>) => {
  const params = new URLSearchParams();
  for (const [key, value] of Object.entries(query))
    if (value) params.set(key, value);
  const search = params.toString();
  return (search ? `${path}?${search}` : path) as Route;
};

export const routes = {
  section: (section: Section): Route => SECTION_PATHS[section],
  overview: (model?: string) => withQuery("/", { model }),
  /**
   * Home for an enterprise's live runs. The unlabelled group has its own flag, so no label
   * value is reserved ("none" is an ordinary label); `unlabelled` wins over `model`.
   * `enterprise` is a platform admin's scope (lib/enterprise-scope.ts).
   */
  liveOverview: ({
    model,
    unlabelled,
    enterprise,
  }: {
    model?: string;
    unlabelled?: boolean;
    enterprise?: string;
  } = {}) =>
    withQuery("/", {
      model: unlabelled ? undefined : model,
      unlabelled: unlabelled ? "1" : undefined,
      enterprise,
    }),
  /**
   * The run analyses page. `task` and `server` choose the "Passed vs failed paths" task and
   * model server (lib/run-analysis-load.ts); `enterprise` is a platform admin's scope.
   */
  analysis: ({
    enterprise,
    task,
    server,
  }: { enterprise?: string; task?: string; server?: string } = {}) =>
    withQuery("/analysis", { enterprise, task, server }),
  /** Settings; `view` opens one of a member's tabs (components/pages/settings/sections.ts). */
  settings: (view?: "account" | "keys" | "sdk") =>
    withQuery("/settings", { view }),
  /** The Runs page: its selection parameters (lib/runs-page.ts) and live-run cursor. */
  runs: (query: RunsQueryParams = {}) => withQuery("/runs", query),
  run: (runId: string, tab?: RunTab) =>
    withQuery(`/runs/${encodeURIComponent(runId)}`, { tab }),
  compare: (run?: string, baseline?: string) =>
    withQuery("/compare", { run, baseline }),
  live: (liveRun?: string, enterprise?: string) =>
    withQuery("/live", { liveRun, enterprise }),
  adminEnterprise: (enterpriseId: string) =>
    `/admin/enterprises/${encodeURIComponent(enterpriseId)}` as Route,
  /** The audit log; `before` is the previous page's `next_cursor` (older events). */
  adminAudit: (before?: number) =>
    withQuery("/admin/audit", {
      before: before === undefined ? undefined : String(before),
    }),
  liveExport: (runId: string) =>
    `/api/live/runs/${encodeURIComponent(runId)}/export`,
};
