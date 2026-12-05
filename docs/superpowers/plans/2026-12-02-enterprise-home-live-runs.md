# Enterprise Home on live runs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** An enterprise member's Home shows their own recorded live runs grouped by the `model` label the SDK sends, in the Model Overview layout, with everything a live run cannot supply shown as unavailable.

**Architecture:** Web-side only; no worker change or migration. One pure view-model module turns the newest page of live runs, a bounded set of run snapshots and their attribution pages into a `LiveOverview`; a loader fetches those through `serverLiveApi` (the worker enforces tenancy) with bounded concurrency and per-section failure; Home renders it for members, and for a platform admin who selects an enterprise (the dataset Home is unchanged when no enterprise is selected). Existing helpers are reused, not copied.

**Tech Stack:** Next.js 16 Server Components, zod, node:test, Playwright. Reuses `lib/live-api.ts`, `lib/live-snapshot.ts`, `lib/live-status.ts`, `lib/unified-runs.ts`, `lib/attribution-view.ts`, `lib/model-overview.ts` (`modelDisplayName`, `addCounts`, `sum` exported), `components/model-overview.tsx` panels.

**Spec:** `docs/superpowers/specs/2026-12-02-enterprise-accounts-design.md` ("Enterprise Home (their own models)"). Builds on PR 3 (`RunCreate.model`, SDK) and PR 2 (role-aware Home, enterprise selector `?enterprise=`, `serverLiveApi(enterprise?)`).

**Branch:** `feature/enterprise-home-live-runs`, stacked on the unmerged `feature/enterprise-sdk-download`. Merge order: PR 1, 2, 3, then this.

## Global Constraints

- Scope of data (stated on the page, never "all runs"): the newest 50 live runs of the viewer's scope (one `GET /v1/live/runs` page, `LIVE_RUN_LIST_LIMIT`); step-level figures come from the newest 20 runs of the selected group only (snapshots fetched with `limit=1`, concurrency 4, each bounded by the existing live-API timeout). Counts from the list cover all 50; step-level figures say how many runs they cover.
- Grouping key is `registration.model`; runs without a label form a first-class group "No model recorded" (never merged into another model, never guessed, never excluded). Display names use `modelDisplayName`; the raw label is always available (title/tooltip or text).
- No fabricated or borrowed values. A figure a live run cannot supply is `Unavailable` with a stated reason, not 0 and not filled from the dataset: "Largest observed slowdown" (no clean-replay baseline), pass/fail outcomes (live has only run state: show completed / failed / cancelled / in progress separately and never relabel completed as passed), learned-model attribution (unless the attribution page reports it promoted and a reading exists — then show it labelled as the model, otherwise unavailable), excess-wait stage counts for model and retrieval steps (the `rules-v1` baseline can only name `cpu_sandbox`: show it as "rule baseline" with `rulesCoverageNote`, not as a measured per-stage count). Host telemetry coverage uses the attribution `telemetry_status` over the steps that have an attribution row and says that denominator; while attributions are pending or failed it is unavailable.
- Reuse calculations from the helpers named above; add no second implementation of step totals, run outcome, state grouping or attribution row handling. Anything exported from `model-overview.ts` for reuse must not change the dataset Home's output (its tests stay green untouched).
- Tenancy: every worker read goes through `serverLiveApi` (session forwarded). The `enterprise` scope is accepted only from a platform admin through `parseEnterpriseScope`; a member's value is ignored. A run outside scope is simply absent; never substitute another run for a missing one.
- Home for a member and for an admin with a scope: no assistant rail, no dataset release wording ("release", hashes, "Recorded in ..., not live traffic" legend), no campus scene claims that treat unavailable figures as measured; if the campus scene cannot render an explicit unavailable stage state without changing the dataset path, omit it for live Home and say so in the PR. Admin without a scope: unchanged dataset Home.
- Loading, empty ("No runs recorded yet": point to Settings > SDK keys and SDK), partial-failure and worker-unavailable states are distinct. Server-rendered; no polling in this PR (a manual refresh/`router.refresh` only if the existing pattern offers it). 360-390/768/1280, 200% zoom, 44px targets, no page-level horizontal overflow, semantic headings, tables/lists accessible; no new dependencies; docs and checklist updated honestly; no Claude/Anthropic attribution in commits.
- Update the copy that PR 3 deliberately kept neutral (Ruling R20): the SDK tab, `packages/sdk-python/examples/record_run.py` (and its byte-identical copy in `apps/web/lib/sdk-snippets.ts`), `packages/sdk-python/README.md`, `docs/live-ingestion.md` may now say the label groups runs on Home and unlabelled runs show as "No model recorded". Keep the drift test green.

## Review Focus

- A member with zero runs, only unlabelled runs, one model, and many models (including a label that equals "none", has spaces or unusual Unicode that `ModelLabel` allows): grouping, switcher links and `?model=` handling never collide or break (use a dedicated param for the unlabelled group, not a reserved label value).
- Mixed run states (queued/running/completed/failed/cancelled), an unfinished run after revocation, a run with zero steps, a 1000-step run: counts add up, nothing divides by zero, nothing renders NaN/Infinity, 0 is only shown when 0 was measured.
- Cross-tenant: a forged `?enterprise=` or `?model=` by a member changes nothing; a second enterprise's runs never appear; admin scope `unassigned` and a UUID work; invalid scope is ignored.
- Worker slow or failing: list failure -> unavailable page; snapshot or attribution failures degrade only their sections with a visible note; no unhandled rejection; total wall time bounded.
- The page must not claim "across all runs" or imply the sample is complete; the dataset-only wording must not appear.

---

### Task 1: Live overview view-model and schema

**Files:**
- Create: `apps/web/lib/live-overview.ts` (pure), `apps/web/tests/live-overview.test.ts`
- Modify: `apps/web/lib/live-api-schema.ts` (declare `model: z.string().nullable().optional()` on `registrationSchema`), `apps/web/lib/model-overview.ts` (export `addCounts`, `sum` only if needed; no behaviour change), `apps/web/tests/live-fixtures.ts` (`registration({model})`, helpers for steps), `apps/web/lib/routes.ts` (`routes.overview` keeps the dataset behaviour; add `routes.liveOverview({model?, unlabelled?, enterprise?})`)

**Interfaces:**
- Produces:
  - `type Unavailable = { available: false; reason: string }`; `type Measured<T> = { available: true; value: T }`.
  - `type LiveModelGroup = { key: string; label: string | null; displayName: string; runs: number }` (`label: null` is "No model recorded"; `key` is stable and only used internally/for the switcher, never parsed from user input).
  - `type LiveOverview = { scope: { runsListed: number; listLimit: number; stepRunsCovered: number; stepRunLimit: number; newestRecordedAt: string | null }; groups: LiveModelGroup[]; selected: LiveModelGroup; states: { inProgress: number; completed: number; failed: number; cancelled: number }; steps: Measured<{ total: number; byType: {id: string; label: string; value: number}[]; byState: {id: string; label: string; value: number}[]; queueSeconds: number; executionSeconds: number }> | Unavailable; telemetry: Measured<{ present: number; of: number }> | Unavailable; ruleBaseline: Measured<{ cpuSandbox: number; none: number; of: number; version: string; note: string }> | Unavailable; learnedModel: Measured<{ state: string }> | Unavailable; slowdown: Unavailable; outcomes: Unavailable /* pass/fail not recorded by live runs */ }`.
  - `buildLiveOverview(input: { runs: RunSummary[]; listLimit: number; selectedKey?: string | "unlabelled"; snapshots: Map<string, LiveRunView | "failed">; attributions: Map<string, AttributionPageData | "failed"> }): LiveOverview | null` (null when `runs` is empty). `selectLiveGroup(runs: RunSummary[], requested: {model?: string; unlabelled?: boolean}): {groups: LiveModelGroup[]; selected: LiveModelGroup} | null` picks the requested group, else the group with the most runs, ties broken by newest run then label.
- Consumes: `RunSummary`, `readRunSnapshot`/`LiveRunView`, `stepTotals`, `runOutcome`/`stateGroup`, `attributionRow`/`rulesCoverageNote`, `modelDisplayName` from the named existing modules.

- [ ] **Step 1: Write failing tests** (`live-overview.test.ts`): `groups runs by registration.model with an unlabelled group that is never merged`; `a label equal to "none" or containing spaces or unicode is its own group and selectable`; `selection falls back to the largest group and ignores an unknown requested label`; `state counts add up to runs listed and in-progress is counted separately from completed`; `steps are summed only over the snapshots that loaded and stepRunsCovered says how many`; `a failed snapshot degrades to an honest count, not zero steps`; `empty list returns null`; `a run with zero steps contributes zero steps without NaN`; `slowdown and outcomes are always Unavailable with a reason`; `telemetry is unavailable until at least one attribution row exists, and its denominator is the rows, not the steps`; `rule baseline reports version and cpu_sandbox vs none and carries rulesCoverageNote text`; `learned model is unavailable unless the attribution page reports it promoted`; `no value is ever NaN or Infinity` (property-style loop over small generated inputs).
- [ ] **Step 2: Run `pnpm --filter @agentwatch/web test`; expect FAIL.** Implement per Interfaces.
- [ ] **Step 3: lint, typecheck, test; expect PASS.** Commit `feature: summarise live runs by model for the enterprise Home`.

### Task 2: Loader and Home page

**Files:**
- Create: `apps/web/lib/live-overview-load-core.ts` (injectable `loadLiveOverviewWith(deps, request)` with bounded concurrency and per-section failure), `apps/web/lib/live-overview-load.ts` (server binding using `serverLiveApi`), `apps/web/components/pages/home/live-home.tsx` (server component) and small client-free subcomponents in the same folder as needed (switcher, scope line, panels reusing `components/model-overview.tsx` building blocks), `apps/web/tests/live-overview-load.test.ts`
- Modify: `apps/web/app/(workspace)/page.tsx` (members -> `LiveHome`; platform admin with a valid `?enterprise=` -> `LiveHome` for that scope; otherwise unchanged dataset Home), `apps/web/components/pages/home/member-home.tsx` (delete or keep only the empty-state piece reused by `LiveHome`), `apps/web/components/model-overview.tsx` only to extract reusable presentational panels without changing dataset output, `apps/web/lib/routes.ts`, metadata title for the live Home

**Interfaces:**
- Consumes: Task 1; `serverLiveApi(enterprise?)`, `requirePageSession`, role/scope helpers from PR 2 (`parseEnterpriseScope`).
- Produces: `loadLiveOverviewWith(deps: { runPage(): Promise<Result<RunPage>>; snapshot(id): Promise<Result<RunSnapshot>>; attributions(id): Promise<Result<AttributionPage>> }, request: { model?: string; unlabelled?: boolean; listLimit?: number; stepRunLimit?: number; concurrency?: number }): Promise<LiveOverviewLoad>` where `LiveOverviewLoad = { kind: "ready"; overview: LiveOverview; notes: string[] } | { kind: "empty" } | { kind: "unavailable"; message: string }`; `notes` holds visible per-section degradation messages.

- [ ] **Step 1: Failing tests.** `list failure is unavailable, not empty`; `empty list is empty (distinct)`; `only the selected group's newest 20 runs are fetched for steps and attributions` (assert the fake's call log); `concurrency never exceeds 4` (counting fake); `a failing snapshot adds a note and the rest still render`; `member scope ignores a forged enterprise/model param`; `admin with unassigned scope loads unassigned runs`; page-level: member session renders LiveHome, admin without scope renders the dataset Home (assert via the loader seam / guard, as `role-loaders.test.ts` does).
- [ ] **Step 2: Implement** loader and page; panels reuse the dataset Home's presentational pieces (callouts, BarList, donut) with Unavailable rendered as a muted "Unavailable — <reason>" row, never a bar or zero. The scope line reads like "Newest 50 recorded runs in <scope>; step figures cover the newest 20 runs of <model>". Include the model switcher (dedicated query params `model` and `unlabelled=1`), an empty state linking to Settings (SDK and keys) and the SDK page, and a refresh affordance only if an existing pattern exists.
- [ ] **Step 3: Browser check** with the fixture API at 390, 768, 1280 and 200% zoom (member Home with: 3 models + unlabelled, one model, empty, worker down). Record what was checked.
- [ ] **Step 4: lint, typecheck, test, build; expect PASS.** Commit `feature: show the enterprise Home from recorded live runs`.

### Task 3: e2e, docs, copy and real-stack check

**Files:**
- Modify: `apps/web/e2e/fixture-api.ts`, `fixture-control.ts`, `fixture-identity.ts` (model labels, multi-run registration with steps/timings, multi-page list helper), `apps/web/e2e/auth.spec.ts` (replace the member Home placeholder assertion) or new `apps/web/e2e/home-live.spec.ts` added to `AUTH_SPECS` in `playwright.config.ts`
- Modify copy per Global Constraints: `apps/web/components/pages/settings/sdk-panel.tsx`, `packages/sdk-python/examples/record_run.py` + `apps/web/lib/sdk-snippets.ts` (byte-identical), `packages/sdk-python/README.md`, `docs/live-ingestion.md`
- Modify docs: `docs/enterprise-accounts.md` (what Home shows for members, sample bounds, unavailable list), `docs/project-checklist.md` (dated; verified vs open), ADR 0016 cross-link if needed

- [ ] **Step 1: e2e.** Member sees only own runs grouped by model including "No model recorded"; switching models changes the figures; a second enterprise's runs never appear; unavailable rows are labelled; empty member sees the empty state; worker failure shows unavailable; admin with `?enterprise=<id>` sees the live Home while admin without sees the dataset Home; viewports 390/768/1280 and 200% zoom with axe clean; forged `?model=`/`?enterprise=` as a member changes nothing.
- [ ] **Step 2: Real-stack check (required).** Throwaway database, worker in `required` mode, production web build, two enterprises; record runs through the real SDK wheel (`make sdk-wheel`, fresh venv install as in PR 3) with `--model` A, `--model` B and no model, plus a failed or cancelled run if the example supports it; as member of enterprise 1 confirm Home groups exactly its runs, figures match the run pages, other enterprise's runs absent; as admin confirm the selector scopes Home. Record commands, outputs and screenshots (390/768/1280); drop the database and stop servers.
- [ ] **Step 3: Full verification** `pnpm lint`, `typecheck`, `test`, `build`, `pnpm test:e2e`; `uv run pytest` (worker, agent, pipelines/data) with `AGENTWATCH_TEST_DATABASE_URL`, `uv run ruff check .`, `uv lock --check`, `docker compose -f deploy/compose/compose.yaml config --quiet`. Commit `feature: cover the enterprise Home in the browser and document it`. Draft `.superpowers/sdd/<plan>/pr4-description.md` (what, why, shared interfaces: registration schema field, Home routing by role/scope, query params, helper exports, e2e spec/fixture changes; checks run and viewports checked; limitations stated plainly: newest-N sample, no polling, no pass/fail, campus scene decision, no worker aggregate, cost of snapshot reads; no attribution footer).

## Self-review

- Spec coverage: Home for enterprise members from their live runs grouped by `model` with "no model recorded" (T1-T2), unavailable instead of zero or dataset fill (T1, constraints), no duplicated calculations (constraints, T1 consumes existing helpers), admin selector scoping Home (T2), SDK `model` copy now true (T3).
- Deliberate limits: bounded newest-N sample instead of a worker aggregate (a `GET /v1/live/runs/summary` plus an expression index would give exact counts; recorded as a follow-up with the trade-off); no pass/fail outcome because live runs do not record a task result.
