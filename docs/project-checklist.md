# AgentWatch project and testing checklist

Status snapshot: October 2, 2026. This is the current implementation and verification checklist;
[the implementation plan](implementation-plan.md) describes the larger MLOps target.

We have a working local CPU queue profiler, coding test-tool replay, persistent run history,
and an interactive dashboard. The next milestone is live run lifecycle and generalized telemetry
intake. A Docker Qwen3 tool-calling smoke test now invokes the fixed coding experiment;
general live-agent ingestion remains unfinished.

A checked item means the stated work or verification was completed. An unchecked test means it
still needs evidence, even when the corresponding feature exists. The test counts below reflect
completed verification sessions, with the Docker LLM follow-up described separately. No percentage
of project completion is assigned because the remaining ML and infrastructure work is substantial.

## Current working flow

Trusted CPU task or Python test tool → measured worker queue and execution timestamps →
OpenTelemetry JSON spans and CPU samples → validated FastAPI ingestion → PostgreSQL history →
Next.js dashboard with saved-run selection and comparisons.

Current attribution identifies CPU worker capacity contention using a timing threshold. It does
not establish host CPU saturation, provide a calibrated confidence score, or classify GPU and
retrieval bottlenecks. Execution wall time is not pure useful work. The test tool is a trusted
fixture now callable by a local LLM, rather than a secure execution sandbox. The ingestion endpoint accepts
completed CPU/coding experiment evidence rather than OTLP or arbitrary live agent workloads.

## Completed implementation

### Local profiling and experiments

- [x] Monorepo with a Python workspace and a Next.js application.
- [x] Fixed CPU workload with clean baselines and a controlled competing task.
- [x] Python test tool executed in a separate interpreter, with repeatable output checksums.
- [x] Direct measurement of enqueue, worker start, worker finish, and process CPU time.
- [x] Warm-up and repeated baselines with an execution variability check below 15%.
- [x] Versioned CPU queue attribution rule with a baseline-derived threshold.
- [x] OpenTelemetry spans carrying run IDs, step IDs, workload size, timings, and worker events.
- [x] Linux CPU pressure and cgroup v2 readers with a target 250 ms sampling interval.
- [x] Per-window sample summaries and explicit unavailable values on unsupported systems.
- [x] JSON results, JSONL spans/samples, and a standalone HTML experiment report.
- [x] Separate commands for local demos, recording to history, and importing existing evidence.

### Ingestion and persistence

- [x] FastAPI health, database readiness, and generated API documentation.
- [x] Validated completed-run contract covering timestamps, timing breakdown, queue fraction,
  unique step IDs, baseline repeat count, acceptance checks, and finite numeric evidence.
- [x] Span correlation checks tying telemetry to the recorded run and its known steps.
- [x] PostgreSQL run, span, and sample tables with packaged, versioned startup migrations.
- [x] Atomic ingestion with idempotent duplicates and conflicts for changed evidence.
- [x] Telemetry append endpoint for completed runs and their known steps.
- [x] Saved-run listing, individual lookup, and cursor pagination.
- [x] Evidence downloads tied to a saved run UUID.
- [x] Persistent Docker volume for the local PostgreSQL service.
- [x] Three actual experiment runs saved during the most recent implementation session.

### Docker LLM smoke test

Removed 2026-10-20 in PR #27: the single-tool demo (`agentwatch_worker.llm_demo`, `make
demo-llm`/`record-llm`) was replaced by the instrumented agent runner; its Ollama helpers moved
to `agentwatch_worker.ollama`, and the GPU diagnostics now drive the runner. The items below
record what the demo verified; its saved runs remain viewable in the dashboard Agent view.

- [x] Optional Compose profile with digest-pinned Ollama image and persistent model volume.
- [x] Qwen3 1.7B downloaded and executed on Docker CPU with real tool calling.
- [x] Allowlisted `run_tests` dispatcher rejects invented arguments and sends corrective feedback.
- [x] Real tool result returned to the model and followed by a final answer.
- [x] Agent conversation, inference timing/token metrics, and OpenTelemetry inference spans saved.
- [x] Model-invoked coding measurements saved in PostgreSQL and retrievable through the web API.
- [x] Rerun/start/stop commands documented in [the LLM guide](llm-demo.md), which now covers
  the model server for the agent runner.
- [x] Qwen3 agent timeline, inference request metrics, token counts, and expandable conversation
  displayed in a dedicated dashboard Agent view, with spans retained in saved result evidence.
- [x] Optional NVIDIA GPU Compose override and configurable Ollama host port; CPU-only default
  unchanged. Tool loop ran on one RTX 5070 laptop GPU, 2026-10-13, run
  `7afc596d-131f-4ba6-a374-4ffad0ccce01` ([GPU access record](gpu-measurement-access.md)).
- [x] Ollama model placement recorded from `/api/ps` instead of a hard-coded CPU label.
- [ ] Generalized ingestion of arbitrary agent/inference traces beyond this fixed tool loop.
- [ ] Tool execution isolated inside its own container.
- [ ] GPU inference, retrieval tools, agent failures, and longer multi-tool tasks validated.
  Only the fixed tool loop has run on a local laptop GPU; L4/GCP, vLLM, retrieval, failure,
  and multi-tool cases remain. The first request after creating the GPU container took
  53–64 s, and two first requests of later runs took 2.05–2.27 s, for unexplained reasons.
- [x] GPU resource samples recorded by AgentWatch itself (A04). A01 used an `nvidia-smi`
  diagnostic that is not ingested or correlated with steps. 2026-10-24, branch
  `feature/gpu-inference-telemetry` (not yet merged): the runner samples five versioned
  whole-device NVML gauges as live `inference` samples on the run's clock domain. Three real
  RTX 5070 Laptop runs (`a0709063…`, `2f8b2674…`, `3a4e8ce3…`) measured all metrics in every
  round, and the live API stored exactly the journaled samples
  ([A04 record](gpu-measurement-access.md#a04-gpu-and-inference-telemetry-recorded-by-agentwatch-october-24-2026)).
  Tests: `services/worker/tests/test_nvml.py`, `services/agent/tests/test_resources.py`.

### Dashboard

- [x] Tailwind CSS and shadcn/ui components with Recharts visualizations.
- [x] Workspace-wide overview metrics, execution/queue chart by run, and measured resource coverage.
- [x] Resource cards showing GPU and retrieval as awaiting data.
- [x] Trace waterfall aligned to recorded step timestamps.
- [x] Span search, contention filter, evidence drawer, and sortable run-history columns.
- [x] Telemetry coverage and experiment integrity views.
- [x] Saved-run navigation, comparison tables, and observed timing deltas.
- [x] Matching-workload indication and caveat for comparisons with different settings.
- [x] Manual refresh and older-page loading control when history has another page.
- [x] Saved evidence exports and an explicitly labeled local-file fallback if history is unavailable.
- [x] Empty-state instructions and mobile navigation.
- [x] Seven distinct URL pages: overview, runs, traces, agents, resources, compare, settings.
- [x] Custom run navigators and searchable tables replace generic run/comparison dropdowns.
- [x] Recorded-time, workload, and status filters operate on measured history.
- [x] Resources page retrieves saved raw samples and displays actual coverage.
- [x] Browser-persisted density and automatic completed-history refresh settings.
- [x] Requested run links load records outside the first history page; invalid IDs warn visibly.

### Development support

- [x] Makefile commands and guides for demos, ingestion, persistence, and the dashboard.
- [x] Python and web test suites, linting, and web type checking.
- [x] CI configuration includes a PostgreSQL service for integration tests.
- [x] Database integration tests use separate temporary schemas without clearing saved history.

## Completed verification

### Automated tests from the last run

| Area | Passing tests | What is covered |
|---|---:|---|
| Python run contracts | 8 | Valid evidence, invalid timing/fraction, duplicate step IDs, wrong repeat count, contradictory checks, foreign run spans, nonfinite extra values |
| PostgreSQL API | 5 | Idempotent imports, retained history, cursor pagination, readiness, result conflicts, span append/deduplication, transaction rollback, invalid ingestion, artifact lookup |
| CPU queue attribution | 5 | Direct timestamp calculations, small dispatch delays, invalid timestamp order |
| CPU sampler | 5 | Linux file fixtures, window alignment, missing/malformed readings, cgroup path boundaries, counter resets |
| Coding test tool | 3 | Input edge cases, actual subprocess execution, propagated subprocess failure |
| Existing health/runtime scaffolds | 2 | Service health and runtime identity |
| LLM dispatcher | 6 | Tool-result feedback, invalid/missing calls, repeated calls, correction after invented arguments |
| Web evidence schema | 8 | Unavailable vs. zero measurements, invalid fractions/resources, inconsistent timing, missing baseline/status, tool-call preservation, inference metrics, agent spans, invalid optional agent evidence |
| Workspace aggregation | 4 | Separate tool/inference totals, missing token counts, recorded-time scopes, matching comparisons |
| **Total** | **46** | **34 Python tests and 12 web tests** |

- [x] Most recent Python suite passed with PostgreSQL integration tests enabled.
- [x] Most recent web schema suite passed.
- [x] Most recent Python and web lint checks passed.
- [x] Most recent web type checks and optimized production build passed.

Docker LLM follow-up: both published tool loops passed. Latest run
`99ca88a6-41c7-4861-a8d4-54fce55fa58c` measured clean queue time 0.000151 s
and contended queue time 1.094709 s. Dashboard history and its saved evidence download
were verified through the web API. The first attempted model call invented an argument and
was rejected without execution; corrective feedback is now supported and tested.
Both Python (including PostgreSQL) and web test suites were rerun for this follow-up;
web lint/typecheck/build results above remain from the previous UI implementation session.

Agent dashboard follow-up: fresh run `b5ebc2bd-d964-4cee-9a14-000d4a22cef8` passed;
four agent spans were retained in saved evidence and rendered as the measured model/tool timeline.
Expandable tool feedback and navigation back to the coding traces were checked in the browser.
The Agent view was checked at 390 px width with no page-level horizontal overflow.
Python and web tests, web lint, type checks, and production build passed for this integration.

Workspace redesign follow-up: 12 web tests, lint, type checking, and production build passed.
Browser verification covered run search/workload filters, span inspection, saved raw sample coverage,
matching/mismatched comparisons, persistent compact density, and automatic 15-second refresh.
All seven pages were checked at 390 px width; table overflow is contained within its own scroller.
The Python count above remains from the prior integration session; this UI-only change did not rerun it.

The Python run emitted a test-client dependency deprecation warning; the suite passed. Remote CI
execution has not been verified in this session, and passing these checks is not full-system coverage.

### Manual and local integration checks

- [x] CPU-only and coding test-tool demos passed their acceptance checks.
- [x] Seven OpenTelemetry spans from each demo were parsed and checked against their run ID.
- [x] Missing macOS CPU pressure readings appeared as unavailable, not synthetic zero values.
- [x] Search, attribution filters, run switching, evidence panel, waterfall, and telemetry view worked.
- [x] Responsive layout and mobile navigation were inspected in the browser.
- [x] The initial dashboard empty state was inspected before persistent history was added.
- [x] Two local experiments and a new coding run were ingested through the API.
- [x] Re-importing existing runs added no duplicate run, span, or sample records.
- [x] All three saved runs survived both database and API restarts.
- [x] Older-run evidence downloads remained correct after local artifacts were replaced.
- [x] Saved-run comparisons displayed the recorded timing differences.
- [x] History unavailability displayed a local-file fallback and history reconnected afterward.
- [x] Invalid web history cursors and unsupported artifact paths were rejected.
- [x] Browser checks reported no console errors or warnings in the final history view.

These browser and restart checks are manual evidence; they are not yet an automated end-to-end suite.

## Tests still needed for the existing foundation

These can be completed before adding an agent.

### Ingestion and database robustness

- [ ] Parallel identical imports: one saved run, consistent responses, and no duplicate evidence.
- [ ] Parallel conflicting imports: rejected changes with no partial writes or deadlocks.
- [ ] Conflicting sample payloads and sample append retries, including full-batch rollback.
- [ ] Explicit coverage of unknown step references, missing span attributes, timezone errors,
  invalid trace/span IDs, and nonfinite values in standalone telemetry append requests.
- [ ] Bounds and failure behavior for large batches, long metadata, and malformed request bodies.
- [ ] Database failure during reads and writes: correct 503 responses and usable recovery.
- [ ] Connection failures and interrupted publishing: local artifacts retained and retry succeeds.
- [ ] Migration startup from an empty database and simultaneous API startups.
- [ ] A future migration applied over populated history without losing prior evidence.
- [ ] Large history pagination with newly inserted runs, including the dashboard older-page control.
- [ ] Saved downloads during API failure never silently return the newest local file.
- [ ] Backup and restore into a separate database with results, spans, and samples intact.

### Dashboard and contract coverage

- [ ] Automated browser tests for overview → selected run → step evidence → export.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  `apps/web/e2e/run-evidence.spec.ts` follows a selected saved run to its Evidence tab and checks
  that every download and export link names that UUID; a live run's export downloads only that
  run; an unknown UUID is a 404 showing no other run. Fixed: the artifact route accepted any 36
  characters of `[0-9a-f-]` as a run id and now requires a UUID (400 otherwise); a local-file
  fallback download now names the run the page showed (`local_run_id`) and is refused (409)
  when `results.json` records another run or the requested file is newer than `results.json`
  (the worker demo writes spans and samples before `results.json`, so a newer file belongs to
  an unfinished rerun); `run-evidence.spec.ts` covers spans and samples from a rerun beside an
  older `results.json`.
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  the e2e fixture API now serves `/v1/runs/{id}/artifacts/*`, so `run-evidence.spec.ts`
  downloads each saved evidence file and the Compare exports end to end and checks that every
  file belongs to the selected run; with history down the route answers 503 without a file.
  Fixed: a failed download (history down, a rewritten local file, no answer) replaced the run page
  with the route's raw JSON error; every evidence and export link now downloads in the page and
  reports a failure in place, with Try again (`components/evidence-download.tsx`,
  `apps/web/tests/evidence-download.test.ts`, `run-evidence.spec.ts`). After review (PR #112,
  November 26, 2026) the message gives the route's own reason first, so a failed live records
  export names the live API rather than run history and a missing run is not called a missing
  file; downloads also work in browsers without `AbortSignal.any`, and the saved file's object
  URL is no longer revoked in the same task as the click. The Attribution tab is in
  the responsive, axe, keyboard and evidence checks. Open: the overview step.
- [ ] Automated comparison tests, including different workload settings and removed selections.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  `apps/web/e2e/compare-runs.spec.ts` adds the Runs comparison selection (at most two saved runs,
  no tick for live runs, Clear selection), a run page's Compare button opening Compare with that
  run as candidate, and Swap. Ticked runs that no longer name a loaded run are dropped from a
  reloaded or shared address (`apps/web/e2e/runs-filters.spec.ts`).
- [ ] Automated refresh, reconnect, empty-history, invalid-history, and local-fallback tests.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  a reload keeps the Runs filters, page, preview and ticked runs, and the open tab on `/live`
  and on a run page; back/forward now restore a run page's tab (it reopened Diagnosis while the
  address named another tab), and a reload of `/live?tab=` now opens that tab
  (`apps/web/e2e/run-evidence.spec.ts`, `runs-filters.spec.ts`). The local-file fallback is
  checked as above.
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  the fixture API logs every request it answers. `apps/web/e2e/live-run-page.spec.ts`, on the
  browser's controlled clock, covers a failed read on a live run's page that keeps the last data
  and recovers, one poll shared by all of its tabs, no reads while the page is hidden and one read
  as soon as it is shown, reload keeping the run and tab, and offline keeping the last data
  labelled Stale until the API is back. The Attribution tab reads its route only while open.
- [ ] Confirm empty database instructions work with the recording command and ingestion API active.
- [ ] Sorting, combined filters, zero matches, older history pages, and long run/step labels.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  `apps/web/e2e/runs-filters.spec.ts` covers combined filters with the match count, search and
  Clear filters, zero matches, paging, loading older saved runs and its failure, the older/newest
  live-run links, and malformed addresses falling back to the defaults. Fixed: only `?q=` was kept
  in the address, so a reload or the live-run links lost the other filters, the page, the preview
  and the ticked runs; and the preview could show a run that was not on the visible page
  (`apps/web/tests/runs-page.test.ts` covers parsing and writing the address). A kind or
  resource in a shared address that no loaded run has yet is kept and labelled "not in loaded
  runs" until older history loads, not cleared.
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  `apps/web/e2e/long-labels.spec.ts` uses live task and step ids at the live contract's
  128-character maximum and 200-character saved models and workloads, at 390 and 1440 px. Fixed:
  the Runs list and the live run list cut long task ids and model names off with an ellipsis;
  they now wrap. Found, not fixed (shared components): the timeline widget clips row labels (the
  selected step's panel shows the full id) and the Compare picker clips long one-word options.
- [ ] Keyboard navigation, focus restoration, screen-reader labels, and color contrast audit.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  `apps/web/e2e/keyboard.spec.ts` checks a visible focus indicator at every stop on Runs, a run's
  Evidence tab, `/live`, Compare and Controls; the skip link; run tabs with arrow keys; a filter
  chosen and dismissed with Escape, focus returning to it; preview, ticks and Compare; a live run
  chosen and exported. `apps/web/e2e/a11y.spec.ts` runs axe-core (`@axe-core/playwright`, WCAG
  2.x A/AA) on 16 page states at seven viewports and fails on serious or critical findings.
  Found, not fixed (shared shell and UI components): at 1280 px and wider focus reaches the
  assistant rail before the page content, kept as a declared known failure; the shared CopyChip's
  visible text is not in its accessible name for one-word values such as checksums, kept as one
  node-scoped axe exception. Manual screen-reader checks have not been done.
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  the Attribution tab on a run page and on `/live` joins the axe matrix (18 page states at seven
  viewports) and the keyboard checks (reached with the arrow keys, a step chosen with Enter, its
  evidence scrollable). Found, not fixed (shared shell): the skip link is 42 px tall.
- [ ] Tooltip/detail readability on small screens and charts under reduced-motion preferences.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  `apps/web/e2e/responsive.spec.ts` finds no page-level horizontal overflow, no unlabelled
  sideways-scrolling content, and navigation plus each page's main actions reachable on 16 page
  states at 360, 390, 768, 1280×720, 1280×800 and 1440 px and 200% zoom (640×400 CSS px);
  touch targets under 44 px are reported, not failed. Tooltip readability and reduced motion
  were not checked.
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  the touch-target report now measures a labelled control by its label; at 360, 390 and 768 px
  the only target under 44 px is the shared shell's skip link (144×42).
- [ ] Large-run performance, rendering limits, and table/waterfall virtualization if needed.
  F04 phase 1, November 23, 2026 (PR #110, branch `test/frontend-audit`, merged 2026-11-24):
  the live timeline searched every step once per row on every 2 s poll and named every step
  not yet charted in one sentence; it now indexes steps once per snapshot and names at most 20,
  counting the rest (`apps/web/tests/live-view.test.ts`, `apps/web/e2e/live-feed.spec.ts`).
  F04 phase 2, November 25, 2026 (branch `test/frontend-audit-phase2`, in the phase 2 PR):
  `apps/web/e2e/large-runs.spec.ts` holds seeded synthetic runs (300 saved and 120 live runs; a
  live run with 2,000 steps, 10,000 records and 5,000 samples, 10% unavailable; a saved run
  with 1,000 steps and 500 agent messages) to budgets committed on the branch before the
  spec's first run: the first tab within 5 s, a tab switch within 1 s, no task over 500 ms while
  polling. Before the fix, returning to Timeline on a large live run's page took 708–1,091 ms
  and missed in 3 of 6 runs: the run page rebuilt the 2,000-step chart on each return. It now
  keeps the Timeline mounted, as `/live` does (Attribution still mounts only while open), and
  took 386–513 ms in 5 runs. Slowest first tab: 3.4–4.5 s on that page. Three runs stalled
  for 90–150 s at random points (a large-run tab switch, `/live` polling, and an unrelated
  Controls test, whose 30 s test timeout fired about 90 s late), with no main-thread task over
  220 ms; this points to the host pausing rather than the app, but it is not proven.
  Fixed: a queued step was labelled Running and drawn as work on the live
  timeline; it is now Queued and drawn as waiting.
  F04 phase 2 review, November 26, 2026 (PR #112): the required `javascript` CI check at
  `6b80a42` missed five budgets on the CI runner: `/runs/{live}` first tab (Timeline, all
  records read) 15,078 ms and switch to Resources 2,148 ms; `/live` first tab (all records read)
  5,329 ms, switch to Resources 1,770 ms and switch to Timeline 1,126 ms. On the development
  machine (one `pnpm test:budgets` run, 2026-11-26) the same five were 4,414, 583, 2,291, 498
  and 416 ms; earlier development runs put the `/runs/{live}` first tab at 3.4–4.5 s.
  The `/live` misses are `main`'s existing performance on CI hardware, measured for the first
  time, not a regression from this branch (its `/live` changes are the queued label, the task-id
  wrap and the export link). The budgets are unchanged; the timed checks moved out of the
  required suite to `apps/web/e2e/large-runs.budget.ts` (`pnpm test:budgets`), and
  `large-runs.spec.ts` keeps the same flows as functional checks without timing. That run met
  all 20 budgeted measurements, including a new one: the longest task over three polls of a
  live run's page with the Timeline panel hidden, 0 ms.
  Open: the `/runs/{live}` first render on CI (15 s; follow-up in draft
  [PR #116](https://github.com/all3n2601/AgentWatch/pull/116)), and the budgets on CI hardware
  generally.
- [ ] Cross-browser checks beyond the in-app browser used so far.
- [ ] Full repository checks, including Go and shared packages, on the final integrated branch.
- [ ] Observe a successful remote CI run; configuration alone does not establish this.
- [ ] Contract compatibility between Python validation, web validation, and generated clients.

### Measurement validity

- [ ] Run the sampler on actual Linux hosts with CPU pressure and cgroup v2 enabled.
  2026-10-13: PSI and cgroup v2 readings were available in WSL2 Ubuntu on the GPU laptop
  ([access record](gpu-measurement-access.md)); WSL2 measures its VM, so a non-WSL host remains.
  2026-10-24 (A04, branch `feature/cpu-retrieval-telemetry`, not yet merged): 24 real runs
  in two attempts sampled five CPU metrics in WSL2 and in Docker containers with their own
  cgroup, all `measured`. The containers share the WSL2 kernel, so a separate Linux host
  remains open ([A04 CPU record](gpu-measurement-access.md#a04-cpu-stall-cgroup-and-retrieval-timing-october-24-2026)).
- [ ] Establish a stable CPU baseline on the GPU laptop. 2026-10-13: 6 of 16 coding experiments
  passed the unchanged 15% variability gate (CVs 10.9–42.2%); validation is inconclusive there.
- [ ] Exercise supported and unavailable cgroup configurations, permissions, and malformed counters.
  2026-10-24 (A04): three real configurations: the shared WSL2 cgroup without a limit, and a
  container cgroup with `cpu.max` 1 CPU and 0.25 CPU. Throttling measured 0 where the limit
  did not bind, and 286–437 ms in test steps at 0.25 CPU. Missing PSI, cgroup or counters and
  malformed, negative and non-finite values are covered by fixtures in
  `services/agent/tests/test_resources.py` only. Permission failures, cgroup v1 and systemd
  per-service cgroups are not exercised.
- [ ] Measure achieved sampling intervals, missed samples, and short-step coverage.
  2026-10-24 (A04, GPU laptop/WSL2 only): runs record achieved intervals, late and missed
  rounds, and `coverage` reports per-step windows. Three GPU runs: median 0.250 s, max 0.290 s,
  no missed rounds; 0.24 s model calls were shorter than the 250 ms interval and one had no
  GPU reading. Open: other hosts, longer workloads and a choice of interval.
  2026-10-24 (A04 CPU/retrieval): `coverage-v3` joins each step only to its own resource and
  never reports a counter increase from one reading. 24 runs: median 0.250 s, max 0.299 s, no
  missed rounds; every retrieval and most tool steps were shorter than one interval, and
  about half of the model-call windows held fewer than two CPU readings.
  2026-11-16 (A07): coverage limits declared before measurement in
  [the instrumentation overhead protocol](instrumentation-overhead-protocol.md); not yet evaluated.
  2026-11-20 (A07, Benoy, RTX 5070 Laptop/WSL2 only): coverage `met` in all four
  `sampling-overhead` attempts (GPU Ollama and GPU vLLM, two each): 30–60 measured gaps,
  interval median 0.2502–0.2503 s, max at most 0.2519 s, no missed or late rounds. Every gap
  comes from 0.28–0.37 s requests. With `--gpm-file`, each sampler's first GPM window is a
  baseline, so GPM was measured in 27–28 of 60 samples; DCGM profiling fields were unavailable
  throughout (WSL2). Open: CPU container (Akshayaa) and full-run coverage on other hosts.
  2026-11-29 (A07, Akshayaa, Apple M2 laptop, Docker Desktop, 1-CPU runner container; [A07
  report](instrumentation-overhead-report.md)): CPU Ollama `sampling-overhead` coverage `met` in
  series 2 (label `m2-docker-cpu1-series2`: mains power, other applications closed, 1.9 to 2.1 GiB
  of swap; a protocol deviation, see the next item): 1,060 and 1,061 gaps, interval median 0.250
  s, largest gap 0.286 and 0.309 s, no missed or late rounds. In series 1 (`m2-docker-cpu1`:
  battery, more applications open, 3.6 to 6.3 GiB of swap where recorded) it was `not_met` in all
  three attempts: no missed rounds, but largest gaps of 1.06 to 9.79 s (single rounds took up to
  1.05 to 9.79 s), which only the `interval_max` check flags. The series differ in several host
  conditions, so the cause is not isolated. `agent-overhead-v1` coverage `not_evaluated` (0 gaps),
  as the protocol expects. Open: full-run coverage on other hosts.
- [ ] Give every step a resource sample at or after its finish. 2026-12-04 (branch
  `feature/final-sample-at-run-close`, PR #135): the sampler thread
  stopped at run close without another round, so a step finishing in the run's last interval
  had no later reading. A read-only check of the recorded journals in the split-v4 evidence
  store found 4,930 of 18,920 executed tool steps finishing after their run's last sample, by
  up to 0.42 s (in one replay, `verify-tests` finished at tick 1.726 s and the last of 7 rounds
  was at 1.654 s, with a 0.25 s interval). `agent-runner-v5`: stopping a sampler now takes one
  final round of every probe after every step has ended and before the run's close is
  recorded, in `run`, `experiment` replays, sweeps (through the runner), `overhead` (a failed
  or cancelled repetition now ends its step before the sampler stops) and `sampling-overhead`.
  The final round emits ordinary measured or unavailable records; evidence reports it under
  `resource_sampling.final_round`, and `coverage-v6` and the interval summaries keep it out of
  the cadence statistics. Regression tests: `services/agent/tests/test_resources.py` (final
  round after the last finish, cadence exclusion, unavailable probe, idempotent stop, failed
  thread or final round), `test_runner.py` (completed, failed and cancelled runs),
  `test_overhead.py` and `test_coverage.py`; 1,371 agent tests passed in WSL. 2026-12-05
  (recording): `replay-batch-20261205` recorded 384 experiments with this runner, and every
  source run recorded a final sampling round (the recording is described in PR #138). This
  changes instrumentation, so the instrumentation overhead had to be re-measured before any
  model trained on data recorded with `agent-runner-v5` can be promoted; earlier overhead
  results do not cover the final round. Protocol v3 was declared for that and ended
  inconclusive for GPU Ollama; the re-measurement is judged under
  `instrumentation-overhead-acceptance-v4` (declared in PR #137, accepted in PR #138), which
  that PR reports as within budget. Open: those protocol PRs are not merged, so this is not yet
  promotion evidence.
- [x] Measure the model server's CPU stall during each model call. 2026-12-05 (branch
  `feature/model-server-cpu-stall`, local, not pushed; reviewed by an agent;
  [ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)): on split-v6 validation
  (`steps-v1.4+5b53b93abed8`), CPU-slowed model calls whose sandbox cgroup stall reads below
  0.01 are 44 steps at recall 0.27, 32 of 77 `cpu_sandbox` misses; no v2 input sees the model
  server's container. Feasibility, measured on the laptop without model requests or load: WSL
  Ubuntu cannot read Docker Desktop containers' cgroups (separate cgroup and PID namespaces), but a
  reader in the host cgroup namespace answers from Ubuntu over loopback in 0.75 ms median (p95
  1.16 ms, 200 reads of the Postgres container's cgroup through the runner's client); `docker
  inspect` through `docker.exe` resolves a container in 0.22 s. Added: the Compose service
  `model-server-cgroup-reader` (`make cgroup-reader-up`, read-only, no capabilities, loopback);
  `agent-runner-v6` reads the model server container's cgroup PSI `some` and `full` totals just
  before each model call starts and just after it ends (`--model-server-cgroup-reader`), as two
  new registered metrics on the call's inference resource, recording unmeasured readings with
  their reasons; `coverage-v7` keeps them out of the cadence and reports them per call;
  `step-features-v3` (`agentwatch_features.live_v3`) adds `model_server_psi_stall_fraction` and
  `model_server_psi_full_stall_fraction` for model calls, null for every other step and for
  journals without the readings, with `step-features-v2` unchanged. Tests (synthetic fixtures
  only): `services/agent/tests/test_model_server_cgroup.py` (reader, client, resolution, probe,
  runner and coverage), `packages/features/tests/test_live_features_v3.py`,
  `tests/contract/test_model_server_cpu_features.py`; the full suite in WSL Ubuntu with the
  PostgreSQL test database: 4,533 passed, 32 skipped (28 Docker sandbox isolation tests without
  `AGENTWATCH_TEST_DOCKER`, 4 frozen held-out checks whose DVC data was not in the copy); Ruff
  check clean and the touched files formatted. Open: no model call has been
  recorded with the reader, so it is not yet shown that the readings rise under CPU contention
  during model calls (a short GPU check); the instrumentation overhead must be re-measured with
  the edge readings in a model request's sampled condition (a new protocol version) before a
  model trained on `agent-runner-v6` data can be promoted; and nothing uses `step-features-v3`
  yet: it needs `steps-v1.5`, a `split-v7`, `eval-contract-v7`, 20 `MODEL_INPUTS` and v3
  serving (ADR 0022).
  2026-12-05 (same branch, review fixes, local): each edge reading's tick is its read's
  midpoint and the read's duration is a third registered metric
  (`inference.server_cgroup.read_seconds.v1`); declared before any data, a bracket whose two
  reads together exceed 10% of its span, or whose stall fraction exceeds 1.05, gives null in
  `step-features-v3` and a reason in `coverage-v7`. A truncated or broken reader reply is an
  `unavailable` reading, never a runner error; a non-loopback model endpoint is never tied to a
  local container; container IDs must be 64 lowercase hex characters and container names are
  passed after `--`; `model_server_cpu.read_latency` reports reads, timeouts and read-time
  percentiles, because missing readings may cluster on contended runs (the pilot must report the
  null rate per condition). Full suite in WSL Ubuntu: 4,564 passed, 32 skipped (the same 28
  Docker sandbox and 4 DVC-data skips); Ruff check clean and the touched files formatted.
  2026-12-05 (same branch, `step-features-v3` cascade, local, not pushed): dataset schema
  `steps-v1.5` appends `model_server_psi_stall_fraction` and
  `model_server_psi_full_stall_fraction` (nullable, 0 to 1.05) with replay rows built by
  `compute_feature_rows_v3`; `split-v7` (`split-assignment-v7.toml`) is `split-v6` splitting
  `step-features-v3` rows; `eval-contract-v7` pins `steps-v1.5`, keeps every threshold and
  reports, never gates, `cpu_sandbox_recall_by_model_server_reading`; `overhead-evidence-v9`
  required protocol v6's three measurements and accepted none (v10 accepts them, below); overhead protocol v5 is declared,
  with `sampling-overhead --model-server-cgroup-reader` running `resource-sampling-overhead-v3`
  (or `-v4` with service probes); the attribution package serves 20-input pairs on
  `step-features-v3` rows beside 18-input pairs on `step-features-v2` rows, the worker and web
  view handle v3 rows, and `AGENTWATCH_MODEL_FEATURE_VERSION` selects the pipeline's inputs
  (`run_pipeline.sh` pins `step-features-v2` to reproduce the evaluated model). Promotion budget:
  results on `split-v7` are development evidence; `test-split-uses.toml` records ten evaluations
  that scored its test tasks. Full suite at `8941f3e`: 4,623 passed, 32 skipped.
  2026-12-05: the first `steps-v1.5` release, `steps-v1.5+6e19097f890b` (94,990 rows, 7,020
  with model server readings), passed the TFDV gate under the hand-written schema and under
  `steps-v1.5.pbtxt` re-frozen from it (only the header comment changed), and
  `split-v7+8f30a508bba3` froze with leakage, class balance and independence passing. Both are in
  a scratch store, not yet versioned. The CI `data-validation` tests passed in Docker (86).
  2026-12-05: protocol v5 was measured from a clean clone at `a3b554d` with a passing host check
  before every attempt: `agent-overhead-v1` inconclusive (attempt 1's baseline CV 0.168 above
  0.15; attempt 2 +0.31%), `resource-sampling-overhead-v3` within budget (+0.21%, -0.87%) and
  `-v4` within budget (+1.62%, +1.42%). Benoy proposed protocol v6, which re-measures all three
  under v5's rules (`docs/instrumentation-overhead-protocol-v6.md`).
  2026-12-05: protocol v6 was measured (19:52 to 19:58 UTC) from a clean clone at `a734b39`
  with a passing host check before every attempt and no deviated attempt: `agent-overhead-v1`
  within budget (-0.26%, -0.10%), `resource-sampling-overhead-v3` within budget (-0.67%,
  -1.17%) and `-v4` within budget (+1.35%, +1.28%), each sampling attempt with a resolved model
  server identity and 60 reads. Benoy proposed the three verdicts; `overhead-evidence-v10`
  lists them by SHA-256 (`4e45dae2e744…`, `e9e383952154…`, `5cb294f24399…`;
  `docs/instrumentation-overhead/2026-12-05-protocol-v6/README.md`,
  `pipelines/model/tests/test_evidence_gates.py`).
  2026-12-05: a development-evidence evaluation on `split-v7`, trained once on
  `split-v7+8f30a508bba3` at `a734b39` and calibrated at `9b3a1d0` with the accepted protocol v6
  verdicts and a real-pair latency report (vLLM, the cgroup reader on, 203 `step-features-v3`
  steps, client p95 2.51 s against the 15 s limit, SHA-256 `c1f23133e2d1…`): the record said all 11
  gates pass, but the final calibration file behind that claim has not been found (the
  pre-latency calibration, `4e3a81a5…`, has `blocks_promotion: true`), so it is unverified until
  that file is found or the model is recalibrated; macro F1 0.913 against the rules' 0.210, bias check passes. The reported, non-gating
  `cpu_sandbox_recall_by_model_server_reading` is 0.68 on 133 test steps with a reading and
  0.80 on 683 without; the test split differs from `split-v6`'s, so no improvement over the
  `split-v6` model is claimed. Registered in its own local registry, which was new, so no comparison with the `split-v6`
  or 2026-12-04 model ran: it is eligible and registered locally, not champion. Dataset v6 (the v5 store
  plus `replay-batch-20261205b`, 934 entries, and `steps-v1.5+6e19097f890b` with `split-v7`) is
  versioned with DVC: rebuilt byte-identical from the store at `9b3a1d0`, and the integrity
  check passed (884 experiments, 8 releases, 9 splits).
  2026-12-05 (`feature/model-regression-comparison`, local): the contract's regression check
  ran with the new `make compare-models` on `split-v7+8f30a508bba3`. The `split-v7` pair passes
  against the `split-v6` pair (macro F1 0.9126 against 0.9086, clean `none` rate 0.99935 against
  0.99914, MAE 0.0700 against 0.0736) and against the 2026-12-04 pair (0.8215, 0.99935, 0.0894;
  clean `none` drop exactly 0: 6 of 9,287 clean steps not `none` for both). Each pair reproduced
  its recorded report and test predictions on its own split first
  ([comparison](model-evaluation/2026-12-05-regression-comparison/README.md),
  `pipelines/model/tests/test_compare_models.py`). Nothing is accepted or promoted. The latency
  session record (report `c1f23133e2d1…`, 20:18:12 to 20:19:43 UTC) is committed as a redacted
  copy in `docs/attribution-latency/2026-12-05-split-v7-pair/`. The pair had no declaration of
  its own with its identity committed before the session, so under the
  [evaluation contract](evaluation-contract.md) its report is not counted.
  2026-12-05 (same branch): the final calibration was found on the operator's machine and is
  committed byte for byte: `calibration.json`
  `4199519f7c62dd3220f7a5c1dbe36a11ee49abde16c4433219061c4c5a7a1d13`, `blocks_promotion: false`,
  all 11 gates `pass`, written 20:34:13Z at `9b3a1d0` with `overhead-evidence-v10` and latency
  report `c1f23133e2d1…`. The pre-latency calibration
  `4e3a81a5582447d2022e914bcf87272ede791ef75a201856d29502709295405b` (`blocks_promotion: true`)
  is committed beside it. Its latency gate rests on a report that is not counted, so the pair
  is not eligible for promotion on this file; a declared session and a new calibration are
  needed ([calibrations](model-evaluation/2026-12-05-split-v7-calibration/README.md)).
- [ ] Compare a genuinely CPU-starved task with a busy worker queue and a naturally long clean task.
- [ ] Verify boundaries under clock changes and specify monotonic timing for duration calculations.
- [ ] Measure profiler and sampler overhead against uninstrumented execution.
  2026-10-24 (A04): `resource-sampling-overhead-v1`, two attempts of 30+30 real GPU requests:
  sampled minus unsampled median −0.5 ms and +3.1 ms, within a 54 ms shift between attempts,
  so no effect was resolved; sampler thread 2.8–3.6 ms CPU per round. Open: live delivery
  under sustained sampling, other hosts, and a declared overhead budget (O01).
  2026-10-24 (A04 CPU/retrieval): agent-overhead-v1 with five CPU metrics, two attempts each in
  WSL2 and a 1-CPU container: median wall −0.4% to +4.9% (sign varies, not resolved);
  runner CPU +4.2 to +5.3 ms per repetition; sampler thread 1.0–2.4% of a core in runs.
  2026-11-16 (A07): decision rule (5% budget, paired bootstrap, two attempts per host) declared
  in [the instrumentation overhead protocol](instrumentation-overhead-protocol.md); not yet evaluated.
  2026-11-20 (A07, Benoy, RTX 5070 Laptop/WSL2, host label `benoy-rtx5070-wsl2`): four attempts,
  all completed, none rerun. GPU vLLM (`resource-sampling-overhead-v2`, DCGM + GPM probes):
  `within_budget`, attempts +2.63% [+1.42%, +3.52%] and +0.68% [−0.95%, +3.58%]. GPU Ollama
  (`resource-sampling-overhead-v1`): `inconclusive`, attempt 1 `within_budget` +1.40%
  [−0.29%, +2.84%], attempt 2 `inconclusive` (−0.72%, baseline CV 0.716, driven by two
  uninstrumented requests of 1.2–1.4 s; cause not identified, and they ran under the
  deviation below). Identical replies in both
  conditions (43 tokens Ollama, 22 vLLM). Attempts `ollama-attempt-{1,2}` and
  `vllm-attempt-{1,2}`, both verdict reports and the settings notes were shared as
  `a07-gpu-evidence-20261120.zip` (not in the repository). SHA-256 of the files the figures
  come from, so a copy can be checked against this entry:
  - `a07-gpu-evidence-20261120.zip`: `908b373de8fc1e12d4bb5983edd33bbcb738d564d498a2fffad058a43a2e4c2e`
  - `attempts/ollama-attempt-1/…-10a110/sampling-overhead.json`: `433dc201fea08d6a824b2ba3ff5179cacbb201e856b3e99ba11b69b5216f4514`
  - `attempts/ollama-attempt-2/…-1793a4/sampling-overhead.json`: `25c570552e61f8aebbe58d64f2aba42588b61e6f8ee69bf5857cf3ee209ba676`
  - `attempts/vllm-attempt-1/…-02d037/sampling-overhead.json`: `8ba67f61b6bb4902d34c0cd22003dfdd77bfa0a704f3241596652ca5a9c54691`
  - `attempts/vllm-attempt-2/…-e9c332/sampling-overhead.json`: `5b30175cff710ecb434a1b4a4340104c883220c8c89257aa77e2f3bdcb933b4d`
  - `verdicts/ollama-gpu/overhead-verdict.json`: `19fdff69a2b6e070986fe097b81a13aa50602f9f3c8b6a28936b600bb9facbfc`
  - `verdicts/vllm-gpu/overhead-verdict.json`: `2897e46b2975630c9d00d55a3a78ee35004b84e4c63680aa2bde0b7c8a4fc046`
  - `attempts/redaction.json`: `60f751fa8dc14c9402d32445d6dfd42594d5aa8d0c81d6b932984d9a468a345f`

  The host label names a person; later runs use a neutral label (the O06 pilot used
  `rtx5070-laptop-wsl2`). The verdicts were judged under `opt-contract-v1`.
  2026-11-23 re-judged under `opt-contract-v2` (`8e9bba65`, main `71bf0c7`) from the four attempt
  files above, unchanged (hashes re-checked), with `overhead-verdict` and host label
  `rtx5070-laptop-wsl2`, the label O06 manifests use, so the optimization gates can match it.
  No new measurement. Verdicts unchanged: GPU vLLM `within_budget`, GPU Ollama `inconclusive`,
  with every figure identical. Only the contract stamp, the host label and the per-group
  `budget` (0.05, as in v1) differ, plus one reason now reads "Baseline coefficient of
  variation". The new reports are not in the repository; SHA-256:
  - `ollama-gpu/overhead-verdict.json`: `d694049117c88ef5b997a461c6d024d9c71e4907855b27a9ded211e34d7e60d7`
  - `vllm-gpu/overhead-verdict.json`: `8d1b8a93d44abd049287590436329871d8a73f9c2d3bc40dda08fc9317b937be`
  These browser-open verdicts cannot support an O06 promotion under the contract's deviation
  rule. GPU vLLM was re-measured with browsers closed on 2026-11-24, but those attempts go past
  the protocol's attempt limit, so they cannot support a promotion either (see the A07 report).
  **Protocol deviation:** display apps shared the measured GPU in all four attempts (WSL2
  laptop; the protocol requires nothing else on it during an attempt), so both GPU verdicts
  carry this limitation and are not clean-condition results. Open: CPU container attempts
  (Akshayaa), O01's budget decision, other hosts, and live delivery under sustained sampling.
  2026-11-29 (A07, Akshayaa; [A07 report](instrumentation-overhead-report.md), which also collects
  the GPU results above): CPU container on an Apple M2 laptop (Docker Desktop, runner limited to 1
  CPU, main `d84e0b6`), judged under the accepted contract (`0981612d`), in two series with the
  same settings. **Protocol deviations:** series 2 was measured on the same host after series 1
  was `inconclusive`, under a new host label, and goes past the protocol's four attempts per
  measurement and host (CPU sampling five, per-step four; series 2's attempts did not follow
  infrastructure failures). The report also names the GPU deviations: other processes on the
  measured GPU in every GPU attempt, and the 2026-11-24 vLLM attempts beyond the first two on that
  host. The attempts within the limit (series 1) are reported beside the later ones, not replaced
  by them. Series 2 (mains power, other applications closed, label `m2-docker-cpu1-series2`):
  `agent-overhead-v1` `within_budget`, −0.02% [−0.85%, +0.55%] and +0.31% [−0.09%, +2.62%], runner
  CPU about +1.5 ms per repetition in both attempts; CPU Ollama `resource-sampling-overhead-v1`
  `inconclusive`, +2.38% [−4.64%, +12.24%] with CV 0.187 and +5.35% [−0.01%, +9.18%]. Series 1
  (battery, more applications open, `m2-docker-cpu1`): both `inconclusive` (per-step −0.55% with
  CV 0.350 and +13.34% [−3.07%, +15.21%]; sampling −5.27% with CV 0.934, a failed attempt kept as
  `not_evaluated`, and +6.02% with CV 0.476). Identical replies throughout. No interval lies
  wholly above 5%, so nothing is `over_budget`, but point estimates above 5% (+13.34%, +6.02%,
  +5.35%) were not resolved. Passing sampling verdicts: GPU vLLM only; GPU Ollama and CPU Ollama
  have none. Evidence for both series prepared for sharing as `a07-cpu-evidence-20261129.zip` (a
  `redact` copy, `check-redaction` from #113 clean, reviewed by hand), with SHA-256 values in the
  report. Open: CPU sampling on a quieter or native Linux host, GPU Ollama with nothing else on
  the GPU, coverage of the 2026-11-24 GPU vLLM attempts, other hosts, live delivery under
  sustained sampling, and a protocol rule for when a change in host conditions allows a new
  series.
  2026-12-04 (branch `feature/overhead-protocol-v2`, PR #128, open):
  [protocol `instrumentation-overhead-acceptance-v2`](instrumentation-overhead-protocol-v2.md),
  declared before any measurement under it, proposed by Benoy and accepted only through
  approval of PR #128 by all3n2601 and r7bb (not yet given). It keeps v1's budget, decision
  rule and coverage limits. It requires per-step (`agent-overhead-v1`), GPU Ollama and GPU vLLM
  sampling on the laptop to all be `within_budget`, restarts the attempt count, and declares
  the host conditions; a deviated attempt cannot count. `overhead_verdict` now records the
  acceptance protocol. Measured later the same day: v2 ran on 2026-12-04, 23:14 to 23:25 UTC,
  and its results were committed, and proposed for acceptance by Benoy, on PR #132 (`01d4071`), not here.
  2026-12-04 (same branch, review fixes): `--acceptance-protocol` (`make overhead-verdict
  ACCEPTANCE_PROTOCOL=...`) is required with no default, so re-judging v1 attempts never labels
  them v2; `--deviated <attempt>=<reason>` records each deviated attempt's reason and marks its
  group `deviated: true` (`test_overhead_verdict.py`, 70 passed in WSL Ubuntu; the earlier "60
  passed" was wrong, the file then held 59 tests). The gate that reads these verdicts is on
  `feature/evaluate-promotion-gates`, which merges first.
  2026-12-05 (same branch, PR #128 review fixes): the v2 doc names who proposed it and who
  accepts it and its verdicts, lists every change since the declaration commit, and adds dated
  clarifications that loosen nothing: measurement 2's ten-metric probe set with NVML opened,
  every launched attempt counting whatever its probe set, infrastructure failure versus crash,
  failed host checks and stopped attempts, measurement 3's DCGM/GPM choice recorded and kept the
  same, and v2 neither confirming nor replacing v1. `overhead_verdict` does not enforce the probe
  sets; acceptors check them. `evaluate()`'s `protocol` is now a required keyword argument
  (`test_overhead_verdict.py`, 71 passed in WSL Ubuntu). These clarifications were written after
  the v2 measurements and their acceptance on #132, and the doc now says so, with the dates, and
  that under the attempt-counting rule v2's measurement 2 went beyond the attempt limit.
  2026-12-05 (branch `feature/overhead-protocol-v3`, stacked on `feature/overhead-protocol-v2`):
  [protocol `instrumentation-overhead-acceptance-v3`](instrumentation-overhead-protocol-v3.md),
  declared before any measurement under it. It keeps v2's rule, gate rule, attempts and host
  conditions, and restarts the attempt count. It measures the instrumentation with the final sample
  at run close (`feature/final-sample-at-run-close`), and it states measurement 2's arguments
  exactly: GPU Ollama with no `--dcgm-url` and no `--gpm-file` (`resource-sampling-overhead-v1`).
  v2's wording ("with GPU device arguments") contradicted its protocol and led to four Ollama
  attempts on 2026-12-04 that v2's wording did not count (its 2026-12-05 clarification counts them). `overhead_verdict` accepts v3 and still re-judges v1 and v2.
  v3 was measured on 2026-12-05 on the RTX 5070 Laptop (`rtx5070-laptop-wsl2`), from a clean clone
  of the recording commit with the final sample (`agent-runner-v5`). Results:
  - Measurement 1, per-step: `within_budget` (-0.05% and +0.16%).
  - Measurement 2, GPU Ollama: `inconclusive`. Attempt 4 measured +1.79%, but its interval
    reached +5.35%. Attempts 1 and 2 were infrastructure failures: the script had Windows line
    endings and measured nothing. So no v3 attempt is left.
  - Measurement 3, GPU vLLM with DCGM and GPM: `within_budget` (+1.12% and +1.10%).

  None of these is accepted. After the inconclusive result, Benoy proposed
  [protocol `instrumentation-overhead-acceptance-v4`](instrumentation-overhead-protocol-v4.md),
  which needs the repository owner's written acceptance of the attempt-count restart. It
  is v3 word for word, except for a line-ending check, with a fresh attempt count and re-measures all three measurements, because
  the gate accepts verdicts of one protocol only. `overhead_verdict` accepts v4 and still
  re-judges v1 to v3; the protocol is always named, with no default.
- [ ] Repeat experiments across more workload sizes and host loads; establish false-positive rates.
- [ ] Verify task timeout/cancellation cleans up worker and child processes under failure.

## Remaining implementation milestones

### Milestone 1 Live run lifecycle before an agent

- [x] Add run creation and explicit queued, running, completed, failed, and cancelled states.
- [x] Generalize step contracts beyond the completed CPU/coding experiment shape.
- [x] Accept incremental step events and resource samples before a run is complete.
- [x] Record parent/child step/span identity and registered resource/service identity.
  B01, October 14, 2026: [live API and handoff](live-ingestion.md), strict Python producer
  records/client, generated OpenAPI/TypeScript types and additive migration 0002. Isolated
  PostgreSQL regressions in `services/worker/tests/test_live_api.py` cover ordering, retries,
  conflicts, rollback, gaps, cancellation, late evidence and populated-schema upgrades.
  Cancellation requests producer cleanup; process termination remains unverified A03 work.
  Local verification: 578 Python tests passed with the dedicated PostgreSQL database (no skips),
  Ruff passed, and JavaScript lint/typecheck/13 tests/build passed. Go formatting/vet/tests and
  Compose validation passed. A real HTTP Python SDK smoke exercised synthetic test-database
  creation, missing revisions, prefix application, completion, retries and conflict rejection.
  PR CI/reviewer acceptance and actual producer/frontend integration remain separate gates.
  PR #25 audit follow-up, October 14, 2026: reject NUL/invalid Unicode and UTC overflow;
  reject impossible pending histories atomically; preserve large-float retries and bounded
  cursors; tolerate additive schema/response fields and newer read-side metrics; publish both
  error detail shapes. Migration 0003 removes only a redundant index, preserving its unique
  constraint and populated live evidence. Existing malformed pending evidence remains readable
  for explicit failure/restart. `services/worker/tests/test_live_audit.py` and upload/SDK regressions
  bring the suite to 635 passing Python tests with dedicated PostgreSQL and no skips (57 added).
  Ruff and JavaScript lint/typecheck/13 tests/build pass. Real uvicorn/SDK smoke verifies
  rollback, validation, numeric retries, cancellation polling and 413 before 100 Continue.
- [ ] Join samples to steps in the service rather than trusting only precomputed experiment summaries.
  B02, October 24, 2026 (branch `feature/step-sample-features`): shared
  [`step-features-v1`](step-features.md) joins applied live StepEvents to same-run,
  same-resource/service, same-clock samples in `[start, finish)` and validates FeatureRows;
  `agentwatch_worker.live_features` loads them from PostgreSQL. `steps-v1.2` window code moved
  unchanged into `agentwatch_features.legacy`, so training and serving share one implementation.
  Regressions: 55 synthetic cases in `packages/features/tests/test_live_features.py` (null vs
  zero, units, counter resets, half-open and incomplete windows, cancellation, clock/identity
  joins, retries, conflicts) and 4 isolated-schema PostgreSQL cases in
  `services/worker/tests/test_live_feature_join.py`. Local verification after merging `main` at e60984a: 1071 Python tests passed
  with a dedicated PostgreSQL 17 test database and no skips; Ruff passed. Open until B03 serves
  rows from a real run: no endpoint calls the join yet, live runs record no declared sampling
  interval (coverage stays null without one), and only synthetic fixtures have been joined.
  2026-10-24: the producer-side `coverage-v3` report applies the contract's join rules to a
  run's journal (own resource and service, registered clocks, `[started, finished)`), aligned
  with `step-features-v1`'s statuses and join key; it does not import the service join.
  2026-11-18 (B03, branch `feature/serve-attribution-predictions`, PR pending): attribution
  passes now call the join for every terminal live step, and registration declares
  `sampling_interval_seconds` (`51e71be`, `3fc0ca6`; the agent runner sends its configured
  value), so coverage is computed when declared. Still open: only synthetic fixtures and the
  synthetic latency workload (Milestone 5, B03 entry) have been joined; no real agent run has
  been attributed.
- [ ] Add automatic dashboard updates, connection status, last-update time, and stale-data indicators.
  Completed-history polling, source status, and last-refresh time now exist; live-run streaming and
  stale-event indicators remain unfinished.
  F01, October 18, 2026 (branch `feature/live-run-view`): the header shows the actual history
  source and last load time on all viewports. The `/live` view shows feed freshness (receiving,
  stale, closed, no records) and last-record age from the browser's monotonic clock only, so
  server/browser clock offsets cannot distort it (`apps/web/tests/live-replay.test.ts` covers
  ±60 s). Review follow-up, October 20, 2026: the age keeps advancing after a run closes, while
  freshness stays closed; the `no-records` replay demonstrates the no-records state with a null
  receipt; the freshness status is a polite live region so the stale transition is announced.
  Its only data source is a synthetic development replay; F02 must poll the B01 live read API
  before automatic live updates exist. Keep this open until then.
  F02, October 24, 2026 (PR #39, branch `feature/live-feed`, building on the #31 prototype;
  in review): `/live` polls the B01 live read API in the browser through validated web routes
  (`apps/web/app/api/live/runs/`) instead of `router.refresh()`. The selected run is read every
  2 s after the last record sequence received; a failed read keeps the last data and selection
  and retries with backoff (1–30 s, ±20% jitter); polling stops once a closed run is drained
  (with a check for late evidence that shows it is checking, then when it checked and how many
  new records it found, or its error) and pauses while the tab is hidden. A connection status
  shows connected, reconnecting (attempt, delay, cause) and stopped states. Feed age is anchored
  on the browser's monotonic clock when new records arrive, never on `received_at`. The
  `?replay=` path is removed; its scenarios are labeled synthetic browser-test fixtures
  (`apps/web/e2e/fixtures/live-scenarios.ts`). Verification: 69 web unit tests
  (`apps/web/tests/live-poll.test.ts` covers failure then recovery, backoff bounds and ±60 s
  skew), 24 Playwright tests (`apps/web/e2e/live-feed.spec.ts`: active to terminal, reconnect,
  failures, ±60 s skew, late-evidence checks; `live-scenarios.spec.ts`), lint, typecheck and build. Manual checks
  against the real stack (`make infra-up`, `dev-worker`, `dev-web`, `agent-overhead`): run
  selection, active to Completed with final totals, reconnect after a worker restart, not-found
  and invalid UUIDs. Final manual check on the real stack, October 24, 2026: every check was
  done first in a normal desktop browser window on a MacBook, then the live view at iPhone SE
  and 768 px widths, 200% zoom and keyboard navigation; "Check for late evidence"
  shows that it is checking, then its result; `?replay=` no longer shows a replay.
  PR #39 review fixes, October 24, 2026: jittered retry delays are clamped to the 1–30 s bounds,
  and cached record dispositions are reconciled with each snapshot's step state, so a pending
  completion applied later without redelivery ends its step on the timeline
  (`apps/web/tests/live-poll.test.ts`; browser regression in `apps/web/e2e/live-feed.spec.ts`).
  After merging current `main` (#38's CPU counters keyed by metric): 72 web unit tests, 25
  Playwright tests, lint, typecheck and build pass. Left unchecked for reviewers to confirm.
- [ ] Display active steps, terminal failures, and incomplete telemetry without misleading totals.
  F01, October 18, 2026: `/live` renders StepEvent records through one adapter
  (`apps/web/lib/step-events.ts`) that applies each step's contiguous revision prefix and
  reports gaps. It shows run state, active steps (state and start time only, no computed
  elapsed time), failed/cancelled steps with reasons, and step totals labeled final only when
  the run is closed, every step is terminal and no revision or record is missing; otherwise
  sums are labeled partial. CPU time is totalled only when fully measured in one scope.
  Development replay (`?replay=<scenario>`, non-production builds only, labeled synthetic)
  scripts active, completed, failed, cancelled-before-start, out-of-order, no-records, stale,
  missing-CPU and zero-duration runs from `apps/web/fixtures/step-event-replays.ts`.
  Verification: 52 web tests in `apps/web/tests/` (adapter, status helpers, each scenario,
  replay gating, browser-clock receipt age), lint,
  typecheck and build pass; a production build ignores `?replay=`. Headless Chrome screenshots
  were checked at 360, 375, 640 (200% zoom width), 768 and 1440 px with no page-level overflow.
  Manual browser checks at commit `a355f8d`: keyboard navigation (focus visible; replay
  scenarios open with Enter) and 200% browser zoom. Real live runs are not displayed until F02 connects the B01 read API,
  so this stays open.
  F02, October 24, 2026 (PR #39, branch `feature/live-feed`): step state, timings and gaps now come from
  the service's validated snapshot (`apps/web/lib/live-snapshot.ts`), so pending and expired
  revisions are never applied and expired gaps are reported as evidence that will never be
  applied (`apps/web/tests/live-snapshot.test.ts`: pending → expired → filled prefix). Totals
  no longer add a parent step to the children it contains: the span is the wall time covered
  by any step within one clock domain, and queue/execution/CPU sums cover leaf steps
  (`apps/web/tests/live-totals.test.ts`; a 5.44 s nested run no longer shows ~10.9 s). Live
  samples are charted per resource, service and metric, with not-measured readings counted by
  availability state and shown as gaps (`apps/web/tests/live-feed-data.test.ts`). A selected
  UUID is read directly, so runs older than the newest 50 are selectable. The view states that
  saved evidence is unavailable for live runs and offers a JSON export of the selected UUID's
  live records, read page by page with gaps and pending/expired records unchanged and labeled
  with its read time (`apps/web/tests/live-export.test.ts`). Browser tests in
  `apps/web/e2e/live-feed.spec.ts` cover unavailable samples, a multi-page UUID-correct export
  after switching runs mid-read, and a run outside the newest 50. Final manual check on the
  real stack, October 24, 2026: the downloaded JSON carries the selected run's UUID, and the
  saved-evidence unavailable state is shown. Left unchecked for reviewers to confirm.
- [ ] Link live runs to saved evidence. Live records are kept apart from saved run history
  (ADR 0001) and agent runs report only to the live API (ADR 0002), so a live UUID has no
  saved-run counterpart; F02 shows that as unavailable. Linking them needs its own API task.
- [x] Provide an instrumentation client for controlled test workloads.
  A02, October 16, 2026: [`services/agent`](../services/agent/README.md) records model,
  tool and retrieval steps through the B01 SDK with background batched delivery, bounded
  retries, per-record isolation of rejected batches and a replayable journal. Real uvicorn,
  PostgreSQL and `LiveClient` tests in `services/agent/tests/test_live_integration.py` cover a
  completed run, dashboard cancellation and idempotent replay. The dashboard's live consumer
  (F02) is separate.

**Exit test:** A scripted workload creates a run, reports multiple steps while executing, and
finishes or fails. The dashboard updates automatically. Event retries, out-of-order delivery,
API interruption, and cancellation preserve a coherent lifecycle and readable evidence.

### Milestone 2 Three resource classes

- [ ] Add inference telemetry from vLLM queues/request timing and NVIDIA DCGM where available.
  2026-10-24 (A04): NVML GPU gauges and per-call Ollama request timing
  (`ollama-request-timing-v1`) on the laptop; the inference queue is recorded as unavailable
  because Ollama reports none. vLLM and DCGM are not installed there and remain open.
  2026-10-27 (M2, [ADR 0007](adr/0007-vllm-request-traces-and-server-metrics.md),
  [M2 record](gpu-measurement-access.md#m2-vllm-request-traces-server-metrics-and-dcgm-october-27-2026)):
  optional Compose vLLM v0.32.0 (`Qwen3-1.7B` BF16) runs on the laptop's GPU. Each model call's
  own queue, prefill and decode time is vLLM's request span, joined to the step by trace
  context (`vllm-request-trace-v1`), and its `/metrics` are sampled as 16 server-wide
  `inference.vllm.*` metrics; streamed calls record the runner's time to first output. Under
  bounded inference contention (`competing-openai-chat-v1`) the runner's requests waited
  842–1,096 ms in vLLM's queue against 0.02–0.08 ms clean, with prefill and decode unchanged.
  DCGM 4.5.2 runs too: device fields are measured, while its profiling fields read N/A on this
  GPU because WSL2 blocks GPM sampling, which works through the Windows driver, and are recorded
  `unavailable`. 2026-10-28 ([ADR 0008](adr/0008-windows-gpm-exporter-for-wsl2.md),
  [GPM record](gpu-measurement-access.md#m2-gpm-profiling-through-a-windows-side-exporter-october-28-2026)):
  a Windows-side NVML GPM exporter supplies that activity to WSL2 runs (`gpu.gpm.*.v1`); under
  inference contention SM utilization rose from 65–77% to 88% and DRAM bandwidth from 42–46% to
  64%. One of 1,809 exporter windows was dropped (a declared check failed). Sampling overhead was +0.6% and
  +1.7% in two attempts (no budget applied). Open until review and merge.
- [ ] Add retrieval telemetry from Qdrant requests and queue/service latency where observable.
  No retrieval metric is registered; retrieval is in-process BM25. 2026-10-24 (A04): each
  search records `retrieval-timing-v1` (service time apart from dispatch, index queue
  `unsupported`); 12 real searches took 46–117 µs of service time against 0.9–12.9 ms of
  dispatch ([A04 CPU record](gpu-measurement-access.md#a04-cpu-stall-cgroup-and-retrieval-timing-october-24-2026)). Qdrant and networked retrieval remain open.
- [ ] Add Prometheus collection and resource/service identity correlation.
- [ ] Extend rule attribution to CPU, inference, retrieval, none, and explicit uncertainty.
- [ ] Add CPU hardware saturation, inference, and retrieval views to the dashboard.
- [ ] Create bounded CPU, inference, retrieval, and mixed-contention injectors.
  2026-10-25 (A05, [ADR 0006](adr/0006-bounded-injectors-and-agent-replay.md),
  [injectors README](../services/injectors/README.md)): `services/injectors` has CPU spin
  processes, competing loopback-only Ollama requests, and an in-process retrieval index flood,
  run alone or mixed. Each has validated duration and resource caps, a watchdog, a child
  backstop, terminate/kill escalation, and confirmed cleanup that raises when unconfirmed
  (57 tests with real processes and threads). A real GPU experiment had every injector active
  and cleaned up on request ([A05 record](gpu-measurement-access.md#a05-bounded-injectors-and-replay-experiment-october-25-2026)).
  The retrieval flood also slows the runner's other threads, including its sampler (0.30–0.39 s
  median instead of 0.25 s), so it is not retrieval-exclusive. Open until review and merge.
  2026-10-27 (M2): the inference injector also loads a loopback vLLM server
  (`competing-openai-chat-v1`, same bounds); one real contended replay confirmed its cleanup.
  2026-11-10 (merged 2026-11-11 as PR #64, `902bec5`,
  [ADR 0011](adr/0011-prefill-flood-held-out-injection-method.md)): `PrefillFloodInjector`
  (`prefill-flood-openai-chat-v1`, long prompts with `max_tokens=1`) is added as a candidate
  held-out GPU method (110 injector tests at merge). Against real vLLM v0.32, two 20 s runs at
  concurrency 2 completed 104 and 104 requests with 0 failures and zero prefix-cache hits
  with the per-request nonce digits first (1,680 of 220,778 and 1,648 of 216,612 queried tokens
  hit when the run token came first). A formal hold-out needs `split-v3`, accepted by Rohit and
  Akshay; no evidence using this method may enter a dataset release before `split-v3` lists it in
  `held_out_injection_methods` (Akshay, review of PR #64). 2026-11-11: `split-v3` lists it
  (PR #70, merged 2026-11-12 as `386d494`). In the 2026-11-11 A06 preflight dry
  sweep on real vLLM, each flood had a median of 2,080 prompt tokens, every reply was exactly
  1 completion token, and cleanup was confirmed (`data/held-out/a06-20261111/preflight-dry-run/`).
  2026-11-12: the inference injector's `generated_tokens` is null, not 0, when no completed reply
  reported a token count, and `completions_without_generated_tokens` counts the replies without
  one (`test_competing_chat_tokens_*` and
  `test_competing_replies_without_token_counts_are_recorded_as_missing` in
  `services/injectors/tests/test_injectors.py`). None of the 108 recorded competing-chat logs in
  `data/evidence/` and `data/held-out/a06-20261111/` had a 0 total.
  2026-12-04 (branch `feature/prefill-flood-agent-experiment`, local, not pushed): a second
  source of held-out-method rows. `agentwatch_agent experiment --inference-method prefill-flood`
  runs the flood as a replay experiment's inference injector, so its rows carry
  `prefill-flood-openai-chat-v1` with `step-features-v1` features. It needs the vLLM backend, a
  task in the live split assignment's test task groups (`fix-window-count`, `fix-median-even` and,
  from split-v4, `fix-config-precedence`; `PREFILL_TEST_TASK_GROUPS`, pinned to the assignment the live contract selects) and at least
  512 prompt tokens, and refuses the other method's injector settings; `experiment.json` records
  the versioned method ID (`services/agent/tests/test_experiment.py`; `services/agent/tests`
  1,375 passed, 5 skipped in WSL Ubuntu; Ruff clean). `prefill-batch-20261204` was recorded with this branch
  before those refusals and the versioned ID existed: its 20 experiments ran on
  `fix-median-even` (a test task, so they are allowed) at the defaults, and their
  `experiment.json` records the method as `prefill-flood`. No dataset or label code reads that
  field (rows take the method from the injection logs, which name
  `prefill-flood-openai-chat-v1`), so the stored experiments stay as recorded. Open: review and
  merge; every held-out row so far is from one task on vLLM.

**Exit test:** Known isolated workloads exercise each resource and a clean control. Measurements
and attribution identify the affected class. Real GPU validation uses real inference hardware;
mock responses only validate plumbing. Missing signals and mixed contention remain explicit.

### Milestone 3 One instrumented coding agent

A02 progress (2026-10-16), [ADR 0002](adr/0002-agent-runner-evidence-and-tool-safety.md): the
runner exposes allowlisted `search_docs`, `read_file`, `apply_patch` (reviewed patches only) and
`run_tests` tools over two fixed tasks. 118 agent/sandbox tests cover rejected calls, tool and
model failures, limits, remote/local cancellation, cleanup, outages and replay. Local
verification on the final code: 749 Python tests with the dedicated PostgreSQL database and no
skips, Ruff, JavaScript lint/typecheck/13 tests/build (Node 22), Go format/vet/tests and both
Compose configurations passed. Agent tests passed 10 consecutive runs and the live integration
tests 15, after a test race in dashboard cancellation was fixed. Remote CI is not yet observed. Real Qwen3 1.7B runs on
the development Mac's Docker CPU, all kept: final-code run `30d40fd4-a062-4703-a690-aecc44390060`
**completed the task**: search, one rejected read, `read_file`, the correct patch, `run_tests`,
a final answer, and runner verification passing 5/5 tests. Its 13 steps closed with no gaps
and all 1,726 records were delivered; model calls took 17–68 s. Two earlier runs, on code
before the final edits, produced correlated live runs but did not finish:
`97fb140d-be6f-42f9-b31c-0d1ab305aabf` failed when a model request hit its 300 s socket
timeout, and `301307b7-b975-4e2a-ab9b-ce55f0b3ec32` (after lowering `num_ctx` to 4096) hit
the 900 s run limit. Their model calls took 38–199 s for about 22 output tokens, versus
17–68 s in the passing run with the same configuration; the cause of this variation is unknown.
Both failed runs searched, had one invalid read rejected, read `stats.py` and applied the
correct patch before stopping. All records were delivered and no step was left unfinished.
Overhead protocol `agent-overhead-v1` (30 alternating repetitions of the 55 ms fixture
suite): median 0.0547 s instrumented vs 0.0548 s uninstrumented, with +1.4 ms runner CPU per
repetition. The workload is shorter than the 250 ms sampling interval, so sustained sampling
cost is not characterized.

PR #27 review follow-up (2026-10-20): closures wait for delivery (otherwise they are
journaled for `resend`), cleanup actions run independently, setup failures close the run or
leave nothing behind, `resend` isolates refused records and verifies the final run state,
stale revisions are retried once, the root step fails with a failed run, signal handling is
lock-safe, placement reads honour cancellation and the deadline, overhead runs keep the task
ID and close on failure, and fixtures are pinned to LF. The `llm_demo` loop was migrated onto
the runner. 26 regression tests fail or hang on the previous head (c7cd269) and pass now. Local
verification: 766 Python tests with the dedicated PostgreSQL database and no skips (agent tests
10 consecutive runs), Ruff, JavaScript lint/typecheck/13 tests/build, Go, and both Compose
configurations passed. Real run `51b868fb-f838-4712-bf3e-cd1198d6000d` on this code completed
the task (verification 5/5, 13 steps, no gaps, placement measured on all 6 model calls). The
two changed dashboard empty-state messages were not checked in a browser.

GPU end-to-end validation (2026-10-20, reported by Benoy, who holds the evidence files): run
`63f8e154-e503-480c-845e-9c52ca612577` at commit `2dd827c` on an RTX 5070 Laptop GPU (8,151 MiB)
through Docker Desktop and WSL2, Ollama 0.35.1 with the GPU override, `qwen3:1.7b` (Q4_K_M,
context 4,096). It completed with verification 5/5, 13 steps, no unfinished steps, and 94 of 94
records delivered. Placement was measured on all 6 model calls with 100% of the model in VRAM.
This run predates the second and third review rounds below; their changes affect failure,
outage and replay paths, not the success path it exercised.
The first call took 4.89 s (4.29 s model load in a fresh container) and the others 0.19–0.54 s.
CPU PSI and the cgroup counter were measured in all 28 sampling rounds (median 0.250 s, max
0.253 s). One run was made; it was not repeated. This is a laptop GPU, not L4/GCP evidence.

Second review round (2026-10-20): the GPU probe's preflight uses `/readyz`; failed model calls
no longer time the placement read; overflowed records and refused completions defer the
closure; a dashboard closure is journaled so `resend` settles; an API outage at the start of a
run is recoverable (exit 3); a verification timeout is reported as such; local setup failures
are not attributed to the live API; refused records exit 5; and overhead runs use their own
`agentwatch-agent-overhead` service. 13 regression tests fail on `2dd827c` and pass now; a 14th,
for the overhead exit code, was written later and is counted in the third round.

Third round (pre-merge audit, 2026-10-20), from three independent reviews of every module:
`resend` maps outages to exit 3 and unusable journals to exit 2 instead of tracebacks; never
registered journals are refused, and an unconfirmed registration journals a closure so
`resend` closes the run; a journal without a closure exits 6, and `--fail-unclosed` closes it;
a completion refused after full delivery closes the run as failed (exit 5); after a queue
overflow, records stay journal-only so revisions arrive in order; an interrupted journal line
no longer swallows later entries; a remote closure is journaled before its refresh. In the
runner, steps end before shutdown and cleanup; a background-thread failure fails the run and
is listed in `background_errors`; the run limit has one wording, including for a tool cut
short by it; workspace copy failures leave no temporary directory; an unwritable output
directory is a setup failure; a remotely failed run fails its steps; the root step's queue
delay excludes runner start-up; and an abandoned request is recorded only if one was sent.
`overhead` validates its patch, maps registration failures to exit 4, cancels cleanly on
SIGINT/SIGTERM, keeps the measurement on a transient completion failure, and no longer
swallows closing-flush errors. `run_project_tests` now enforces timeouts shorter than its poll
interval (a suite finishing after its deadline was reported as passed). 27 regression tests
fail on the pre-round code, on behavior rather than imports, and pass now.

A fresh review of the third round's own changes found five more defects, now fixed: `resend`
after a refused completion stays at exit 5 on every rerun; an interrupted journal line stays
replayable after replay appends (it is marked when the journal is reopened); a background
error during shutdown fails the run; an adopted remote closure records the remote reason; and
`overhead` reports refused records with exit 5. Each has a regression test that fails when its
fix is undone (checked by reverting each fix in a scratch copy).

Verification on the final code (2026-10-20): 809 Python tests with the dedicated PostgreSQL
database and no skips, agent and sandbox tests in 5 consecutive runs, Ruff, JavaScript
lint/typecheck/13 tests/build, Go, and both Compose configurations. Real Qwen3 CPU run
`592ef981-f125-40e6-843a-5c2d8988765d` on the third-round code completed the task
(verification passed, 13 steps, no gaps, no cleanup or background errors, root-step queue delay
0.0002 s); the five final fixes do not touch the success path it exercised.

- [x] Integrate one Python agent and its tool dispatcher using the generalized client.
  Verified by the integration tests, the real CPU runs above, and Benoy's GPU run
  `63f8e154-e503-480c-845e-9c52ca612577`, each of which completed the task.
- [ ] Propagate run/step/trace context through model calls, code execution, and retrieval.
  Steps share run, trace and parent context inside the runner; trace context is not
  propagated into the Ollama server or the test subprocess.
- [ ] Freeze task inputs, model configuration, and replay state for repeatability.
  Task inputs are pinned by content hash and the configuration digest is registered. 2026-10-25
  (A05): `agent-replay-v1` replays a verified run's exact model inputs and tool calls, so the
  step path is fixed. Replays of one plan register one digest. On the GPU laptop, 5 clean
  baselines had an `agent-run` CV of 2.9% on the final code (3.4–4.3% earlier; gate ≤ 15%).
  Three of four source runs' first reply differed in every replay; the other replies matched. Only `fix-mean-empty` was
  replayed.
- [ ] Add actual container isolation and resource limits for executed code.
  A03 (2026-10-24), [ADR 0004](adr/0004-container-isolation-for-tool-execution.md) and the
  [sandbox README](../services/sandbox/README.md): `run_project_tests_isolated` runs a suite in a
  disposable Docker container. It has a private read-only staging copy and a read-only root, a
  bounded `noexec` `/tmp`, no `/dev/shm`, no network, uid 65534 with an empty capability
  bounding set and `no-new-privileges`, memory/CPU/process/file limits, and output drained into
  a bounded tail. A host deadline is enforced from creation onward, plus a backstop in a PID 1,
  non-dumpable wrapper the suite cannot signal, end or read. Leftovers are swept by a deadline
  label, and the image is digest-pinned and never pulled implicitly. Probe suites in
  `services/sandbox/tests/test_container.py` (60 tests) verify each boundary from inside the
  container. Each of 21 controls was also checked by removing it and confirming its probe fails.
  Every outcome (passed, failed, timed out, cancelled, resource limit, rejected request, start
  failure) is tested to remove its container and staging copy; a failed removal raises.
  Verified on Docker Desktop for macOS (arm64) and in CI on Docker Engine on Linux (amd64)
  (the PR #35 `python` job ran them with none skipped).
  Known limitation: a suite can exit 0 itself and appear to pass (see the threat model). Open
  until the agent runner switches to this executor (Benoy's integration); the agent still uses
  the trusted-fixture subprocess runner.
- [x] Bound task duration and preserve failure/cancellation evidence.
  Model-call, tool-call, test and run limits are enforced (real run `301307b7…` closed at the
  900 s limit), and cancellation ends every step with recorded cleanup. Service-confirmed
  cleanup remains A03.

**Exit test:** One agent task produces a complete trace with real model/tool/retrieval activity.
Repeat it cleanly and with controlled contention. Verify correlation, cleanup, and measured overhead.

### Milestone 4 Reproducible dataset and strong rule baseline

Data pipeline progress (2026-10-06), in `pipelines/data` and [the data card](data-card.md):

- [x] Step dataset schema `steps-v1` with column roles and leakage guards (merged in #1).
- [x] Run extraction from the API and local evidence with contract validation (merged in #2).
- [x] Extraction integrity (2026-10-08): bounded retries, failure instead of partial
  extraction, cursor and API row validation, duplicate-run detection across sources, an
  evidence hash covering telemetry, and per-run telemetry status. Verified against the live
  ingestion API on a test database with seven real runs; 100% line and branch coverage of
  `pipelines/data`.
- [x] One row per step with per-window resource readings (merged in #3).
- [x] Row and label integrity (2026-10-09), `steps-v1.1` and `labels-v1.1`: conditions taken from
  the result structure, schema validation of every column (type, nullability, allowed values,
  bounds), telemetry coverage and status, run checks and injection method as lineage, refused
  labels for runs with different workload output, and a label fingerprint covering rule values
  and labeling code. Golden test on a recorded run in `pipelines/data/tests/fixtures/`; 100%
  line and branch coverage of `pipelines/data`.
- [x] Verification review fixes (2026-10-11), `steps-v1.2`: flattening and labeling reject bad
  runs individually instead of failing a whole build; strict JSON validation of evidence (no
  boolean or string coercion); evidence kind, check names, and LLM agent evidence verified;
  telemetry coverage judged against the declared sampling interval, with the measured interval
  recorded. Verified against the live ingestion API with seven real runs.
- [x] Dataset build (2026-10-11): `make dataset` writes a release named by a content-derived
  `dataset_version` with `steps.parquet` and `manifest.json`; rebuilds reproduce it byte for
  byte, failed builds publish nothing, and every build (new or reused) writes a report listing its
  sources and rejections with host paths redacted. Plan and dependencies in [the data pipeline plan](data-pipeline-plan.md).
- [x] Single-resource labels and the excess-latency target from a frozen, hashed rule file
  (`labels-v1`), with unit tests in `pipelines/data/tests/test_dataset_labels.py`.

- [ ] Define labels, slowdown thresholds, noise treatment, mixed-resource labels, and ties.
  Single-resource labels, thresholds, and noise treatment are defined in `labels-v1.1`; mixed
  contention and ties are not defined there and fail labeling.
  2026-11-02 (D02, branch `feature/d02-label-rules-splits`, not merged): `labels-v2` (every
  confirmed resource in `label_resources`, noise, `mixed` and ties; fingerprint pinned) and
  frozen `split-v2` (held-out method `worker_queue_blocker`, test task `fix-window-count`,
  independence checks) are implemented as library code with synthetic-fixture tests in
  `pipelines/data/tests/test_replay_evidence.py`, `test_replay_labels.py` and
  `test_split_assignment.py`. Review fixes on 2026-11-03 reject symlinked files and conflicting
  replay identities, fingerprint the evidence reader and labeling dependencies, and label
  within-noise mixed steps without solo confirmation. All 700 data pipeline tests passed.
  Releases still use `labels-v1.1` and `split-v1`. Open: labeling
  a real recorded replay experiment (none is in the evidence store), Rohit's acceptance of
  [`eval-contract-v2`](evaluation-contract-v2-proposal.md), D03 wiring into releases, and
  split-v2 reproduction (build twice, identical split id and `rows_sha256`), possible only after
  D03 wires `make_split`.
  2026-11-05 to 2026-11-06 (D03, branch `feature/d03-dataset-v1`, not merged): `labels-v2`
  labels 5,603 real replay rows in `steps-v1.3+aafae73eb211`, Rohit accepted `eval-contract-v2`
  on 2026-11-05 (told to the owner directly; his PR approval is the written confirmation), and
  `split-v2+febe942a2b59` reproduced byte for byte from a copy of the evidence. Still open: the
  `mixed` scoring rule (proposal item 2, M02) and the merge of D02/D03.
- [ ] D03 — Allen: validated, versioned dataset v1 (`steps-v1.3`) for M02. 2026-11-05 to
  2026-11-06, branch `feature/d03-dataset-v1` (not merged): 54 replay
  experiments from Benoy's two deliveries (`d03-2026-11-04.zip` `5ee876a3…b5e0`,
  `d03-2026-11-05.zip` `9e82c41b…94b5`) curated into `data/evidence/`; release
  `steps-v1.3+aafae73eb211` (5,953 rows: 5,603 agent replay with `labels-v2+d803a9c6`, 175 CPU
  and 175 coding with `labels-v1.1+2c495a72`; 411 rejections recorded in build report
  `20261106T063357064753Z-e8ff44a7`); TFDV gate passed against the re-frozen
  `pipelines/validation/schema/steps-v1.3.pbtxt` (attempt `20261106T063456443931Z-e05881f1`,
  drift not compared because no release passed against the same schema); split
  `split-v2+febe942a2b59` under `eval-contract-v2` (`9b55506c`): train 2,028 / validation 0 /
  test 3,925, class balance met, leakage passed (observed maximum AUC 0.974242 against the 0.98
  bound), independence passed, held-out method and mixed in test met. A rebuild and resplit into
  empty stores reproduced the release name, Parquet bytes, split id and per-split `rows_sha256`;
  integrity rebuilt the release with 0 problems; `data/*.dvc` committed in `583b52e`.
  `split-v1+58e921fa846a` on `steps-v1.2` still loads with `evaluation-contract-v1.toml` and
  `steps.pbtxt`. Tests: `uv run pytest` with `AGENTWATCH_TEST_DATABASE_URL` on a throwaway PostgreSQL 17 (2,030
  passed, 0 skipped),
  `uv run --project pipelines/validation pytest pipelines/validation` (85 passed),
  `uv run --project pipelines/orchestration pytest pipelines/orchestration` (95 passed),
  `uv run --project pipelines/versioning --frozen pytest pipelines/versioning/tests` (9 passed in
  a checkout path without spaces; see the pipeline README for the space issue). Details in
  [the data card](data-card.md#dataset-v1-steps-v13aafae73eb211) and
  [ADR 0009](adr/0009-combined-dataset-release-and-split-v2.md). Open: review and merge,
  a non-empty validation split, the `mixed` scoring rule (M02), drift
  against a same-schema baseline, and the `steps-v1.3` slice report.
  2026-11-07 review fixes: replay intervals below 1 ns (including zero/negative values) or
  outside finite nanosecond range reject the entire experiment as `declared_interval_invalid`.
  Format 3 release `steps-v1.3+aafae73eb211` adds per-kind/per-column `missing_by_kind`
  counts including zeros, preserving global totals and older immutable releases. Rebuilt
  5,953 rows / 411 rejections; gate `20261107T073356282259Z-101baa67` passed; split
  `split-v2+febe942a2b59` passed leakage, class balance, and independence checks.
  Tests: full PostgreSQL-17/Docker-backed suite 2,040 passed (no skips), final affected
  data/model/contract suites 1,060 passed (including four later regression cases), Ruff passed;
  validation 85, orchestration 95, versioning 9 passed. `make push-dataset` uploaded the reviewed
  objects; a clone with an empty cache pulled through the public remote and reproduced the
  Parquet, manifest, schema, split file and every split row hash byte for byte (commands and
  full SHA-256 values in the data card's Review fixes section). Final CI and two fresh qualified
  approvals remain outstanding; D03 stays open.
- [ ] Choose whether the regression target is observed queue time or estimated excess latency.
- [ ] Generate clean, isolated-contention, and mixed-contention replays over fixed tasks.
  2026-10-25 (A05): `make agent-experiment` writes clean, `cpu`, `inference`, `retrieval` and
  `mixed` replays, plus an `experiment.json` manifest and `injections/` logs that keep the
  conditions out of replay evidence. Four real runs of the protocol on one task are recorded; the second task,
  repeats and labels for these replays (D02) are open.
  2026-11-05 (D03 evidence): Benoy recorded 50 more experiments at `c6b4333` on both tasks,
  including a 45-experiment batch declared before recording (count, interleaved order, stop
  rule); 46 of the 54 experiments are labelable and 8 failed `stable_baseline` and are kept as
  evidence. Open until D03 is merged.
- [x] Store versioned Parquet datasets with GCS/DVC or an explicitly chosen equivalent.
  DVC versioning is in place (2026-10-18): `make add-evidence` curates runs into an immutable
  evidence store, `make version-dataset` verifies and snapshots the evidence and dataset stores,
  and `pipelines/versioning/tests` shows a fresh clone rebuilding a versioned release byte for
  byte through a local remote. The GCS remote `gs://agentwatch-dvc/agentwatch/dvc` holds the
  shared release `steps-v1.2+5954f97ef8b2` (2026-10-27), with `data/*.dvc` committed; a fresh
  clone with no Google login pulled it (`make pull-dataset`, public HTTPS remote) and ran
  `make pipeline-run` successfully. The DAG pushes only when `AGENTWATCH_DVC_PUSH_REMOTE` is set.
  2026-11-06 (D03, not merged): `steps-v1.3+aafae73eb211` and the 54 replay experiments are
  versioned locally (`data/*.dvc` in `583b52e`). 2026-11-07: both these objects and the format 3
  successor were pushed; public fresh-clone pull/rebuild verified (see D03 above).
- [x] Validate data with TFDV or an explicitly chosen equivalent (2026-10-12): `make
  validate-dataset` checks a release with TFDV 1.21 against the frozen schema in
  `pipelines/validation/schema/steps.pbtxt`; Parquet types that differ from the release's contract
  are refused, schema anomalies fail the gate, and drift against the previous passing release is
  reported. Each attempt commits its result and statistics as one directory (2026-10-13). Gate
  tests at 100% line and branch coverage. 2026-11-06 (D03, not merged): `steps-v1.3` releases are
  gated against `pipelines/validation/schema/steps-v1.3.pbtxt`; `steps.pbtxt` stays for
  `steps-v1.2`. Drift is compared only against a release that passed against the same frozen
  schema, so drift against `steps-v1.2` is not available for dataset v1.
- [x] Freeze splits grouped by task and related replay to prevent leakage (2026-10-13): `make
  split-dataset` splits only releases with a passing quality-gate verdict, 70/15/15 by hashed
  `task_id` from the evaluation contract, keeps non-measured runs out of test, records per-split
  row hashes, and runs the contract's single-feature AUC leakage check on the training split
  (`test_dataset_splits.py`, 100% line and branch coverage). Unseen tasks still depend on a real
  `task_id`. 2026-11-06 (D03, not merged): `split-v2` (frozen assignment, grouped by
  `task_group`) is wired into `make_split` and `load_split` with class balance, membership-based
  leakage, the D02 checks and a report-only design-encoding check (`test_dataset_splits.py`).
- [x] Orchestrate the dataset stages with Airflow (2026-10-24): the `agentwatch_dataset` DAG in
  `pipelines/orchestration` runs acquire → build → validate → split → version → push →
  summarize, each in its stage's own environment, with only the DVC push retried
  (`pipelines/orchestration/tests`). Run end to end with `make pipeline-run` on the shared
  `steps-v1.2+5954f97ef8b2` evidence and with a new recorded run added. Committing
  `data/*.dvc` from the DAG is open.
- [x] Optimize the dataset DAG from its Gantt-chart timings (2026-10-26): `make pipeline-setup`
  prepares the stage environments and warms TensorFlow (first run 35.1 s → 10.5 s on the shared
  release), and the slice report runs beside versioning, confirmed overlapping under the
  scheduler. Timings in the data pipeline plan, "Pipeline flow optimization". Documentation audit
  2026-10-27: the linked 2026-10-24 Gantt capture predates these measurements; matching
  before/after screenshots remain open.
- [x] Alert Slack from the dataset DAG (2026-10-25): every task's final failure, and findings of
  a successful run (drift, rejected-run share over a declared 10%, leakage check not passed,
  version not pushed), posted with every successful run's summary, through an incoming webhook
  read from `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL` or the checkout's `.env`
  (`pipelines/orchestration/tests/test_alerts.py`, `test_dag.py`). Delivered to a real Slack
  channel on 2026-10-26 from `make pipeline-run`: a findings summary and a failed-task alert.
- [x] Slice each release for bias at the data level (2026-10-26): `make slice-dataset` reports
  per-slice rows, label balance, missing readings, split coverage, and rule agreement, flags
  slices against thresholds declared before evaluation, and lists mitigations and balancing
  weights (`pipelines/data/tests/test_dataset_slices.py`). Run on `steps-v1.2+5954f97ef8b2`: 17
  flags, summarized in the data card's "Slices and bias". Model-level slicing is open.
- [ ] Hold out unseen tasks and at least one injection method.
  2026-11-06 (D03, not merged): `split-v2+febe942a2b59` holds out injection method
  `worker_queue_blocker` and task group `fix-window-count` (held-out check met, independence
  passed). Open: training has one task group and validation is empty, so unseen-task results
  rest on one task.
  2026-11-11 (split-v3, PR #70, merged 2026-11-12 as `386d494`): `split-v3`
  (`split-assignment-v3.toml`, `dc2c4c92`) under `eval-contract-v3` (`1cab0cbe`) holds out
  `worker_queue_blocker` and `prefill-flood-openai-chat-v1`, declares test task groups
  `fix-window-count` and `fix-median-even`, holds the A06 natural-overload sweeps out of every
  split by protocol hash, splits only `step-features-v1` rows, and sends whole experiments of the
  training task to validation by hash ([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md),
  `pipelines/data/tests/test_split_v3.py`, `test_dataset_splits.py`). On dataset v1,
  `split-v3+932b2df410a7`: train 1,755, validation 273, test 3,575; leakage, class balance,
  independence and mixed in test passed. The held-out-method check is `not_met`: neither method
  has a `step-features-v1` row in this release. Validation holds three experiments of the
  training task (weak calibration evidence; see the ADR). 2026-11-12: `eval-contract-v3` set
  to `accepted` in #70 at Akshay's request (identifier `b9f20820` to `1cab0cbe`, split
  `split-v3+95309c38a53e` to `split-v3+932b2df410a7`, same rows); approved at `f229a4c` by
  Akshay and Benoy, and at `b966f39`, after `main` was merged in with no code change, by Allen
  and Benoy. Open: training still has one task group; the natural-overload rule runs on
  synthetic rows only. A split row with no experiment is refused (2026-11-12, after Benoy's
  review), so an untagged sweep row cannot reach train; the PR that ingests sweep replays must
  still write `protocol_version` and `protocol_sha256` on every row and test that they are held
  out.
  2026-11-15 (not merged, `feature/replay-task-suite`): three new tasks for the replay data
  request, `fix-config-precedence`, `fix-fahrenheit-offset` and `fix-slug-case`. Fixture tests
  fail unpatched and pass only with the documented patch (`services/agent/tests/test_tasks.py`).
  Live check on Ollama `qwen3:1.7b` (GPU, 5 sequential runs per task, declared before running:
  usable when at least 4 of 5 pass): each passed 5 of 5. Plan shapes did not vary with task
  structure: `fix-config-precedence` ran 8 steps (no `run_tests` call by the model), the other
  two 11 steps, and the model read one file in every run. `fix-retry-delay`, whose fix needed two
  documents, failed 0 of 5 in revision 1 (its `retry_policy` query matched nothing) and 0 of 5 in
  revision 2 (both sections retrieved, wrong patch chosen); it was dropped before merge. Run
  evidence is local (`.data/task-reliability-20261115*`) and is not dataset evidence. Planned
  then: their train or test assignment would get `split-v4`, approved by Rohit and the owner,
  before any batch was recorded. That is not what happened: `replay-batch-20261115`,
  `replay-batch-20261117` and `prefill-batch-20261204` were recorded first, and `split-v4` was
  proposed by Benoy on 2026-12-04, after them. Rohit's approval was not obtained.
  2026-12-04 (branch `feature/dataset-v2-split-v4`, local, not pushed): `split-v4` and
  `eval-contract-v4`, proposed by Benoy ([ADR 0019](adr/0019-split-v4-second-test-task.md)),
  keep every `split-v3` rule and add `fix-config-precedence` as a second test task.
  `eval-contract-v3` is kept as `evaluation-contract-v3.toml` (`1cab0cbe`). Dataset v2
  (`steps-v1.3+ad7d56dd4344`) adds the 270 experiments of `replay-batch-20261115` and
  `replay-batch-20261117` to the store; the quality gate passed and
  `split-v4+5d63eb1143b5` trains on three task groups and tests on two, with class balance,
  leakage (0.976469 against 0.98) and independence passed
  ([data card](data-card.md#dataset-v2-steps-v13ad7d56dd4344);
  `pipelines/data/tests/test_split_v4.py`, `test_split_v3.py`, `test_dataset_splits.py`;
  `uv run pytest pipelines/data/tests` 1,331 passed). Unseen tasks can now be evaluated. Open:
  the held-out method is still `not_met` (no prefill-flood or `worker_queue_blocker` rows), and
  the split's held-out check asks for every listed method while the contract asks for one.
  2026-12-04 (same branch, local): dataset v3 (`steps-v1.3+9e9fc3e93ff8`) adds
  `prefill-batch-20261204`: 20 vLLM replay experiments on `fix-median-even` with the
  prefill-flood inference injector (`feature/prefill-flood-agent-experiment`, local), recorded
  under a declaration fixed before recording. It adds 84 `inference` rows of the held-out method,
  only in test. The evidence store now keeps vLLM runs' `vllm-metrics-changes.jsonl`
  (`test_replay_store.py`). Quality gate passed; `split-v4+4191d0481638` has three test task
  groups; integrity verified
  ([data card](data-card.md#dataset-v3-steps-v139e9fc3e93ff8)). Open: the split's check reports
  `not_met` for want of `worker_queue_blocker` rows, so the promotion gate must count methods as
  the contract does. Every held-out row is from one task on vLLM.
  2026-12-04 (same branch, local, review fixes): the live contract's identifier `cea1ed2a`, which
  both `split-v4` files record, is pinned by `test_split_v4.py` and recorded in
  [the evaluation contract](evaluation-contract.md); `split-v4` is made and read end to end with
  the live contract, and a `split-v3` file read with it is refused (`test_dataset_splits.py`); a
  stored `vllm-metrics-changes.jsonl` must hold one JSON object per line
  (`test_replay_store.py`; every line of the 220 stored files is one). The documented commands
  for the frozen M03/M04 pair now pass the `eval-contract-v3` file, since the default contract
  is v4 ([model training](model-training.md#running-it)).
  2026-12-04 (local, `feature/agent-tasks-second-set`): four more tasks, revision 1, to widen
  task variety: `fix-page-offset` (page start off by one), `fix-price-rounding` (cents
  truncated instead of rounded half up), `fix-duration-hours` (hours unit missing) and
  `fix-limit-default` (option default of 0 rows instead of 50); then four more, also revision 1:
  `fix-password-minimum` (exclusive length bound where the documented minimum is inclusive),
  `fix-export-separator` (default separator `;` instead of `,`, fixed in the settings file),
  `fix-rank-ties` (tied scores listed by name Z to A instead of A to Z) and `fix-tag-spaces`
  (inner runs of spaces not collapsed). Fixture tests fail unpatched and pass only with the
  documented patch, and searching each task's title ranks its contract document first
  (`services/agent/tests/test_tasks.py`; for the two one-document tasks this shows only that the
  contract is found). 2026-12-05: a task-development pilot on Ollama `qwen3:1.7b` (5 runs per
  task, not evidence) passed all eight 5 of 5. Four of them first needed revised wording, since
  the model chose a wrong patch; `services/agent/README.md` lists each revision. 2026-12-05
  (recording): `replay-batch-20261205` recorded all eight, 4 rounds and 384 experiments on GPU
  Ollama `qwen3:1.7b`, and every task passed its declared solvability preflight 5 of 5; the
  recording and its result are described in PR #138 (`feature/split-v6-new-test-tasks`). Open:
  vLLM solvability is not measured, and the split is declared in split-v6, not on this branch.
  2026-12-06 (local, `feature/cpu-contention-live-timings`): five more tasks, revision 1, as new
  task groups for a fresh test split: `fix-festival-days` (inclusive date range missing its last
  day), `fix-title-sort` (titles sorted case-sensitively instead of ignoring case),
  `fix-basket-default` (a caller's empty basket replaced because the check is falsy, not
  `is None`), `fix-phone-digits` (dots, spaces and brackets kept, fixed in the format file) and
  `fix-timeout-units` (milliseconds multiplied by 1000 instead of divided). Fixture tests fail
  unpatched and pass only with the documented patch, and searching each task's title ranks its
  contract document first (`services/agent/tests/test_tasks.py`). Open: no model has run them,
  so solvability on `qwen3:1.7b` is not measured, and their split assignment is not declared.
  2026-12-06 (later, same branch): declared as `split-v10`'s five test task groups before any of
  them was recorded ([ADR 0026](adr/0026-split-v10-fresh-test-tasks.md)); solvability is still
  not measured.
  2026-12-06 (later): `fix-title-sort` failed its first solvability pilot (0 of 5: the model
  always applied the Z-to-A decoy); its decoy became a length sort (`2adde87`) before any
  recording, after which the pilot passed 5 of 5. Recorded solvability: 5 of 5 for every task on
  GPU Ollama (`replay-batch-20261206`) and 3 of 3 on vLLM (`prefill-batch-20261206`).
- [x] Exclude injection configuration and label-generation metadata from model features
  (`LEAKY_COLUMNS` in `schema.py`; enforced by `test_leaky_columns_are_never_features`).
- [ ] Evaluate the expanded rule baseline before training the learned model.
  2026-10-26 (M02): `make rule-baseline` evaluates `rules-v1` against `eval-contract-v1`
  ([rule baseline](rule-baseline.md), `pipelines/model/tests`). On the interim
  `steps-v1.2+5954f97ef8b2` split it reports blocked by the leakage check, with no metrics.
  Open until a release covering all four classes and mixed contention passes that check.
  2026-11-06 (D03, not merged): `steps-v1.3+aafae73eb211` covers all four classes and `mixed`,
  and its split passes the leakage check, but `make rule-baseline` refuses it because `mixed`
  has no scoring rule until M02 (`pipelines/model/tests/test_rule_baseline.py`).
  2026-11-10 (M02): `mixed-scoring-v1` scores `mixed` steps for the rules and the model (naming
  any confirmed resource is correct; `mixed_joint_only` reported apart; per-resource F1 beside
  macro F1), and adds the mixed-contention gain gate (`pipelines/model/tests/test_mixed.py`,
  `test_comparison.py`). Tested on synthetic rows only. Open: dataset v1's test split mixes two
  feature definitions, which evaluation refuses, so no rule metrics exist yet.
  2026-11-11 (M02, PR #71 on branch `docs/m02-rule-baseline-report`, stacked on PR #70
  `feature/split-v3`, merged 2026-11-12; rerun 2026-11-12 at commit `f229a4c`): first real rule
  report, `rules-v1+1bf54c19` on `split-v3+932b2df410a7` under `eval-contract-v3` (`1cab0cbe`,
  accepted), 3,575 `fix-window-count` test steps. Macro
  F1 0.200 (no interval: one test task); clean `none` rate 0.731 and baseline-and-clean 0.749,
  both **fail** against 0.95; mixed slice hit rate 0.049 over 82 steps; `rules-v1` predicts no
  excess-latency fraction (constant-reference MAE 0.194 and 0.233 against the 0.10 limit); 9
  gates `not_evaluated`. Two runs gave byte-identical reports, and the predictions match the
  first runs under the proposed contract
  ([rule baseline](rule-baseline.md#results-on-dataset-v1)). PR #71 merged 2026-11-12.

**Exit test:** Rebuild labels and features from recorded evidence. Validate schema, missingness,
class balance, baseline noise, split independence, and feature leakage. Report rule metrics on the
frozen evaluation sets without tuning against them.

### Milestone 5 Learned attribution and serving

- [ ] Train LightGBM resource classification and latency-fraction regression.
- [ ] Track data versions, parameters, metrics, and artifacts in MLflow.
  2026-11-15 (PR #81, merged as `a8518ee`): `make tune-candidates`
  searches a 162-point grid declared in `tuning.toml` (`tuning-v1+f729092b`, committed first) on
  the validation split only and logs every point as a nested MLflow run. Both models beat
  `training-v1` by more than the declared 2% margin on validation (classifier log loss 0.1579 to
  0.1462, regressor MAE 0.0524 to 0.0476), so `training-v2+fd027e8a` became `training.toml`
  before test was scored. On test it is slightly worse than `training-v1` (macro F1 0.787
  against 0.790, MAE 0.077 against 0.076), within what one test task cannot separate; reported,
  not reversed ([model training](model-training.md#tuning-and-training-v2),
  `pipelines/model/tests/test_tune_candidates.py`). Validation is 273 steps from one task. A re-run
  with the shipped code (MLflow `b9e3cae3`) reproduced the search and the proposal byte for byte.
  2026-11-15 (PR #82, merged as `2fb5561`):
  `make model-analysis` draws confusion matrices, a model comparison, TreeSHAP feature importance
  and tuning sensitivity from evaluated reports, training nothing ([model
  training](model-training.md#result-figures-and-shap),
  `pipelines/model/tests/test_model_analysis.py`).
  `pipelines/model/notebooks/model_pipeline_colab.ipynb` runs pull, split rebuild, tuning
  (optional), training, calibration and the figures; it was executed end to end in a clean Linux
  container the way Colab runs it, not yet on Colab itself.
  2026-11-15 (branch `feature/model-bias-check`, stacked on the figures branch, not yet merged):
  `make bias-check` compares each slice's correct-attribution rate (condition, telemetry readings,
  contention) with the overall rate against thresholds declared in `bias.toml` (`bias-v1`, committed
  first: flag above a 0.10 disparity, 30-step minimum) and decides a condition-weighted mitigation
  on validation only ([model bias](model-bias.md), `pipelines/model/tests/test_bias_check.py`).
  Weighting cut the worst validation disparity from 0.118 to 0.092 within the 5% log-loss trade-off,
  so the declared rule made `training-v3+71c4dd58` (training-v2 with condition weights)
  `training.toml`; the margin is one step on a 34-step slice, so the mitigation's evidence is
  inconclusive. On test both models still flag contended steps (about 0.84 against 0.94 overall) and
  single-class contention (0.73 to 0.74); weighting does not add the missing `cpu_sandbox` and
  `retrieval` evidence.
- [ ] Compare models and rules on the same held-out tasks and contention cases.
  2026-10-26 (M03): `make train-candidates` trains the classifier and regressor on the training
  split (`training-v1`), compares them with `rules-v1` on identical rows against
  `eval-contract-v1`, and logs every attempt, including blocked and failed ones, to MLflow
  ([model training](model-training.md), `pipelines/model/tests`). At that date no evaluable
  release existed; the first real run follows.
  2026-11-11 (M03, PR #72 on branch `docs/m03-m04-first-results`, stacked on #71 and #70, both
  merged 2026-11-12; rerun 2026-11-12 on #70's code at `f229a4c`):
  first real run, `training-v1+a34ea0be` on `split-v3+932b2df410a7` (`eval-contract-v3`
  `1cab0cbe`, accepted), in a Linux container with LightGBM 4.7.0, MLflow run
  `b7afc8c3c2c04ec39ff9accba103e255` (local). Macro F1 0.790 against the rules' 0.200 on the
  same 3,564 test steps; clean `none` rate 0.991; mixed-contention macro F1 0.534 against
  0.047; excess-latency MAE 0.076 (limit 0.10). Every evaluated gate passes; six are
  `not_evaluated`, including the held-out-method gate: dataset v1 has no `step-features-v1`
  row of a held-out method. A second run reproduced the report, predictions and both models
  byte for byte, and the predictions and models match the 2026-11-11 runs under the proposed
  contract ([model training](model-training.md#results-on-dataset-v1)). One test task, so no
  interval and no causal claim. PR #72 merged 2026-11-12 as `d67303c`. Open: more than one
  task group in training and test.
  2026-11-12 (PR #74, merged 2026-11-12 as `5c63c27`): `sweep-truth-v2` is a versioned
  label rule in `pipelines/data` for the frozen A06 sweeps (v1 was the rule as agreed on #70; v2
  is it after Akshay's review of #74), label version `sweep-truth-v2+c211f3e8`
  ([data card](data-card.md#sweep-truth-rule-sweep-truth-v2-held-out-a06-sweeps-only),
  [design](superpowers/specs/2026-11-12-sweep-truth-rule-design.md)). The contract test
  `tests/contract/test_sweep_truth_frozen.py` pins both sweeps' truth counts and their step,
  step-summary and truth hashes (skipped when the DVC data is not pulled). It labels only.
  2026-11-12 (A06 PR 3, `feature/a06-held-out-scoring`, not yet merged; #74 merged as `5c63c27`):
  `score-held-out` scored `rules-v1` and the frozen M03 classifier with its M04 calibration
  (`training-v1+a34ea0be`, `calibration-v1+08119e78`, `split-v3+932b2df410a7`) on the same
  1,740 held-out A06 model calls, against the `sweep-truth-v2+c211f3e8` queue, slowdown and
  clean-batch truths, attempt `20261112T222540Z-d3316f` at `8d414c2`, rerun with the same scores
  as `20261113T011157Z-f2e0c7` at `52df567` ([capacity record](capacity-record.md#attribution-baseline)). `rules-v1` missed every queued
  call (1.000); the classifier missed 0.288 (0.161–0.482), abstained on 0.130, and on the
  unseen task `fix-median-even` missed 0.276 (0.150–0.480). It is a descriptive baseline
  with no gate, one sweep per configuration and one unseen task. Stays open for M2 PR 4's
  inference rule, which will be scored by the same command, and for an evaluable release.
  2026-11-12 (PR #78, branch `feature/held-out-feature-availability`, after A06 PR 3 #76 merged as
  `93e4d49`; not yet merged): `make held-out-feature-availability` compares the frozen classifier's
  features on its 1,707 single-class train rows and the same 1,740 held-out rows, descriptive only
  ([model training](model-training.md#feature-shift-on-held-out-rows),
  `pipelines/model/tests/test_feature_availability*.py`). The timing features holding 0.894 of the
  gain are present on every held-out row; the four missing on every held-out row hold 0.106 and were
  mostly missing in train too. The held-out model calls are slower than the train steps (median
  `execution_seconds` 0.71 s against 0.15 s) but almost all lie inside the train range (0.8% above
  its maximum). The effect of either on the held-out misses was not tested.
  2026-12-04, review fixes 2026-12-05 (PR #127, `feature/evaluate-promotion-gates`): the four
  promotion gates that were always `not_evaluated` are now evaluated ([evaluation
  contract](evaluation-contract.md#generalization-and-evidence-gates)); no contract value or
  version changed. `make train-candidates` judges unseen tasks (a disjointness check, which its
  `check` field states) and the contract's held-out-injection-method count on the split's rows,
  read generically from `task_group`/`task_id` and `injection_method`, with per-test-group and
  per-method metrics reported, not gated. `make calibrate` judges instrumentation overhead from
  the A07 verdicts that `pipelines/model/overhead-evidence.toml` (`overhead-evidence-v3`) accepts,
  and attribution latency from one `attribution-latency-v1` report given with its SHA-256. The
  declaration names the acceptance protocol verdicts must record
  (`instrumentation-overhead-acceptance-v2`) and `required`, protocol v2's three measurements on
  `rtx5070-laptop-wsl2`; the gate passes only when each has an accepted verdict that is
  `within_budget` with no deviated attempt, fails on any `over_budget`, lists what is missing
  otherwise, and never passes on a declaration that requires nothing. Each accepted entry's
  `reason` must say the verdict holds every attempt for its protocol and host, or name the
  attempts it leaves out (checked in review, not by the gate). It accepts nothing under the strict
  rule (only a verdict within its protocol with no deviation counts; none recorded so far
  qualifies), so overhead stays `not_evaluated`. The strict rule was proposed by Benoy Joseph
  (benoyj20); it is accepted only through approval of PR #127 by the repository owner and sole
  CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb), and until both
  approve it is a proposal. The latency report counts only when it names this contract and limit,
  measured the calibrated pair (identity values must be nonempty strings), has
  `synthetic_workload: false` and records `status: completed`, with at least `MIN_LATENCY_STEPS` =
  30 steps (declared 2026-12-04 before any real-pair measurement, reused from `bias-v1`'s minimum
  slice size; a floor, not a confidence bound), and with `model_states_seen` exactly the final
  ready state. The only report generator here is synthetic, so the latency gate cannot pass on
  this PR's tools; the committed synthetic-pair reports count for no pair. Malformed `groups`,
  `model_states_seen`, `serving_key_changed` or never-visible counts give `not_evaluated` with the
  reason instead of a crash; `held_out_injection_methods` must be at least 1; a `not_evaluated`
  generalization gate is carried without the metrics note; `LATENCY_SHA256` without
  `LATENCY_REPORT` exits 2. On data shaped like dataset v1 (one training and one test task group,
  no held-out-method row) unseen tasks is `inconclusive`, held-out method `fail`, and promotion
  stays blocked (`test_dataset_v1_shaped_data_still_blocks_promotion`); the pipeline was not rerun
  on dataset v1 itself. History: the declaration was first committed as `overhead-evidence-v1`,
  requiring and accepting nothing; v2 added the acceptance protocol and the required measurements
  before any verdict was accepted. Verified in WSL Ubuntu with synthetic fixtures only:
  `pipelines/model` 660 passed on 2026-12-05 (LightGBM tests included); Ruff check and format
  clean. Open: the overhead verdicts themselves, measured under protocol v2; a latency report of
  real agent runs on a real calibrated pair, and a committed record of which latency run counts
  (deferred: no real-run report exists in PR #127 to declare, and which run counts belongs with
  PR #132's real-pair measurement); more than one task group in test and in training;
  held-out-method rows in a release; approval of the strict rule as above.
  2026-12-04 (branch `feature/step-features-v2`, local and unmerged, no PR): evaluation 1 on
  dataset v3 (`steps-v1.3+9e9fc3e93ff8`, `split-v4+4191d0481638`) passed nine contract gates but
  failed the bias check. The `cpu_sandbox` weakness was first seen on test (test recall 0.27,
  mostly predicted `none`; single-class contention correct 0.816 against 0.954 overall) and then
  confirmed on validation (0.828 against 0.954, disparity 0.126 > 0.10). Cause: the
  `step-features-v1` CPU features are missing on most training rows. The `step-features-v2`
  design was fixed before evaluation 2 and before any model was trained or scored on its rows
  ([ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)): every v1 feature
  unchanged plus four CPU counter features from the readings that bracket each step, matched by
  clock and metric only, computed from counters every journal since October 25 already
  records. Added `steps-v1.4` (four FEATURE columns, `contracts/steps-v1.4.json`,
  `steps-v1.4.pbtxt` frozen from the golden fixture release), `split-v5` and `eval-contract-v5`
  (`eval-contract-v4` kept, `cea1ed2a`), `overhead-evidence-v4` (still empty; it names the acceptance protocol and the three required measurements), 18
  `MODEL_INPUTS`, and worker serving of `step-features-v2` rows only (a 14-input pair is
  refused). Verified in WSL Ubuntu with synthetic fixtures (targeted: features, attribution,
  `pipelines/data/tests`, the touched model and worker tests): 1,883 passed, none skipped,
  PostgreSQL tests included; the TFDV gate tests in Docker 85 passed; web lint, typecheck and
  326 tests passed. Read-only on the recorded replay evidence (756 journals, 8,568 steps): v1
  values unchanged on every row, counter features present on 3,547 of 3,780 model calls, all 756
  retrievals and 2,044 of 3,276 tool steps. Open: no `steps-v1.4` release, split or model yet
  (evaluation 2); re-freeze `steps-v1.4.pbtxt` from the first real release.
  2026-12-04 (same branch, review fixes, local): the worker keeps a step pending until each
  counter metric on its clock has a reading at or after its finish, or the run closes, so no
  row is stored with counter inputs null only because the closing reading was late; a clock
  without counters never waits (`test_attribution_store.py`). `eval-contract-v5` pins
  `steps-v1.4`, and a split of a release with no row of the assignment's feature definitions
  is refused by name. A step whose counter features fail validation is isolated per step in
  the worker, release rows and held-out rows. The quality gate refuses a release checked
  against a frozen schema of another schema version, naming both (the `make validate-dataset`
  default is now `steps-v1.4.pbtxt` while only `steps-v1.3` releases exist; pass
  `VALIDATION_SCHEMA=pipelines/validation/schema/steps-v1.3.pbtxt` for those). The web view reads
  stored `step-features-v1` rows with the v1 definition, in their own group, and checks the v2
  counter lineage. Verified in WSL Ubuntu: the full Python suite 4,266 passed, 32 skipped (28
  Docker container tests without `AGENTWATCH_TEST_DOCKER`, 4 contract tests without the DVC
  held-out data), PostgreSQL tests included; the TFDV gate tests in Docker 86 passed; web lint,
  typecheck, 329 tests and build passed. Open: the bracket width is not bounded (ADR 0020,
  limitations).
  2026-12-04 (same branch; versioned in `data/datasets.dvc`, `55855a46…`, 43 files): first
  `steps-v1.4` release,
  `steps-v1.4+0281b301593d` (build report `20261204T222912499828Z-ea896395.json`), built from
  the same 394-entry evidence store as dataset v3: 36,308 rows and 623 rejections, as for v3.
  The four counter features are present on 84.2% of rows (model calls 90.9%, retrievals 100%,
  tool steps 74.0%; `cpu_sandbox`-labelled rows 70.2%). `steps-v1.4.pbtxt` was re-frozen from
  it (adds `value_count { min: 1 max: 1 }` to 25 nullable columns) and the TFDV gate passed
  (attempt `20261204T223209505148Z-dd24c209`); gate tests in Docker 86 passed. Split
  `split-v5+c98bdd1fd1b1`: train 19,045, validation 4,173, test 12,740 rows; leakage, class
  balance and independence passed; held-out methods `not_met` because no test row holds
  `worker_queue_blocker` (the contract's one held-out method is met by prefill-flood rows).
  2026-12-04 (branch `feature/evaluate-promotion-gates`, local, review fixes): the declaration is `overhead-evidence-v2`. It
  names the acceptance protocol verdicts must record (`instrumentation-overhead-acceptance-v2`,
  written by `feature/overhead-protocol-v2`) and `required`, protocol v2's three measurements on
  `rtx5070-laptop-wsl2`; the gate passes only when each has an accepted verdict that is
  `within_budget` with no deviated attempt, fails on any `over_budget`, and lists what is
  missing otherwise; a declaration that requires nothing never passes. The latency gate is
  `inconclusive` below `MIN_LATENCY_STEPS` = 30 measured steps (decided 2026-12-04 before any
  real-pair measurement; `bias-v1`'s minimum slice size) and requires `model_states_seen` to be
  exactly the final ready state. Malformed `groups`, `model_states_seen`, `serving_key_changed`
  or never-visible counts (including `false`) give `not_evaluated` with the reason instead of a
  crash; `held_out_injection_methods` must be at least 1; a `not_evaluated` generalization gate
  is carried without the metrics note (`pipelines/model/tests`, 652 passed in WSL Ubuntu; Ruff
  clean). Open: the overhead verdicts themselves (and where those files live), measured under
  protocol v2.
  Combined with `feature/step-features-v2`, it is declared as `overhead-evidence-v4`, for
  `eval-contract-v5`.
  2026-12-04 (branch `feature/real-pair-attribution-latency`, before any real-pair
  measurement): the latency gate counts only a report with `synthetic_workload: false`, so only
  real agent runs (`agentwatch_worker.agent_run_latency`) count, and the committed synthetic-pair
  reports count for no pair. `PREFILL_TEST_TASK_GROUPS` follows `split-assignment-v5.toml`
  (adds `fix-config-precedence`).
  2026-12-04 (branch `feature/real-pair-attribution-latency`): the record said every promotion
  gate passed for the first `step-features-v2` pair (`training-v3+71c4dd58`, `calibration-v1+08119e78`; classifier
  `5f5124fc…`, regressor `bc9fd092…`), trained on `split-v5+c98bdd1fd1b1` (development
  evidence, not "evaluation 1 of 5": see `test-split-uses.toml`). Overhead: the three protocol v2 verdicts measured that day, all
  `within_budget` and listed in `overhead-evidence-v5` (none accepted: see the 2026-12-05 entry below)
  ([evidence](instrumentation-overhead/2026-12-04/README.md)). Latency: one real-pair session
  under the declaration (`2b7879d`), 18 vLLM agent runs, 203 steps, nearest-rank p95 of client
  latency 1.77 s against 15.0 s, none never visible (report SHA-256 `43b32e1a4b63…`; a redacted
  copy is now committed, below). The final `make calibrate` with that
  evidence: 11 of 11 gates pass, `blocks_promotion` false; bias check passed on test (worst
  disparity 0.074 for the evaluated `training-v3` against 0.10; the 0.081 first recorded here
  was the unweighted `training-v2`'s). `register-model` registered it as version 1 of
  `agentwatch-attribution` in a local registry that stands in for GCP; promotion needs
  approval by Allen (all3n2601) and Rohit (r7bb), and this record is development evidence, so
  it is not promoted. The `steps-v1.4` release and its split are versioned and pushed with DVC on
  `feature/step-features-v2`.
  2026-12-05 (`fix/restore-real-pair-latency-evidence`, local): #132's last nine commits
  (`bc87e21`..`f1a9f92`, after its reviewed head `b4aca54`) never reached main through #139 and
  are restored. Evidence: redacted copies of the session
  ([`2026-12-04-real-pair/`](attribution-latency/2026-12-04-real-pair/README.md); the report is
  now committed, original SHA-256 `43b32e1a4b63…`), the calibration, bias check and local
  registration ([`model-evaluation/2026-12-04/`](model-evaluation/2026-12-04/README.md)), and
  the protocol v2 overhead attempts, host checks and the two set-aside Ollama verdicts (four attempts)
  ([`instrumentation-overhead/2026-12-04/`](instrumentation-overhead/2026-12-04/README.md)).
  Findings recorded there: the latency session is deviated (the Windows Settings app was open
  in both after checks); overhead measurement 2 ran out of order with attempts beyond the limit,
  and measurement 3's attempt 2 ran while `OneDrive.Sync.Service` was running, so neither can
  count under the strict rule. At #132's last review the promotion-check owner did not accept
  measurement 1 either (host checks of the ten busiest processes only, a file-sync client
  minutes later, processes outside the allowed list), so none of the three is accepted.
  `overhead-evidence-v5.toml` is kept unchanged and still lists all three; whether
  `eval-contract-v5`'s declaration is corrected is open. The latency gate still computes
  `pass` from report `43b32e1a…`: it has no input for a deviated session. The 2026-12-04
  calibration folder must not be served (it reads `ready_promoted`). Code: the latency gate is
  `inconclusive` when `rows_without_terminal_sent` is not empty or `proxy.unparsed_bodies` is
  above 0, and `not_evaluated` when either is missing or malformed; the session script passes
  TERM, HUP and INT to the tool and waits for its report; `deploy/diagnostics/latency_database.py`
  refuses a shared database name, a non-loopback host, URL parameters that choose another
  database or server, and a database that already holds runs; only the first stop signal
  interrupts the session; a stop signal once the runs end or fail, while the report is built,
  is held so the report is still written, and one after the tool ends is recorded
  (`late_signal`) while the session closes
  (`test_agent_run_latency.py`, `test_latency_database.py`,
  `test_real_pair_attribution_latency.py`, `test_evidence_gates.py`).
  2026-12-05 (branch `feature/split-v6-new-test-tasks`, local and unmerged, no PR): `split-v6` and
  `eval-contract-v6` ([ADR 0021](adr/0021-split-v6-two-new-test-tasks.md)), proposed by Benoy
  before any run of the four second-set tasks
  was recorded. The four were sorted by `sha256("split-v6:" + name)`; the first two,
  `fix-duration-hours` and `fix-page-offset`, join `split-v5`'s three test task groups, and
  `fix-price-rounding` and `fix-limit-default` train. Every other rule and threshold is unchanged;
  `eval-contract-v5` is kept as `evaluation-contract-v5.toml` (`53d7fd29`), and
  `run_pipeline.sh` passes it to keep reproducing the evaluated model. The overhead declaration is
  `overhead-evidence-v6`, for `eval-contract-v6`, with no accepted verdict; the worker's latency
  reports name `eval-contract-v6` by default;
  `PREFILL_TEST_TASK_GROUPS` follows `split-assignment-v6.toml`. A release without the new tasks
  is placed exactly as `split-v5` places it (`test_split_v6.py`; `test_dataset_splits.py` makes
  and reads splits end to end under both contracts). Verified in WSL Ubuntu with synthetic
  fixtures: `pipelines/data/tests`, `pipelines/model/tests`, the worker latency tests and
  `services/agent/tests/test_experiment.py` 2,218 passed, none skipped; Ruff check and format
  clean. Open: no run of the four new tasks is recorded, so no `split-v6` dataset exists;
  evaluations on `split-v6` share `split-v5`'s test tasks, so their count is not restarted
  (`test-split-uses.toml` says how many evaluations those tasks have had); overhead verdicts must be accepted for
  `eval-contract-v6` (protocol v3 when measured).
  2026-12-05 (same branch, review fixes, local): the budget is shared, not restarted; the latency
  tools take `--contract` (default the live contract), so a split-v5 pair is measured naming
  `eval-contract-v5` (`AGENTWATCH_LATENCY_CONTRACT` in the session script); `overhead-evidence-v5`
  is kept as `overhead-evidence-v5.toml` (`8abcd9b6`) and still passes its three verdicts under
  `evaluation-contract-v5.toml` (`test_evidence_gates.py`); `make calibrate` takes
  `OVERHEAD_EVIDENCE`, and `run_pipeline.sh` passes the v5 file. Verified in WSL Ubuntu
  with synthetic fixtures: the same targeted tests plus the worker's agent-run latency tests and
  `deploy/diagnostics/tests/test_real_pair_attribution_latency.py`, 2,245 passed, none skipped;
  Ruff check and format clean.

  **2026-12-05, first `split-v6` model (development evidence; see `test-split-uses.toml`).**

  - **Recording.** `replay-batch-20261205` used the 8 second-set tasks, 4 rounds and 384
    experiments on GPU Ollama `qwen3:1.7b`, with `agent-runner-v5` (final sample at run close).
    - It was declared before recording, with a count-only stop rule.
    - All 384 ran their 14 replays. 363 passed every check.
    - 21 failed only `stable_baseline` (16 of them with 16 CPU workers). They were kept and are
      rejected by the build.
  - **Dataset v5.** Release `steps-v1.4+5b53b93abed8` has 79,416 rows and 1,268 rejections, from
    778 evidence entries (384 new).
    - The TFDV gate passed, and a second build was identical.
    - Every new source run recorded a final sampling round.
    - The split is `split-v6+ae8fa086c3b4`: train 41,899 rows, validation 12,857, test 24,310 in
      5 task groups. Leakage, class balance and independence passed.
  - **Model.** `training-v3+71c4dd58` with `calibration-v1+08119e78`.
    - Macro F1 0.908 on test, against 0.209 for the rules.
    - F1 on unseen test tasks ranged from 0.881 to 0.984. The two new test tasks scored 0.930
      (`fix-page-offset`) and 0.911 (`fix-duration-hours`).
    - Recall on the held-out prefill flood was 0.96. No bias slice was flagged.
    - Its weakest class is `cpu_sandbox`, with recall 0.74 to 0.86 per test task.
  - **Evidence and promotion.**
    - The real-pair latency report (vLLM `cfg-default`, `eval-contract-v6`, code `ca295d4`) has
      p95 1.76 s over 203 steps, with no step never visible.
    - The overhead gate uses the three protocol v4 verdicts accepted in `overhead-evidence-v7`.
    - The record said the final calibration passes all 11 gates; its file, with
      `blocks_promotion: false` (`3d650642…`), is identified in the #139 discussion but not
      committed.
  - **Registration.** Registered as `agentwatch-attribution` version 1 in the local registry
    that stands in for GCP. That registry is new, so no comparison with the 2026-12-04 model,
    which was judged under `eval-contract-v5`, ran: the model is eligible and registered
    locally, not champion.
  - **Where the outputs are.** In the operator's
    `.data/eval-2-split-v6-ae8fa086c3b4/`, not committed.
  - **DVC.** The store and datasets are versioned after `agentwatch_data.integrity` passed: 778
    entries; 7 releases, 8 splits; the new release rebuilt from evidence. Pointers:
    `data/evidence.dvc` `03f4e306…` and `data/datasets.dvc` `aa93aebe…`.
  - **Regression comparison, 2026-12-05** (`feature/model-regression-comparison`, local). The
    contract's regression check ran with the new `make compare-models` on
    `split-v6+ae8fa086c3b4`. The `split-v6` pair **fails** against the 2026-12-04 pair on the
    clean `none` rate alone: 0.99891 against 0.99918 (8 against 6 of 7,347 clean steps not
    `none`), where the limit allows no drop. Its macro F1 is 0.0836 higher (0.9112 against
    0.8276) and its MAE 0.0121 lower (0.0716 against 0.0837). On the two new test tasks the
    2026-12-04 pair scores macro F1 0.705 (`fix-duration-hours`) and 0.741 (`fix-page-offset`),
    against 0.911 and 0.930. Both pairs reproduced their recorded reports and test predictions
    on their own splits first
    ([comparison](model-evaluation/2026-12-05-regression-comparison/README.md)).
  - **Evidence committed, 2026-12-05** (same branch). The latency session record (report
    `75cd77af5d84…`, 10:04:34 to 10:06:00 UTC) is a redacted copy in
    `docs/attribution-latency/2026-12-05-split-v6-pair/`. The pair had no declaration of its own
    with its identity committed before the session, so under the
    [evaluation contract](evaluation-contract.md) its report is not counted. The protocol v3
    overhead verdicts, attempt notes and host checks are redacted copies in
    `docs/instrumentation-overhead/2026-12-05/protocol-v3/`.
  2026-12-05 (#133, review fixes for Rohit): evaluation 1 on `split-v5` is development
  evidence, not held-out evidence. `split-v5` keeps `split-v4`'s test tasks on the same
  evidence, and the design followed the `cpu_sandbox` weakness first seen on `split-v4`'s test
  rows. Eight recorded evaluations have scored these test tasks (five on `split-v3`, one on
  `split-v4`, two on `split-v5`); they are declared in `pipelines/model/test-split-uses.toml`,
  and every evaluated M03 and M04 report now carries `test_split_uses` with the count, the
  unenforced cap and `development` or `held_out`
  ([evaluation contract](evaluation-contract.md#test-split-uses),
  `test_evaluation_ledger.py`). The results table is committed as development evidence
  ([model training](model-training.md#results-on-dataset-v4-development-evidence)). A promotion
  claim needs a test split frozen from newly measured runs. Also:
  - `score-held-out` and `held-out-feature-availability` score the frozen 14-input M03/M04 pair
    with the `step-features-v1` inputs its preprocessing records and refuse an unknown feature
    definition; `make calibrate` refuses an attempt trained on other inputs by name.
  - The dataset v1 training commands are archival: they rebuild at `8267eb8` with its default
    contract (`eval-contract-v3`). #127, #129 and #130 are now squash-merged on `main` (#130 as
    `8ebf13d`).
  - The worker waits for a closing counter reading on single-source streams only, at most three
    declared sampling intervals of the counter's own source; a run without a declared interval,
    or a source that stops entirely, waits until the run closes. A read-only replay of the 4,736
    recorded replay journals of dataset v4 (tick order) found no step cut off before its closing
    reading under this rule or the earlier clock-wide one (0 of 35,958 in every class).
  - The M03 and M04 reports count missing inputs per labelled class.
  - A run holding only `step-features-v1` rows gains one v2 row per step and keeps its v1 rows
    (PostgreSQL test).

  Verified in WSL Ubuntu, on a copy on WSL's disk: `ruff check .` clean; the full Python suite
  4,384 passed, 32 skipped (Docker-container and DVC-data tests), PostgreSQL tests included.
  Open: a test split frozen from newly measured runs; the `cpu_window_seconds` ablation and a
  capped-bracket run on train and validation.
- [x] Evaluate natural overload in addition to injector-driven experiments.
  2026-11-11 (A06, PR #65, merged to `main` as `50f393d` on 2026-11-12 UTC):
  `capacity-sweep` grows concurrent vLLM replays from 1 to 16 under the declared protocol
  `natural-overload-sweep-v1`
  ([design](superpowers/specs/2026-11-10-natural-overload-capacity-sweep-design.md)). It
  decides capacity by the declared rules and validates the contention label against vLLM's
  measured queue time. The GPU preflight on 2026-11-11 (evidence `data/held-out/a06-20261111/`) led to
  two protocol changes, approved by Benoy before any protocol evidence existed:
  - **Run limit 900 s → 450 s.** With vLLM, DCGM and GPM sampled every 0.25 s, the per-run
    sample budget (80,000 records, under the live API's 100,000) fits only about 465 s. Every
    900 s run was refused before it started. The p90 criterion (half the run limit) is now
    225 s, which is stricter. The sweep now checks the budget before anything runs.
  - **Second source `fix-window-count` → `fix-median-even`.** `fix-window-count` failed 4 of 4
    runs on vLLM `Qwen/Qwen3-1.7B` at temperature 0: it skipped the test file, applied
    `skip-first-window` and never applied `include-final-window`. It had passed 12 of 12 on
    Ollama `qwen3:1.7b`, a different model build. The task and the prompt were not changed to
    make it pass.
    - The new task `fix-median-even` (revision 1; 4 fixture tests: fails unpatched, passes
      only with `average-middle-pair`) was declared with one design and at most 3 attempts.
      It passed on vLLM on the first attempt.
    - It is to stay out of training (Benoy, 2026-11-11). `split-v2` does not name it and its
      hash would place it in train (position 0.622), so `split-v3` lists it in
      `test_task_groups` (2026-11-11, PR #70, merged 2026-11-12). A release split
      under `split-v2` must still hold no `fix-median-even` rows; that code does not enforce it.

  The preflight also checked the live path and the full sweep flow:
  - **16-agent live batch:** all 63,427 events delivered; CPU/NVML sampler 0 late of 1,495
    rounds; service sampler 28 late and 4 missed of 1,453; vLLM timing on 80 of 80 calls.
  - **`docker inspect` from WSL:** confirmed `max_num_seqs`.
  - **Non-protocol dry sweep (300 s limit):** completed with every run passing, the prefill
    flood active (median 2,080 prompt tokens, every reply 1 token) and cleanup confirmed. As
    preflight evidence it is not a capacity result.

  Protocol sweeps, 2026-11-11, at commit `d5eb41a` with a clean tree
  ([capacity record](capacity-record.md); evidence `data/held-out/a06-20261111/capacity-sweeps/`):
  - **`cfg-default`** (sweep `c5a40c4c-e4b3-4dc1-b660-21ca4c88bc93`): capacity **3** agents
    (`measured`). Throughput at 4 agents was 6.4% below 3 agents. Label `validated` (precision
    0.971, recall 0.999).
  - **`cfg-hardware`** (sweep `068e27a9-5933-4f99-b465-75502f7e523b`, vLLM started at 0.8 on the
    first attempt): capacity **8** agents (`measured`). Throughput at 12 agents was 12.5% below
    8 agents, while the SM clock was 634 MHz below N = 1's. Label `inconclusive`: vLLM never
    queued a request (0.008 s in total), so the queue-time reference has no positives; the
    slowdown came from longer prefill and decode.
  - **Both sweeps:** full ramp to 16 agents, no hard stops, no excluded batches, and every run
    passed (175 and 208 runs). The prefill flood was active and cleaned up in all 6 injected
    batches.

  Evidence and tables (2026-11-11, review of PR #65): the whole A06 bundle is versioned with DVC
  as held-out evidence in `data/held-out/a06-20261111/`, outside `data/evidence/`, and is not
  pulled by default. `sweep-analyse` on a copy of it reproduces both recorded analyses. The new
  `sweep-record` command regenerates the record's Results and Sampling coverage tables
  identically (`test_sweep_record.py`).

  2026-11-11 (A06 PR 3, branch `feature/a06-held-out-scoring`, not yet merged; after #69):
  `capacity-sweep-truth` and `score-held-out` scored `rules-v1` and the `training-v1` classifier
  on both frozen sweeps, attempt `20261112T025531Z-220363` (run 2026-11-12 02:55 UTC) at commit
  `29df6fc`, with no modified or staged tracked files (only the untracked frozen evidence in
  `data/held-out/` was present). It supersedes attempt `20261112T022810Z-7eac8a`, whose `slower`
  truth still judged the N = 1 baseline steps, contrary to the design. 4,000 steps scored, none
  refused; the 9 and 24 live-confirmation
  runs have no truth records (no plan, so no baseline). `rules-v1` missed every queued model call
  (miss rate 1.000). The classifier missed 0.285 (95% interval 0.162–0.475) of them, and 0.910
  (0.770–1.000) of the `cfg-hardware` calls slower than their baseline, where the ramp did not
  queue. Dataset v1 gave it
  no usable validation steps, so calibration and abstention are `unavailable`. Results, intervals
  by batch and limitations are in the
  [capacity record](capacity-record.md#attribution-baseline) (since replaced; see that attempt's
  `report.json`); tests in `services/agent/tests/test_sweep_truth.py` (since deleted) and
  `pipelines/model/tests/test_held_out_*.py`, `test_score_held_out.py`. This attempt was later superseded (see the 2026-11-12 entry below),
  and the item stayed open until that rerun. The capacity and the baseline describe this laptop
  and these two configurations only, from one sweep each.

  2026-11-11 (final review of A06 PR 3): `score-held-out` now validates the truth files at its
  boundary. A record without its identity, position, timing or truth fields, a truth outside
  `inference`, `none` and null, a summary whose protocol hash, configuration, step count or
  counters do not match, and a sweep or (run, step) passed twice fail the attempt with a
  recorded, tracked report instead of crashing or being miscounted
  (`pipelines/model/tests/test_held_out_rows.py`, `test_score_held_out.py`). Both real truth
  folders (the former `sweep-truth-v1` folders, since superseded) pass unchanged: 4,000 rows,
  none refused, the same files the reported attempt hashed.

  2026-11-12 (A06 PR 3, `feature/a06-held-out-scoring`, not yet merged; #74 merged as `5c63c27`):
  closed by attempt `20261112T222540Z-d3316f` (run 2026-11-12 22:25–22:32 UTC at commit
  `8d414c2`, clean tree, CPU only in WSL; MLflow run `67d710877ec24eb3babea1c8080745cd` in the
  `a06-held-out-scoring` experiment). It follows the design's "Change after #70, #72 and #74":
  #74's recorder and `sweep-truth-v2+c211f3e8` rule on both frozen sweeps (step, step-summary and
  truth hashes equal #74's pins), `split-v3+932b2df410a7`, and #72's M03 and M04 rebuilt on it
  (classifier `b35152b7…`, M04 `predictions.jsonl` `9f6b03fe…`, both equal to #72's), then
  `score-held-out`. 1,740 model calls scored, none refused; root, tool and retrieval steps are
  counted as unscored by reason. `rules-v1` missed every queued call (1.000). The classifier
  missed 0.288 (0.161–0.482) of them, raised an alarm on 0.125 (0.066–0.187) of the unqueued
  calls, abstained on 0.130 of all scored calls, and missed 0.908 (0.770–0.998) of the
  `cfg-hardware` calls slower than their baseline. It supersedes attempt
  `20261112T025531Z-220363`, which used a different truth rule, model and set of scored steps;
  the two are not compared. Results, batch intervals and limitations (one laptop, one sweep per
  configuration, dataset v1 recorded mostly on Ollama, no GPU or vLLM feature, one unseen task)
  are in the [capacity record](capacity-record.md#attribution-baseline). Natural overload is now
  evaluated beside injector-driven experiments, descriptively and without a gate.
  2026-11-13 (Rohit's review of #76): `score-held-out` now also requires the pinned
  `training-v1+a34ea0be` / `calibration-v1+08119e78` pair, M04's report to match its
  calibration, split and predictions, and `calibration.json` to hash M03's report. It refuses
  an empty or miscounted validation record, reproduces all 3,575 of M04's test predictions
  (label, abstention, calibrated confidence and probabilities within 1e-9), and requires
  `plan_sha256` on every truth record. The report adds `feature_availability`, plus the
  limitation that `rules-v1`'s `inference` miss rate is 1.000 by construction
  (`pipelines/model/tests`). Rerun as attempt `20261113T011157Z-f2e0c7` at `52df567` (MLflow run
  `eb3b42cfb9704135bf2526ed40765e36`): every check passed, and its scores and `predictions.jsonl`
  are identical to `20261112T222540Z-d3316f`'s. On the held-out calls only the four timing
  features vary; every other feature is missing or takes one value
  ([capacity record](capacity-record.md#feature-availability)).
- [ ] Calibrate confidence, select an abstention threshold, and show uncertain results explicitly.
  2026-11-10 (M04): `make calibrate` fits `calibration-v1` temperature scaling and the abstention
  threshold on the validation split only, then reports test-split ECE, abstention rates, clean
  and missing-feature slices and every contract gate, with abstentions counted as misses
  ([calibration](model-calibration.md), `pipelines/model/tests`). Tested on synthetic fixtures
  only. After the M02 merge (`mixed-scoring-v1`), mixed steps are scored by hit, joint-only steps
  are never scored, the mixed-contention abstention scope and gain gate are measured, and the
  threshold is chosen on single-class validation steps. 2026-11-11 (PR #63, merged 2026-11-11
  as `5df771e`): the threshold's 20% limit also covers scored mixed validation steps and reads
  the contract's `abstention_rate_scopes`, as the test gate does (`test_calibration.py`,
  `test_calibrate.py`; synthetic fixtures only). 2026-11-11 (M04, PR #72, merged 2026-11-12 as
  `d67303c`; rerun 2026-11-12 at `f229a4c`): first real fit on `split-v3+932b2df410a7`'s 273
  validation steps: temperature 0.897, threshold 0.647. On test, calibrated ECE 0.0178
  (uncalibrated 0.0074; limit 0.05), abstention 2.4% overall, 0% on mixed steps and at most 19.9%
  per class (`retrieval`), macro F1 with abstentions 0.780; every evaluated gate passes.
  Calibration made ECE worse overall and on contended steps, and validation is small and shared
  with early stopping, so this is weak evidence
  ([calibration](model-calibration.md#results-on-dataset-v1)). Open: a second training task group
  in the next release before calibration is read as evidence (Akshay, #70 review); and showing
  uncertain results, which belongs to serving and the dashboard.
- [ ] Load a versioned registered model in the correlation service.
  2026-11-15 (branch `feature/model-pipeline-image`, stacked on the bias branch, not yet merged):
  `make register-model` registers each evaluated model as a version of `agentwatch-attribution`
  in MLflow's local registry (stand-in for GCP), moving `champion` only under `registry.toml`'s
  rule and keeping the old one otherwise; `make rollback-model` restores the previous champion.
  `pipelines/model/Dockerfile` runs pull, split check, training, calibration, the bias check,
  figures and the push; its run reproduced `training-v3` byte for byte and registered it as
  `candidate` only, since the bias check fails on test ([model pipeline](model-pipeline.md)).
  2026-11-12 (M03/M04 handoff, branch `docs/m03-m04-serving-contract`, not yet merged):
  [serving contract](model-serving-contract.md) for B03 (Allen) and the dashboard (Meghana):
  artifacts and their identity checks, the 14 inputs with units and NaN-for-missing encoding,
  calibrated probabilities, the abstention rule and the clipped excess-latency estimate. The
  current pair has `blocks_promotion: true` (four gates `not_evaluated`), so it is not to be
  served as promoted. The artifacts are local, not registered; nothing is served yet.
  2026-11-18 (B03): the worker serves a pair from local folders only, not from the registry
  (entry below); registry loading stays open with M05.
- [ ] Serve live step attributions (B03) and measure step completion to visible attribution.
  2026-11-18 (branch `feature/serve-attribution-predictions`, commits `be5f805`..`c6783aa`,
  `796c38e` and the results commit `a5b780e`; PR pending, not merged). `packages/attribution` holds
  `rules-v1` (moved, identity unchanged), input encoding, temperature scaling and a contract
  checking loader ([ADR 0014](adr/0014-attribution-serving-package.md)); the worker stores one
  append-only attribution per terminal step after the ingest commit (migration `0005`) and
  serves `GET /v1/live/runs/{UUID}/attributions` and `GET /v1/live/attribution/model`
  ([attribution serving](attribution-serving.md), [live ingestion](live-ingestion.md#attribution)).
  Verified by unit and isolated-schema PostgreSQL tests: `packages/attribution/tests`
  (`test_served_model_load.py`, `test_served_model_predict.py`, `test_rules_identity.py`,
  `test_hashing.py`, `test_inputs.py`, `test_temperature_scaling.py`),
  `pipelines/model/tests/test_served_model_parity.py` and
  `services/worker/tests/test_attribution_{model,record,store,api,latency}.py`; 2026-11-18:
  `uv run pytest services/worker/tests packages` (588 passed) with a dedicated PostgreSQL 17
  test database and no skips, the parity test (2 passed), and Ruff passed. Synthetic only: the
  latency measurement used a declared synthetic workload and the synthetic test pair
  (`ready_not_promoted`): 50 steps per run, nearest-rank p95 of client latency including the
  poll interval 2.026 s (run A) and 2.029 s (run B) at the dashboard's 2.0 s poll, 0.278 s at
  0.25 s (run C, descriptive);
  server-side p95 0.031 s in each; no step left unseen; within the 15.0 s `eval-contract-v3`
  limit on this workload (`docs/attribution-latency/2026-11-18-run-{A,B,C}.json`; workload and
  acceptance declared first in `796c38e`). Open: a latency measurement with the real M03/M04
  pair (not available locally) and on real agent runs; the four `not_evaluated` promotion gates
  and promotion itself (M05; this result changes no gate); passing the model variables in a
  deployment (Compose has no worker service; B04); the dashboard view (F03).
  2026-11-18 review fixes (same branch, not merged): a run's attribution inserts are serialized
  so rows commit in `sequence` order and cursor polling cannot skip one; the SDK requires
  pydantic 2.12 (the first release honoring `exclude_if`); model load outcomes are logged; a
  failed latency run writes a `status: "failed"` report; `AttributionRecord` types the published
  record. `uv run pytest services/worker/tests packages` (605 passed, none skipped, dedicated
  PostgreSQL 17 test database), Ruff and the JavaScript checks passed. `evidence_changed` turning
  `true` after a row was served reaches a poller only on a re-read from `after=0`.
  2026-11-18 reviewer fixes (PR #96): a poll returns the stored rows even when its reconcile pass
  fails, and a pass that fails after an ingest logs the error type only; one step that cannot
  be built or scored no longer blocks the steps after it (`prediction_failed`, or the step stays
  pending); passes read only the steps that need work, without the run row lock, score them in
  one model call and write them over one connection, and only the pass after a run closes
  re-checks stored rows for `evidence_changed`; an abstention threshold above 1 is refused at
  load; the insert lock number is 730504; the feature-join docstring names the registration's
  sampling interval. `uv run pytest` (3558 passed, 32 skipped for Docker and DVC, dedicated
  PostgreSQL test database), Ruff, `uv lock --check` and `pnpm typecheck` passed. These are
  synthetic-fixture tests; no latency was re-measured, since the 2026-11-18 reports predate the
  one-call scoring change and the pending-only reads.
  2026-11-19 second review of PR #96: one step whose evidence fails validation no longer fails
  the feature pass for every step (`isolate_invalid_steps`; it stays pending); the evidence
  audit no longer depends on one background pass, since migration 0006 adds
  `evidence_audited` and every pass on a closed run audits the rows not yet audited, so a
  failed close-time pass is retried by the next read and an audited row costs nothing; a
  prediction error that is not about the row's own values leaves the step pending instead of a
  permanent `prediction_failed` row. Tests in `test_attribution_store.py` (failed audit
  retried, invalid step isolated, deferred prediction) and `test_live_features.py`. Synthetic
  fixtures only; the audit still misses a sample that arrives after a row was audited.
  2026-12-04 (branch `test/real-pair-attribution-latency`, local, not pushed): the real-pair
  latency measurement is prepared, not run. The workload, acceptance and stop rule are declared
  first in [the real-pair declaration](attribution-latency/real-pair-declaration.md) (18 real
  vLLM agent runs, six tasks in three rounds, 2.0 s fixed-rate poll, p95 client latency at most
  15.0 s, server-side p95 reported, one session, failures kept); the pair's identity is committed
  there after the pre-flight, before the session. `agentwatch_worker.agent_run_latency` times
  real agent runs through a recording proxy and checks that the worker serves the given pair
  folders; `deploy/diagnostics/real-pair-attribution-latency.sh` starts the worker with the pair
  and records host checks. The latency reports now name `eval-contract-v5`, which
  `feature/step-features-v2` (merged into this branch) pins. Verified with synthetic fixtures only in
  WSL Ubuntu: `services/worker/tests/test_{agent_run,attribution}_latency.py`,
  `deploy/diagnostics/tests/test_real_pair_attribution_latency.py` and
  `pipelines/model/tests/test_evidence_gates.py` (114 passed, 1 skipped for no test database),
  including the gate passing a completed real-run report only for the measured pair; Ruff
  passed. Review fixes (same day, branch renamed `feature/real-pair-attribution-latency`, with
  `feature/step-features-v2` merged in): an agent exit 0 or 1 counts only when the proxy saw the
  run's close accepted and every terminal event applied; cut-off responses, SIGTERM and SIGHUP
  end in a failed report; the pre-flight takes 18-input pairs and refuses 14-input ones; the
  script parses the database URL, passes the model explicitly and unsets DCGM and GPM sampling.
  Open: the pair itself (`step-features-v2`), the pre-flight and the session on an idle laptop.
- [ ] Show model version, telemetry coverage, and estimated attribution in the dashboard.
  2026-11-12: what the dashboard must show (model identity and promotion state, abstention as
  its own state, missing telemetry beside the prediction, the excess fraction as an estimate)
  is in the [serving contract](model-serving-contract.md); no UI change yet.
  2026-11-22 (F03, PR #106, branch `feature/verdict-evidence`, merged 2026-11-24): live runs gain an
  Attribution tab on `/live` and on a live run's page, read by UUID from
  `GET /v1/live/runs/{UUID}/attributions` through `/api/live/runs/[runId]/attributions`. Each
  terminal step shows the rules verdict beside the model outcome; measured queue, execution and
  CPU time; the excess fraction as an estimate; calibrated confidence and threshold; abstention
  as "Uncertain", never `none`; telemetry status, coverage and missing inputs; and rules,
  training, calibration and feature versions with the not-promoted label. Mixed evidence is
  rules and model naming different resources, or `evidence_changed`; comparisons are counted per
  serving key and feature version, never across keys. Contradictory or invalid rows show as
  malformed while the others render. The tab polls only while open: every 2 s while the run is
  open, plus a re-read from `after=0` every 30 s. Verified with synthetic fixtures only:
  `apps/web/tests/attribution-{view,poll}.test.ts` and `live-api.test.ts` (286 web unit tests
  passed), and `apps/web/e2e/attribution-evidence.spec.ts` (missing versus zero, uncertainty,
  mixed evidence, compatible comparisons, draining, not found versus empty, no page overflow at
  390, 720, 768 and 1440 px; full Playwright suite 72 passed). Open: checking against a running
  worker with a real model pair, and saved runs, which have no attribution endpoint.
  2026-11-23 (PR #106 review fixes, same branch, merged with #106): rows are also malformed when
  they break the remaining `step-features-v1` invariants (present telemetry if and only if it
  has samples, no coverage for missing, empty or unaligned telemetry, an observed interval only
  with two or more samples, and `queue_fraction` equal to queue over duration within 1e-6, null
  without both timings or with a zero duration); an empty page with a continuation cursor is an
  invalid response that backs off; earlier-serving-key rows note that a missing flag means not
  audited. 293 web unit tests and the full Playwright suite (72) passed after merging `main`.

**Exit test:** Report accuracy/macro F1, regression MAE, clean-run false positives, and calibration.
Validate missing features and model load failures. Measure time from step completion to visible
attribution. If ML does not outperform rules, report that result rather than weakening the baseline.

### Milestone 6 Monitoring and retraining

- [ ] Add operational metrics and repeated-bottleneck alerts.
- [ ] Run bounded canary evaluations on isolated test capacity.
- [ ] Monitor feature drift and known-label quality without presenting drift alone as accuracy loss.
  2026-12-07 (merged as #154; see the Milestone 7 item "Monitor the serving model for input drift"
  for what was built and verified): input drift is monitored by a scheduled workflow; live traffic
  has no labels, so no F1 is reported on it. Drift verdicts `ok` and `breach` were observed live
  only on the candidate service with a labelled synthetic feed (2026-12-07, runs 47941131784 and
  47941597268).
  **The known-label quality half is wired and has been dry-run once, with no real verdict:** the
  decay re-score (#158) is scheduled weekly by `monitor-decay.yaml` (merged as #162). Dry run
  47953630198 on `main` succeeded and read `no_new_evidence`, because no labelled evidence newer
  than the training release exists; the schedule is not yet observed to have fired (see the
  2026-12-07/08 entries below).
- [ ] Build Airflow retraining with versioned inputs and tracked output models.
- [ ] Add CI promotion gates and rollback to a previous model.
  2026-11-15 (branch `feature/model-ci-cd`, not merged): `.github/workflows/model.yaml` runs the
  model pipeline image on model-code changes, keeps figures and reports, pushes every evaluated
  model to a GCP Artifact Registry `attribution-candidate` package and only an eligible one
  (`registry-v2` rule) to `attribution-champion`, and alerts Slack with the verdict
  ([model CI](model-ci.md), [ADR 0013](adr/0013-model-ci-and-gcp-artifact-registry.md),
  `pipelines/model/tests/test_ci_report.py`). Verified locally only: 22 unit tests, `actionlint`,
  and the verdict/message commands on real `make model-pipeline-run` output. Not run on GitHub;
  the GCP push and Slack delivery have not been exercised, and the champion comparison does not
  persist across CI runs, so this stays open.
  2026-12-07: a deploy path that can serve an earlier registry version exists in
  `.github/workflows/deploy-model.yaml` (a manual run with `version` pins production when that version is not the newest), but it is
  unverified and no champion exists to roll back to; see Milestone 7. This stays open.
  2026-12-07 (branch `feature/champion-only-if-better`, merged as #160; first live run below): the champion package no longer
  takes every eligible model. `ci_report.champion_decision` applies `registry-v2`'s rule against the
  registry's current champion (the newest `attribution-champion` version, whose `registration.json`
  the workflow now downloads): promote only when no champion exists, or the model is a different one
  scored on the same `dataset_version` and `split_sha256` with test macro F1 at least the champion's
  minus `max_macro_f1_drop`; otherwise the champion is kept and Slack says so. A registry that cannot
  be read, or was not read because no push is configured, promotes nothing. Verified locally: 83
  `test_ci_report.py` tests and `actionlint`. The workflow's champion-reading step is covered only by
  a committed fake-`gcloud` test (`pipelines/model/tests/test_champion_step.py`, 22 tests); its first
  version was not verified (it never created the download destination real `gcloud` requires, so a
  found champion would have read as unknown), fixed with a regression test, and the fake is a model
  of `gcloud`, not `gcloud`. **Not verified:** the workflow has not run on GitHub with this change,
  real `gcloud` has not run the read, `gcloud`'s real error text for a missing package, and the
  reordered sign-in; unverified until the next Model pipeline run on `main`.
  **Open follow-up:** the registry read is a second, shell implementation of
  `deploy/model-deploy/run.py` (`list_registry_versions`, `confirm_model_repository`) and
  `decide.newest`; move it into a tested Python `ci_report read-champion` command that reuses them.
  2026-12-07/08 **champion rule: first live run.** #160 merged as `b2d8d1a8`. Model pipeline run
  47948240221 (a push to `main`, the merge of #160) ran the new step against the real registry:
  it read the current champion and reported `CHAMPION_MODE: found` (the real champion
  `m-a44672268ac2`), and the decision step ran with `--current-champion`. The CI model is not
  eligible today, so nothing was promoted and the run succeeded. This closes "the workflow has not
  run on GitHub with this change" and "real `gcloud` has not run the read". **Still not
  exercised:** the promotion branch (an eligible model on the same dataset and split as the
  champion), and the `none`, `unknown` and `not_read` paths on GitHub; `gcloud`'s real error text
  for a missing package. The item stays open.
- [ ] Integrate Grafana/Alertmanager if they add operational value alongside the product dashboard.

**Exit test:** A degraded candidate is rejected. Drift/canary failure triggers the intended workflow.
Retraining reproduces evaluation, promotion updates the served version, and rollback restores it.

### Milestone 7 Deployment and final demonstration

- [x] Containerize the web application and ingestion/correlation service.
  2026-12-06 (PR #148, branch `feature/cloud-run-demo-deploy`): `deploy/docker/web.Dockerfile` and
  `worker.Dockerfile`, Cloud Build configs in `deploy/cloudbuild/`, and a Cloud Run demo with Cloud SQL
  in `agentwatch-512815` ([Cloud Run deployment](cloud-run-deployment.md),
  [ADR 0027](adr/0027-cloud-run-demo-deployment.md)). Verified: local containers and the deployed
  services refuse anonymous requests (401, or a redirect to `/login`); the worker serves model
  `m-008af1ca3879` as not promoted; an admin signed in through the worker. Not verified: a
  signed-in browser session, a live run recorded into the deployment, or a scored prediction on
  it. The Go control plane, agent runner and GPU serving are not containerized. The images were
  built by hand; the worker images are now built in CI by the model deploy (see the next item), and
  the web image by the web deploy workflow, which has not run (see the web deploy item below).
- [ ] Automate the model deploy from the registry to Cloud Run, in two lanes, with a check before
  traffic moves and a rollback.
  2026-12-07 (branch `feature/model-deploy-workflow`, not merged): `.github/workflows/deploy-model.yaml`
  and the driver `deploy/model-deploy/` (`decide.py`, `smoke.py`, `run.py`) deploy the newest
  `attribution-champion` version to `agentwatch-worker` (production lane) and the newest
  `attribution-candidate` version to a new `agentwatch-worker-candidate` service (candidate lane,
  served not promoted, own database and secrets); `deploy/cloudbuild/verify_model.py` and
  `worker.yaml` are lane-aware ([runbook](cloud-run-deployment.md#automatic-deploys),
  [ADR 0028](adr/0028-two-lane-model-deploy.md)). Ran: 147 unit tests with a stubbed `gcloud` and
  stubbed HTTP (`uv run pytest deploy/model-deploy/tests -q`, 147 passed) and `actionlint` v1.7.12
  on the workflow (clean). **Verified live later the same day:** the candidate lane (below). **Not verified:** the production
  lane against a real champion; an automatic run after the "Model pipeline" workflow; the one-time setup ran on 2026-12-07 (deploy service account and roles, workload identity
  binding, `GCP_DEPLOY_SERVICE_ACCOUNT`, the candidate database and its secret, both service-token
  secrets in Secret Manager and GitHub); its permissions were checked with the read-only IAM policy
  troubleshooter, not by running a deploy.
  The registry has no `attribution-champion` package, so the production lane can only report "no
  champion" and is **unverified against a real champion**. At the time of writing the candidate lane
  had not run on Cloud Run; it has since (below). Assumptions that were open then: the Cloud Run tag-length limit (the driver enforces a
  conservative 46 characters for service name plus tag); the text of the missing-package error;
  the deploy service account's roles (the live runs found what `gcloud builds submit` needed beyond
  Cloud Build editor, below); that a `workflow_run` job satisfies the `main`-only workload-identity condition.
  The candidate database was created and owned by its own user on 2026-12-07 (query output in the
  runbook); the candidate worker started against it and ran its migrations only in run
  47779895705 (below).
  The final review's fixes are in (2026-12-07): the candidate lane skips an eligible model, a dry run
  runs the read-only checks, traffic moves to the checked revision by name, a created service is
  deleted on any failure before its check passes, and `gha-creds-*.json` is excluded from the build
  context. The deploy service account's project-level `roles/run.admin` is broad (runbook, Role
  choices). The calibration check is a consistency check against the same registry version, not an
  independent pin. Open then, since closed for the candidate lane (below): the owner's setup, the first live runs
  and a measured deploy duration. Still open: a real champion.
  2026-12-07 first live run (`lane=candidate`, `dry_run=false`, Actions run 47772165157): failed in
  `gcloud builds submit` with "forbidden from accessing the bucket [agentwatch-512815_cloudbuild]".
  Cause (read from the gcloud source): without `--gcs-source-staging-dir`, gcloud also calls
  `buckets.list` on the project to prove it owns the default bucket, and the deploy account has only
  bucket-level grants (the IAM troubleshooter had shown the object and bucket-get permissions
  granted). The driver now passes `--gcs-source-staging-dir=gs://<project>_cloudbuild/source` and
  `--suppress-logs` (regression tests in `deploy/model-deploy/tests/test_run.py`; 143 passed after
  the change, 3 of them new and failing before it). The fix has not been run against GCP: the
  candidate lane remains **unverified end to end** until a run passes, and later steps (deploy,
  tagged-URL check, traffic shift) have not been reached live.
  Later live runs the same day (2026-12-07, all `lane=candidate`; each deleted the service it had
  created, as designed): run 47775700685 failed at the build identity (fixed by letting the deploy
  account act as the Compute default service account); run 47779140375 built the image, but the
  worker crashed at start on a corrupted candidate `DATABASE_URL` secret (a zsh `$LOCATION:` modifier
  slip in the setup command; the secret was corrected and the runbook commands now use braces); run
  47779895705 started the worker and ran its migrations against the candidate database, then failed
  the first check with HTTP 401 from Cloud Run's front door during the roughly 80 s access-policy
  delay of a new public service (a fresh hello service probe saw 401 to bearer requests from t+0 to
  t+71 s and 200 from t+81 s). The driver's first check of a created service now retries up to 12
  times, 15 s apart (#152; 147 passed, 4 of them new and failing before the change).
  2026-12-07 **candidate lane verified live.** Run 47784179033 (`lane=candidate`, `dry_run=false`):
  built the image, created `agentwatch-worker-candidate`, first check passed on attempt 5, outcome
  `deployed` (version `m-008af1ca3879`, 100% traffic, tag `v-008af1ca3879`, labels `deploy-run`,
  `model-package`, `model-version`, `pinned=false`); deploy step 4 min 1 s, job 4 min 33 s. Run
  47784999587 right after it ended `skipped` ("already serving with the same pin") in 37 s with no
  build. Also confirmed live: the delete-on-failure of a created service (each of the four failed
  runs left none behind), that revision labels carry the serving state, that the deploy account
  needs no Secret Manager role, and that `agentwatch-web` and `agentwatch-worker` were untouched.
  **Still not verified:** the production lane against a real champion (the registry has no
  `attribution-champion` package); an automatic run after the "Model pipeline" workflow (the
  `workflow_run` identity condition; every live run was a manual dispatch on `main`); the Cloud Run
  tag-length limit; the missing-package error text. The deploy account's project-wide
  `roles/run.admin` and its act-as grant on the Compute default account (Editor) are still broader
  than needed. Monitoring, drift detection and the retraining trigger are in the next item
  (`feature/model-drift-monitoring`, not merged).
  2026-12-07 **production lane verified live, and `rebuild` run live** (the "production lane against
  a real champion" gap above is closed; the other gaps stay open). Benoy's step-features-v5 pair was
  uploaded **by hand** as `m-a44672268ac2` to `attribution-candidate` and `attribution-champion`:
  all six file SHA-256 values matched his evaluation record, `verify_model.py --lane production`
  passed, and the worker loader loads it as step-features-v5 with 57 inputs. Production dry run
  47907389170 said "would deploy m-a44672268ac2"; the real run 47909004663 succeeded (revision
  `agentwatch-worker-00002-fem`, 100% of traffic, labels `model-version` and `model-package`,
  previous revision kept). The manual `rebuild` (#155, merged) ran live: candidate rebuild
  47926478669 needed an explicit `version=m-008af1ca3879` because the newest candidate version is the
  champion, which the candidate lane skips as eligible (the service is now pinned to
  `m-008af1ca3879`, revision `agentwatch-worker-candidate-00002-xiq`); production rebuild 47927476889
  produced revision `agentwatch-worker-00004-poj` at 100% of traffic. Both passed their checks.
  **Still not verified:** an automatic run after the "Model pipeline" workflow (the `workflow_run`
  identity condition; every live run was a manual dispatch); the champion reached the registry by
  hand, not through the pipeline's push; a failed check after a traffic move and the return to the
  previous revision; the Cloud Run tag-length limit; the missing-package error text. The item stays
  open for those.
  2026-12-07/08 **automatic deploy after the Model pipeline observed.** Push-triggered Model
  pipeline run 47940367418 started Deploy model run 47941078179 through `workflow_run`; pipeline
  run 47948240221 (a push, the merge of #160) started 47949210766. Both deploy runs skipped both
  lanes (production: the newest `m-a44672268ac2` is already serving; candidate: pinned to
  `m-008af1ca3879`). Earlier `workflow_run` deploy runs for pull-request and non-`main` pipeline
  runs were skipped by design (47930950898, 47935111731). This closes "an automatic run after the
  'Model pipeline' workflow" and the `workflow_run` identity-condition question (the runs read the
  registry and the services). **Still not verified:** an automatic deploy of a newly pushed model
  version (nothing new has been pushed); the redeploy after a pipeline run a `GITHUB_TOKEN`
  created (see the drift item: found not firing, fixed by #163, not run on GitHub); a failed
  check after a traffic move and the return to the previous revision; the Cloud Run tag-length
  limit; the missing-package error text. The candidate and production workers were rebuilt with
  the drift route (runs 47926478669 and 47927476889); production serves the step-features-v5
  champion `m-a44672268ac2` (deploy run 47909004663). The item stays open.
- [ ] Monitor the serving model for input drift on a schedule, report it, and start retraining on a breach.
  2026-12-07 (branch `feature/model-drift-monitoring`, not merged; PR #154 draft;
  [ADR 0029](adr/0029-model-drift-monitoring.md), design
  [model drift monitoring](superpowers/specs/2026-12-07-model-drift-monitoring-design.md), runbook
  [Monitoring](cloud-run-deployment.md#monitoring)): model CI builds the training reference
  (`pipelines/model/src/agentwatch_model/reference_stats.py`, `make reference-stats`) and pushes it as
  a third package, `attribution-reference`, under the model's version; the worker serves the
  counting-only `POST /v1/live/drift` (platform principals only; completed steps of closed runs in
  the window, no PSI and no reference in the worker); `deploy/model-monitor/` decides a verdict
  (`ok`, `warn`, `breach`, `insufficient_data`, `no_reference`) from the declared `drift-v1.toml`
  (PSI warn 0.10 and breach 0.25 per feature, 3 breaching features, at least 500 steps from 10
  runs, a 24 hour window every 6 hours), writes a `drift-verdict-v1` file, publishes Cloud
  Monitoring metrics and alerts Slack; `.github/workflows/monitor-model.yaml` runs it every 6 hours
  per lane; on a production-lane breach (a candidate breach only with the manual `retrain_on_candidate`
  input, since that lane sees demo traffic) `retrain.py`, in a separate job, dispatches `model.yaml`
  at most once per 24 hours (only `workflow_dispatch` runs count toward the cooldown). The
  pipeline retrains from the pinned dataset, so until new data is versioned it reproduces the same
  model: the trigger path is automated, the data refresh is not.
  Ran (2026-12-07, local, branch head after the final review fixes): `uv run pytest deploy/model-monitor/tests
  deploy/model-deploy/tests -q`, 516 passed (stubbed `gcloud`, worker, Monitoring and `gh`);
  `AGENTWATCH_TEST_DATABASE_URL=<dedicated test database> uv run pytest services/worker/tests
  pipelines/model/tests -q -rs`, 2070 passed, none skipped (the drift endpoint's tests,
  `test_drift.py` and `test_drift_api.py`, use an isolated schema; the reference builder and the
  package staging are in `test_reference_stats.py` and `test_ci_report.py`);
  `uvx --from actionlint-py actionlint` on `monitor-model.yaml`, `model.yaml` and `deploy-model.yaml`,
  no findings (no shellcheck installed, so no shell lint).
  **Not verified, and not run at the time of writing (what has run since is in the 2026-12-07 live
  paragraphs below):** the monitor workflow on GitHub (it cannot run before it is on
  `main` and has never run); the schedule; the monitor service account and its workload-identity
  binding (the owner-run setup is not done); the `gh api` lookup of the previous verdict by artifact
  name (listing order, the artifact zip redirect, and `actions: read` sufficing for both);
  `download-artifact` with the `drift-verdict-*` pattern when nothing matches and its
  per-artifact subdirectory layout; whether a service-level `roles/run.viewer` binding covers
  `gcloud run revisions describe`; Cloud Monitoring writes and the alert policies (their `gcloud`
  commands are unverified); the drift endpoint against Cloud SQL; a real breach; the retraining
  dispatch and the redeploy that follows it (the `workflow_run` deploy did not fire, see the
  2026-12-07 entry below); and the training reference's
  step population against the completed-steps rule the endpoint counts. **No reference existed for
  any model already in the registry** (no backfill; both have one now, below): the champion
  `m-a44672268ac2` and the candidate `m-008af1ca3879` had none, so their first real verdict was to be
  `no_reference`. The candidate worker has no live traffic, so
  its real checks report `insufficient_data`.
  **Scope change:** the decay re-score (plan task 8, `feature/model-decay-rescore`) and the synthetic
  drift demo (plan task 7, `feature/drift-demo-script`) were handed to a teammate as separate PRs;
  they are not merged and not verified here. With the decay check open, the "model performance" half
  of monitoring is not covered; input drift is. The retraining trigger (task 3 of the deploy plan)
  was added to this PR.
  Open then: merge to `main`, then run the monitor once per lane as a dry run and read the first
  real verdicts; owner-run setup; backfill or a new model with a reference; the decay check and the
  demo; a real breach through the retraining dispatch and the redeploy that follows it.
  2026-12-07 **monitor run live; no drift measurement yet.** #154 merged, and the owner ran the
  monitor setup: service account `agentwatch-model-monitor` with `roles/monitoring.metricWriter`
  (project), `roles/run.viewer` on each of `agentwatch-worker` and `agentwatch-worker-candidate`
  and `roles/artifactregistry.reader` on `agentwatch-models`; a `roles/iam.workloadIdentityUser`
  binding for `all3n2601/AgentWatch` (the pool condition names the repository and
  `refs/heads/main`); the GitHub variable `GCP_MONITOR_SERVICE_ACCOUNT`. The Monitoring API was
  already enabled; the token secrets and the Slack webhook already existed. Finding: the first two
  dry runs failed with `iam.serviceAccounts.getAccessToken` denied for about 2 to 3 minutes after
  the binding was created (IAM propagation); a retry passed. Dry runs (`dry_run=true`): 47921456399
  (production passed with `no_reference` for `m-a44672268ac2`, expected then; the candidate failed on
  the propagation error); 47921856964 (the candidate authenticated; the drift route returned HTTP
  404 because the running worker image predated the route); 47927310383 (the candidate after the
  rebuild: `insufficient_data`, 0 live steps); 47928346196 (production after the champion's reference
  upload: `insufficient_data`). Real run 47928714475 (`lane=both`, `dry_run=false`): success for both
  lanes and the `retrain` job; verdicts production `m-a44672268ac2` and candidate `m-008af1ca3879`,
  both `insufficient_data` with 0 steps and 0 runs, since no traffic has reached either worker.
  The metric `custom.googleapis.com/agentwatch/drift/rows` was created by the first write as
  GAUGE/DOUBLE with one point per lane (value 0, labels `lane` and `model_version`), confirmed
  through the Monitoring API. No Slack message was sent (no alert was due). The `retrain` job's
  `download-artifact` with the `drift-verdict-*` pattern found both lane artifacts and put each in
  its own subdirectory, and it decided `trigger=false` for both lanes (only a breach retrains). The
  previous-verdict lookup step ran in both lanes with `actions: read` and found no earlier verdict
  (as expected: no earlier real run; dry runs upload under another name), so the artifact download
  inside the lookup was not exercised.
  References: the candidate's `m-008af1ca3879` (18 inputs, 19,045 train rows) was pushed by the
  Model pipeline run on `main` after #154 merged (47920813687) as `attribution-reference` version
  `m-008af1ca3879`. The champion's was built from the split-v10 training data (57 inputs, 49,387
  rows; the split SHA-256 `13b2d6c3…` and the `steps.parquet` SHA-256 `b68334bd…` matched the
  evaluation record; a second build was byte-identical; the file's SHA-256 starts `e6210085`) and
  uploaded **by hand** as `attribution-reference` version `m-a44672268ac2`; no backfill command
  exists. The inputs `workload_iterations`, `tests_per_step` and `worker_capacity` are 100% missing in
  the training data of both models, so they cannot read as drift against live traffic (#156, which
  would have excluded them, was closed unmerged for that reason); 24 of the champion's 57 inputs
  have more than 50% missing share in training.
  Local rehearsal (no cloud; a real worker serving the champion locally, synthetic stand-in
  references, a fake `gcloud` shim; **rehearsal evidence, not a recorded run**): a baseline read
  `ok` and a shifted phase (5 times the queue and execution seconds) read `breach` against a
  reference whose missing pattern matches what is posted; against a reference with real values for
  inputs a timings-only feed cannot fill, even the baseline breached (this matters for the demo).
  Timing-only runs leave 22 of 57 inputs missing; 19 can be filled by posting resource samples with
  a declared sampling interval, 3 can never be live. The 24 hour window dilutes a small shifted
  phase (14 shifted runs on 74 baseline runs read `ok`; equal volume read `breach`). One drift
  request took about 48 ms per run (3.6 s for 74 runs) against the 20 s deadline. Rough edges: the
  401 message does not say the monitor's bearer must equal the worker's `AGENTWATCH_SERVICE_TOKEN`,
  and `summary.md` lists only 3 features.
  2026-12-07 **redeploy half of the chain found not firing; fixed by #163 (merged as `418cc927`),
  not run on GitHub.** A Model pipeline run created with a
  `GITHUB_TOKEN` (47941812469, event `workflow_dispatch`) succeeded and `deploy-model.yaml` did not
  run for it, whereas it ran after push-triggered pipeline runs (deploy 47941078179 after push run
  47940367418): GitHub does not fire `workflow_run` for runs created by `GITHUB_TOKEN`. The change
  makes the `retrain` job of the drift monitor and of the weekly decay workflow (which dispatches
  the pipeline the same way, so had the same defect) finish the chain: after dispatching the
  pipeline it finds the run, waits
  for it (every 60 s, at most 50 min), and only on `success` dispatches `deploy-model.yaml` for the
  candidate lane, then production, with the new `automatic` input (decides like an automatic run,
  respects a rollback pin; refused together with `version`, `unpin` or `rebuild`); one Slack message
  reports the ending. Tested: `deploy/model-monitor/tests/test_monitor_redeploy.py` (the script
  against a fake `gh`: success, failure, cancelled, no run found, transient `gh` error, timeout,
  failed dispatch), `test_monitor_retrain.py` (the message texts), `test_monitor_workflows.py` (both
  retrain jobs keep the wait after the dispatch, a 75 minute timeout and `actions: write` on that job
  only), `actionlint`. Unverified until the
  next real retrain: the job finding its run, the wait, both deploy dispatches with the job's token
  (`actions: write`), and the deploy run that follows.
  **Still not verified (as of this entry; the 2026-12-07/08 entries below record what has since
  run):** a real `breach` and its Slack alert; the retrain job's wait and explicit
  deploy dispatches (above); the Cloud Monitoring alert policies (not created, their flags unverified); a
  dashboard (not built); a reference backfill command (not built); the schedule firing by itself (it
  had not fired when this was written); `download-artifact` when no lane produced an artifact (the
  real run's `retrain` job ran after both lanes produced one); the previous-verdict artifact download
  (no earlier real verdict existed); the decay re-score and the synthetic demo script (separate PRs
  by Benoy, not merged); the drift endpoint under real traffic volume; whether the training
  reference's step population matches the completed-steps rule the endpoint counts. Open: a real
  `breach` through the retraining dispatch, the wait and the explicit redeploy dispatches, alert
  policies and a dashboard, backfill, the decay check and the demo.
  2026-12-07 **decay re-score scheduled; first dry run below** (branch
  `feature/schedule-decay-rescore`, merged as #162 as `10b08596`; the re-score module itself merged
  as #158). New: `.github/workflows/monitor-decay.yaml`
  (weekly `23 5 * * 1` plus `workflow_dispatch` with `dry_run`, main only, the monitor service
  account with no added role), `deploy/model-monitor/decay.py` (serving version, contract and schema
  choice, verdict and exit-code check, metric, Slack text, retrain input), `retrain.py` extended
  with a `kind` marker so a decay `breach` on the production lane dispatches the Model pipeline under
  the same 24 hour cooldown (the candidate lane never, `ok`, `no_new_evidence` and `error` never),
  and `publish_metrics.py` accepting `agentwatch/decay/<name>`. Verified locally: `pytest
  deploy/model-monitor/tests deploy/model-deploy/tests pipelines/model/tests/test_decay_rescore.py`,
  ruff, `actionlint`; and the re-score CLI run as the workflow will run it, on the champion pair
  `m-a44672268ac2` with the public DVC dataset pulled into the worktree, read `no_new_evidence` (0
  selected steps from 0 new experiments), and `decay.py report` turned it into an empty
  `metrics.json`, no `slack.json` and a `retrain-input.json` that `retrain.py` does not dispatch on.
  **Still open and unverified:** the workflow has not run on GitHub (it cannot before merge); the
  `gcloud run` read of the serving label and the package download under the monitor identity (the
  live read could not be repeated here: `gcloud` needs re-authentication); `make pull-dataset` and
  the re-score in CI; the metric write of `agentwatch/decay/macro_f1_drop`; the previous-verdict
  artifact lookup; any real `ok` or `breach`, its Slack message and the decay-triggered retrain
  dispatch. **Decay has never produced a real verdict**: it needs at least 3 new replay experiments
  recorded after the training release date (`steps-v1.7+53429e1e159d`), in task groups the champion
  never saw, with at least 1,000 labelled steps and the contract's per-class minimum, versioned in
  DVC. This item stays open.
  2026-12-07 **breach demo run live on the candidate service (synthetic labelled runs, not real
  traffic; the posting script is `deploy/diagnostics/demo_drift.py`, #158).** Baseline monitor run
  47941131784 read `ok` (620 steps, 31 runs, max PSI 0.001, no alert). Shifted monitor run
  47941597268 with `retrain_on_candidate=true` read `breach` (1,220 steps, 61 runs, 5 features
  breaching, top PSI about 1.05 on queue, execution and duration seconds); the Slack alert was
  sent; the retrain decision was `trigger=true` and `model.yaml` was dispatched with
  `GITHUB_TOKEN` (Model pipeline run 47941812469, event `workflow_dispatch`, completed success).
  **Found:** that run did not start Deploy model through `workflow_run` (GitHub does not fire it
  for runs created by `GITHUB_TOKEN`); #163 (merged as `418cc927`) fixes it by having the drift
  and the weekly decay `retrain` jobs wait for the dispatched pipeline run and then dispatch
  Deploy model for the candidate then production lane with `automatic=true`; covered by tests with a
  fake `gh` and workflow-reading tests, **not yet exercised on GitHub** (it needs a real retrain).
  A production-lane breach has not been seen, and no breach on real traffic.
  2026-12-07/08 **decay re-score: first dry run on GitHub.** Run 47953630198 (`monitor-decay.yaml`
  dispatched once as a dry run on `main`, after #162 merged) succeeded: it signed in as the monitor
  service account, read the serving model, downloaded the champion, pulled the public DVC data,
  ran the decay re-score and uploaded `decay-verdict-dry-run`. Verdict `no_new_evidence` (no newer
  labelled evidence exists); the retrain job was skipped. This closes "the workflow has not run on
  GitHub", the workload-identity login, the package download and `make pull-dataset` in CI. **Still
  not observed:** the Monday 05:23 UTC schedule firing (not yet observed), the metric write
  (a dry run does not write), the previous-verdict lookup, Slack, and the retrain dispatch. A real
  `ok` or `breach` decay verdict has never been produced and no decay metric has been published.
  2026-12-07/08 **alert policies exist.** Four Cloud Monitoring alert policies (5xx rate and p95
  latency for `agentwatch-worker` and `agentwatch-worker-candidate`) were created with
  `gcloud monitoring policies create --policy-from-file` (the GA command group; the earlier runbook
  text said `gcloud alpha ... --policy`, now corrected). Their thresholds are unmeasured
  placeholders; the optional uptime checks were not created.
  2026-12-08 **notification channel, drift alert policy and dashboard.** An email notification
  channel "AgentWatch alerts" (enabled) was created through the Cloud Monitoring REST API
  (`notificationChannels.create`; the `gcloud monitoring channels` commands need the beta
  component, which is not installed) and attached to all policies with `gcloud monitoring policies
  update ... --add-notification-channels` (confirmed with `gcloud monitoring policies list`: each
  has one enabled channel). A fifth policy, "agentwatch production drift: features breaching"
  (`custom.googleapis.com/agentwatch/drift/breached_features` above 0, production lane only, hourly
  max alignment), was created. A Cloud Monitoring dashboard "AgentWatch model monitoring" (six
  charts: drift `psi_max`, `breached_features` and `rows` by lane; request counts of both workers;
  production request latency) was created. The configuration is committed in `deploy/monitoring/`
  (the recipient address and channel id are not in the repository). **Not verified:** delivery, as
  no alert has ever fired; the dashboard's drift charts show only the synthetic-demo and manual
  monitor runs so far (the candidate-lane breach is demo data).
  2026-12-08 **inference verified live on the candidate service.** `verify_inference.py` (extracted
  from section 4 of `docs/deployment-submission.md`) ran against the deployed
  `agentwatch-worker-candidate` with the platform service token read from Secret Manager into
  `AGENTWATCH_API_KEY` (never printed): `caller: platform_service; model state:
  ready_not_promoted; features: step-features-v2`; a recorded run (task
  `submission-guide-synthetic`); three steps, each `model=predicted class=retrieval`, confidence
  about 0.91 to 0.93, `missing_inputs=8`; `OK: the served model scored every step`. The production
  service was not exercised this way (it would add a test run to the production demo database).
  2026-12-08 **schedule not yet observed.** `monitor-model.yaml` has been on `main` since #154
  (merged 2026-12-07 21:15 UTC), the cron is `17 */6 * * *`, and by 2026-12-08 00:50 UTC the 00:17
  window had passed with no `schedule`-event run (every run so far is `workflow_dispatch`). GitHub
  can delay or drop scheduled runs, so this is one missed window, not a conclusion. Check:
  `gh run list --workflow monitor-model.yaml --event schedule`, and the same for
  `monitor-decay.yaml` (Mondays 05:23 UTC).
  2026-12-08 **course video recorded and the inference check committed.** The
  [deployment video](https://youtu.be/uJSz93bnL6Y) (9 min) follows path A of
  `docs/deployment-submission.md` from a fresh `ubuntu:24.04` container, with live runs 47989573167
  (deploy dry run), 47989711042 (candidate rebuild, revision `agentwatch-worker-candidate-00006-toh`)
  and 47990746460 (candidate drift check: `breach`, retrain declined by the 24 hour cooldown), the
  inference check against the candidate, and a read-only model-status call to production. Sign-in
  was passed as environment variables, not shown as a browser login. The inference check is now
  `deploy/diagnostics/verify_inference.py` (same logic as the guide's former code block; 10 tests in
  `deploy/diagnostics/tests/test_verify_inference.py` with a fake client), run once against a local
  worker with the champion pair and a throwaway database: three `model=predicted` rows and `OK`;
  without `AGENTWATCH_API_URL` it exits 2.
  **Merged 2026-12-07/08:** #155 manual rebuild, #157 docs, #158 decay module and synthetic demo
  (Benoy), #159 logo, #160 champion rule, #161 submission guide, #162 weekly decay workflow, #163
  redeploy chain.
  **Open for this item:** a real `breach` (production lane or real traffic) through the retrain
  dispatch, the wait and the explicit redeploy dispatches (#163 unverified live); the promotion
  branch of the champion rule; the 6-hourly and the weekly decay schedule firing (not yet observed)
  and a real decay verdict; delivery of an alert-policy email (none has fired); real data on the
  dashboard's drift charts; retraining uses the DVC-pinned dataset (new data
  needs a new dataset version recorded first); the shell registry read in `model.yaml` duplicates
  the deploy driver's Python logic (move it into a tested `ci_report read-champion`); no bootstrap
  commands for a brand-new GCP project (the Cloud SQL instance, `agentwatch-images`,
  `agentwatch-run`, API enablement).
- [ ] Automate the web app's deploy to Cloud Run with a check before traffic moves and a rollback.
  2026-12-07 (branch `feature/deploy-web-workflow`, not merged, not run): the web service
  `agentwatch-web` had only ever been deployed by hand (revision `agentwatch-web-00003-t5t`,
  2026-12-06), so it lacks the admin console, logo and fixes merged since.
  `.github/workflows/deploy-web.yaml` and the driver `deploy/web-deploy/` (`run.py`, `probe.py`)
  build the image with `deploy/cloudbuild/web.yaml` (now also tagged `_GIT_SHA`, the 12-character
  commit), deploy a new revision of the existing service with `--no-traffic` and a `w-<12 hex>`
  tag, check the tagged URL (`GET /login` 200 containing `AgentWatch`; `GET /` 307 to `/login`,
  because the live service sets no `AGENTWATCH_WEB_AUTH` and so runs the default `required`),
  shift traffic by revision name, check the service URL and roll back by revision name on failure.
  A push to `main` touching `apps/web`, `packages/ui`, `packages/sdk-typescript`, the lock and
  workspace files, the web Dockerfile and build config, the driver or the workflow starts it;
  `dry_run` and `force` are dispatch inputs ([runbook](cloud-run-deployment.md#automatic-web-deploys),
  [ADR 0030](adr/0030-web-deploy-workflow.md)). Verified: `uv run pytest deploy/web-deploy/tests
  deploy/model-deploy/tests deploy/model-monitor/tests` (all pass; the web driver's tests use a
  stubbed `gcloud`, HTTP and clock, one loopback server for the real fetch, and no sleeps), a
  mutation check (inverting the rollback condition, and five other changes, each fail a test),
  `ruff` and `actionlint` clean, and the gcloud flags against `--help` of SDK 590.0.1; a read-only
  `gcloud run services describe` and an unauthenticated GET of the existing revision on 2026-12-07
  (env names only: `AGENTWATCH_API_URL`, `AGENTWATCH_WEB_PUBLIC_URL`; `/login` 200, `/` 307 to
  the relative `/login`). **Not verified, so this stays open:** any GitHub run (dry run, deploy,
  skip, force), the build report's image digest and the revision labels on this service, the check
  against the new code, a rollback, the 45-minute job and 30-minute build limits for the roughly
  1.9 GB image, and a signed-in browser session on the redeployed app. The check covers the
  sign-in page and the auth redirect, not a signed-in page or the worker connection. Run the
  workflow with `dry_run=true`, then once for real, and record the run ids here.
- [ ] Put the SDK wheel into the deployed web image (2026-12-08, branch `fix/web-image-sdk-wheel`,
  not merged, not deployed): the live `agentwatch-web` says Settings > SDK "has not been built on
  this server" because `deploy/docker/web.Dockerfile` never produced or copied `dist/sdk`.
  `deploy/cloudbuild/web.yaml` now builds the wheel first (`scripts/build_sdk_wheel.py --output
  dist/sdk` in `ghcr.io/astral-sh/uv:0.9.30-python3.13-bookworm-slim`, pinned by digest, with
  `_SDK_SOURCE_DATE_EPOCH`) and the Dockerfile copies it to `/agentwatch/dist/sdk`; a missing
  folder fails the build. The manifest records `built_from_commit: unknown` (no git checkout in
  Cloud Build). The deploy workflow also triggers on `packages/sdk-python/**`,
  `scripts/build_sdk_wheel.py`, `pyproject.toml` and `uv.lock`. Verified locally: `uv run pytest
  deploy/web-deploy/tests deploy/model-deploy/tests` and `ruff`; the build script run in that uv
  image on a `git archive` copy without `.git` produced the wheel and manifest
  (`built_from_commit: unknown`); a local `docker build` of the web Dockerfile from that context
  put them in `/agentwatch/dist/sdk`, and the web app's own `readSdkWheel` (run in the image as the
  `node` user from `/agentwatch/apps/web`) returned `ok` with the manifest's SHA-256; the same
  build without `dist/sdk` failed at the `COPY`. **Not verified, so
  this stays open:** the Cloud Build run itself (the `ghcr.io` pull from Cloud Build, the
  step's network access to PyPI for hatchling), and the live result. The check is the next
  "Deploy web" run, then Settings > SDK (or `GET /api/sdk/wheel`) after sign-in showing the
  download with a SHA-256.
- [ ] Add Helm deployment, resource requests/limits, readiness checks, and service configuration.
- [ ] Implement GCP/GKE infrastructure, GPU quota/access, and artifact storage as needed.
  2026-12-07 (branch `feature/gcp-project-bootstrap`, not merged): `deploy/gcp/bootstrap.sh`
  creates the Cloud Run environment in a new project in ten idempotent stages (APIs, registries,
  service accounts and roles, Cloud SQL with generated passwords, secrets, the first web and worker
  services, workload identity, GitHub variables and secrets, optional monitoring), from a read-only
  discovery of `agentwatch-512815` ([GCP project bootstrap](gcp-bootstrap.md)). Verified locally
  only: `bash -n`, `shellcheck` 0.11.0, a dry run with forbidding fakes (no `gcloud`/`gh` call),
  and 19 tests against fake binaries (`deploy/gcp/tests/test_bootstrap.py`: refusals, stage order,
  skip versus create, secrets never in argv or output). **Never run against a real fresh project**;
  the Cloud SQL users REST call, the notification channel listing, the build account's roles and
  the database ownership that `gcloud sql databases create` gives are unverified. GKE and GPU stay
  open.
- [ ] Add secrets management, trace redaction, retention rules, and access control for shared use.
  2026-11-16 (A07, branch `feature/trace-redaction`, PR #95): live reasons and the new
  `redact` command's shared copies remove credentials, emails and host paths
  (`trace-redaction-v1`); local evidence stays complete for replay. Tests:
  `services/agent/tests/test_redaction.py` (rules, false positives, reviewer-reported Windows,
  MSYS, `file://`, UNC and quoted-name cases), `test_redacted_copy.py` (copy, colliding keys kept apart, byte-for-byte unchanged files, refusals)
  and `test_replay.py` (altered copies refused, unchanged copies replay). Re-run on the current
  rules over the 104 local `data/evidence` run folders: 0 replacements (2026-11-19). Not run
  on GPU-host evidence yet. Secrets
  management, retention and access control remain open.
  2026-11-20 (A07, Benoy): run on GPU-host evidence. The A06 Ollama-GPU capacity sweep
  `cfg-default-20261111T211237Z-2d75ea` (566 files) had 350 absolute `output_dir` host paths,
  all partly replaced: the path contains a space, so each keeps the tail
  `Watch/AgentWatch/.data/...` (the documented limitation; no user or host name remains). The
  M2 vLLM/DCGM and GPM folders (72 and 58 files) had no host identifiers in JSON; their 216
  replacements were vLLM in-container library paths. Host paths remain in those folders'
  scripts and logs, which `redact` does not copy. The four A07 attempt folders: 0
  replacements; all copies reviewed by hand. Open: handle paths containing spaces.
  2026-11-26 (A07, branch `feature/evidence-redaction-check`, PR #113): `check-redaction`
  (`evidence-redaction-check-v1`) scans a folder or `.zip` before sharing and refuses it (exit 1)
  on any finding or any file it cannot check, including scripts, logs and hidden files that
  `redact` does not copy. Findings give the location and kind, never the value. The redaction
  limitations written into `redaction.json` were reworded: two of their examples matched the
  rules, so every redacted copy would have been refused.
  2026-11-28 (Benoy's review of #113): the check now reads every zip member with a repeated
  name, refuses folders it cannot list and non-regular files, finds secrets held as JSON field
  values and secrets split across lines, and lists deeply nested JSON and damaged or unsupported
  zip members instead of crashing. `redact` now replaces a string held under a secret name
  (`"api_key": "..."`), leaves quoted placeholders alone so a copy redacts to itself, and
  refuses JSON Python cannot load instead of crashing. Tests:
  `services/agent/tests/test_redaction_check.py`, `test_redacted_copy.py` and
  `test_redaction.py` (review regressions). An independent review then found, and the same
  change fixes: zip data no member shows (folder entries holding data, archive and member
  comments, bytes before or between members) passing as clean, and on a second pass the rest:
  comments on empty folder entries, bytes after the end record, in place of a data descriptor or
  in unknown extra fields (now every byte must belong to a known record, local and central names
  must match, and extra fields must be of a known kind and structure, their bytes also checked
  as text); a crash on zip names that are not UTF-8; JSON secret fields under dotted or spaced
  names, `Authorization`/`Cookie` headers or in lists; quadratic matching in the address, URL
  and secret-assignment rules (a 200 KB line took from a minute to over two; unquoted values are
  now matched by a linear scan with no length limit, about 0.2 s per 200 KB at worst; checking
  takes about 0.5 s per MB of plain logs and up to about 1.3 s per MB of evidence or JSON-line
  logs); `redact` copies refused for a truncated private key or a source folder named after a
  person; output lines forged by control characters in file
  names; and the samplers' own `/proc/pressure/cpu` reasons being refused. Fifth review round
  (2026-11-29): a crash on an end record whose fields hold its own signature (the record is now
  chosen as `zipfile` chooses it, and a malformed record is a layout problem); folder names in
  a folder bundle, empty ones included, now checked; an address whose local part is longer
  than 64 characters replaced whole again; `/proc` and `/sys` paths redacted again except a
  fixed list of kernel interface files (`/proc/pressure/cpu`, `/sys/fs/cgroup/cpu.max`); an
  empty `.env` value no longer taking the next line as its value; and a zip of folders alone
  refused with its findings instead of exiting 2. A further independent review found, and the
  same round fixes: member data that Python's reader skips but `unzip` extracts (stored bytes
  past the declared size, bytes after the end of a deflate or bzip2 stream; each member's data
  must now decode to exactly its size, and other compression methods are refused); a stored
  name hidden behind a Unicode path field or a NUL character; and JSON-only checks lost when
  JSON was read as text (a `.json` or `.jsonl` file that does not parse is now refused, as
  `redact` refuses it; JSON records in log files are parsed; escaped backslashes are also read
  unescaped; and a quoted value runs to its own closing quote). Sixth round (2026-11-29): each
  local header must agree with its central record (flags, method, CRC, sizes; with a data
  descriptor each field may be zero, as Info-ZIP writing to a pipe leaves them), since a
  streaming reader trusts it; zero padding after the end record (`bsdtar` to a pipe) is
  allowed; the bundle's own name is checked; kernel interface files are kept in Markdown code
  spans and before `!`, `?`, `&` and similar, but only when nothing in the rest of the word
  could hold a path, address or assignment, and a run of dots after one is matched in linear
  time; a secret across lines is no longer hidden by a JSON-line finding; and the
  tests skip, rather than fail to collect, where Windows lacks `geteuid`, FIFOs or symbolic
  links. Seventh round: the method is now `trace-redaction-v2`, since its output differs from
  v1 (#95), and a copy recording v1 should be made again; Windows junctions are refused and
  never entered, like symbolic links, by both commands; only whole `$VAR`/`${VAR}`
  references, the rules' own placeholders and tokenizer markers are exempt under a secret name
  (`<hunter2>` and `${VAR}hunter2` are values), in JSON and in quoted and unquoted text alike, so
  a quoted `"$VAR"` and an unquoted whole reference with a digit (`api_key=$OPENAI_KEY_2`, which
  `main` redacted) are now kept as they are in JSON; `=` no longer ends a kept kernel path; an
  offset too large to seek to is a layout problem with a report, not an unreadable bundle; a
  folder of many folders is walked in linear time; and `redact` names the first refused file
  in name order. Eighth round: names are judged one part at a time, in both commands and in the
  file list of a manifest `redact` wrote, so a harmless layout such as
  `baseline (clean)/data/trace.json` is no longer read as a host path, while an absolute name, a
  drive path, UNC path or `file://` URL after any part, and a value spanning parts are still
  found; and an unquoted value after `=` must be on the same line, so an empty `HF_TOKEN=` never
  takes the next line, while after `:` it may unless that line is an unindented `NAME=value`
  assignment (indented values and base32 or base64 with `=` padding are still found). Ninth
  round: a shell expansion in braces is part of one value, never a lone `$`, alone, in a row
  (`${A}${B:-x}`), nested (`${A:-${B:-x}}`) or left unclosed (then to the end of its line): a
  required-variable form (`${VAR:?message}`) is kept, and one with a default
  (`${VAR:-changeme}`), which may carry a real value, is replaced whole; and the name in a zip's
  Unicode path field is judged as a name.
  Tenth round (owner review): a lone surrogate from a `\ud800` escape in JSON is shown escaped in
  the report instead of ending `check-redaction` with a traceback, and `redact` refuses that file
  (exit 2); blank lines are skipped without building per-line objects (a 2 MB file of newlines
  took 13.8 s and 396 MB, now 0.7 s and 54 MB; the remaining whole-text pass is linear, 5.6 s for
  8 million lines around one secret); the README names the words the secret-name rules actually
  match; and the ZIP64 tiny-archive test accepts Python 3.14's earlier refusal. A differential
  fuzz of the old and new line pass (200,000 texts) found no difference.
  A differential fuzz of the rules against
  `main` (900,000 strings) differs only where intended: kernel interface files kept, local
  parts taken whole (including ones of symbols only, which `main` skipped), quoted values
  holding escapes or the other quote, empty `.env` values, truncated keys, a second pass, and
  credential URLs glued to a word now found; outside kernel files and empty `.env` values it
  never redacts less. Two 20,000-archive mutation fuzzes (signatures and bytes overwritten,
  inserted or deleted) raised no exception, and 30 zips of a `redact` copy made by Info-ZIP
  (to a file and to a pipe, `-0`, `-9`, `-fd`, `-fz`), `ditto`, `bsdtar` (to a file and a pipe),
  `jar`, Go and Python (stored, deflate, bzip2, streamed, ZIP64) are clean, except a ZIP64 zip
  streamed to a pipe (`zip -fz -`), which Python's `zipfile` cannot read and so refuses.
  Run on 11 local evidence folders (an overhead folder, 6 agent runs and the 4 A07 CPU
  attempt folders of 2026-11-29), raw and as `redact` copies: all clean. Not yet run on a
  GPU-host bundle.
  2026-11-29 (#118, branch `fix/redact-unlistable-folder`, stacked on #113): `redact` now refuses
  a source folder it cannot list (exit 2, no partial output), as `check-redaction` already did,
  instead of leaving its files out of a copy that looked complete. 2026-11-30, after review: it
  also refuses a folder it can list but not enter (read without search permission: Python 3.14
  dropped its files silently and 3.13 raised a bare `PermissionError`) and a FIFO or other
  non-regular file, which it used to leave out unrecorded. Tests: four in
  `services/agent/tests/test_redacted_copy.py` (a simulated listing error; on POSIX, a real folder
  without read permission and one with mode `0o644`; and a FIFO), passing on Python 3.13 and 3.14.
- [ ] Document threat boundaries, backups, restoration, deployment, and incident procedures.
- [ ] Set cloud budgets and measure workload, instrumentation, and serving costs.
- [ ] Reconcile the unused Go control plane/CLI and placeholder SDK/Protobuf contracts with the
  adopted architecture; retire or implement them deliberately.
- [ ] Export/version the actual FastAPI contract and add clients/compatibility checks.
- [ ] Rehearse the reviewer-selected contention demo and preserve backup recordings/results.

**Exit test:** Start from a clean environment, deploy, record an agent task, identify a selected
bottleneck, inspect its evidence, and recover from a service/model failure. Validate secrets and
redaction, resource limits, backups, cost controls, and the full CI release path.

## Final project acceptance still to demonstrate

### Optimization extension planned October 13 2026

The [optimization layer plan](optimization-plan.md) adds the following future work. All items
are unimplemented/unverified; the planning update is not execution evidence. O labels match
task titles on the Team Planner; its generated card IDs are separate. The board stages run
from M3 through M6 and do not renumber the implementation milestones above.

- [x] O01 — Rohit: accept policy/evaluation contracts and numerical gates after C01/A04/M01.
  Proposed as `opt-contract-v1` (2026-10-26): [the optimization contract](optimization-contract.md)
  and `pipelines/model/optimization-contract.toml`. Open until all three teams accept it.
  2026-11-20 (Benoy, branch `docs/optimization-contract-v2`): proposed `opt-contract-v2` replaces
  v1's placeholder minimum of 2 frozen evaluation tasks with 4. Every batch runs every frozen
  task, so 4 tasks over the minimum 5 pairs give the 20 completed tasks per configuration; the
  agent's six tasks (PR #85) leave two for development. No other value changed and v1 was never
  used by an evaluation. The O04 synthetic fixtures now freeze four tasks over 5 pairs.
  Review follow-up 2026-11-22: "used once" means once per experiment; a later experiment (a
  second host, or after a failed or inconclusive evaluation) may freeze the same tasks and must
  say so. Page wording only; the TOML's parsed values and hash are unchanged.
  Verified in WSL Ubuntu: `pipelines/data/tests` and `tests/contract` 1,306 passed; Ruff clean.
  Still proposed: acceptance needs every team's row in the contract page's acceptance table.
  2026-11-24 (Benoy): acceptance of `opt-contract-v2` requested in #109; each team accepts on
  that pull request, then one commit fills the table and sets `status` to `accepted`.
  2026-11-25: accepted by every team on #109 (Agent & experiments: Benoy Joseph
  (2026-11-24); Frontend & ML: Rohit Biju (2026-11-24); Data & backend: Akshay Keerthi AS
  (2026-11-25)). `status = "accepted"` changes the contract's canonical hash from `8e9bba65`
  to `0981612d`, so the clean 2026-11-24 A07 GPU vLLM verdict (O06 above) was re-judged from
  the same saved attempts, host label `rtx5070-laptop-wsl2`. No new measurement:
  `within_budget` with every figure unchanged; only the contract's status and hash differ.
  SHA-256:
  - `accepted-verdict-sampling/overhead-verdict.json`: `6f2e5e3f1a9fa085bbdf8ccc5bb9baa6ba6a6c0ce360fd63d0e7202d0931d03c`
  The admission verdict is not re-judged here: Akshay's acceptance found that
  `admission-overhead-v1` pauses only before `admission_on` requests, so the two
  conditions are paced differently. The evaluation uses an admission verdict re-measured
  after that fix.
  Verified: `tests/contract/test_optimization_contract.py` with the table filled.
  O01 complete 2026-11-25: `opt-contract-v2` accepted here (#109) and `eval-contract-v3`
  accepted on 2026-11-12 ([evaluation contract](evaluation-contract.md)).
- [ ] O02 — Allen: validated versioned manual controls and audit history after O01/B01/B02.
  Implemented 2026-11-03 on branch `feature/concurrency-policy` (not yet merged):
  [versioned manual concurrency policy](concurrency-policy.md), migration
  `0004_concurrency_policy.sql`, immutable audit versions, request-id idempotency, optimistic
  `expected_version`, links to live coding-agent runs, SDK/OpenAPI/TypeScript contracts and a plain
  Controls screen. Verified locally 2026-11-03 with PostgreSQL: full local runs were 1,535 Python
  passed/0 skipped and 82 web tests passed, with lint, typecheck, build, Go and Compose checks
  clean. After the final review fixes (2026-11-03: full `before` cursor range, "not enforced"
  wording in UI/API/SDK docs, integer-only limit schema, restore/`restored_from` table check),
  re-verified locally: 70 policy tests passed (`services/worker/tests/test_policy_contracts.py`
  36, `test_policy_store.py` 22, `test_policy_api.py` 12), `services/worker/tests` 280 passed/0
  skipped, and 83 web tests passed (11 in `apps/web/tests/policy-api.test.ts`) with lint,
  typecheck and build clean. Web viewport/accessibility checked 2026-11-03 (controller browser
  check, Playwright, `next dev`): 768, 640 (1280 px at 200% zoom) and 384 (768 px at 200% zoom)
  CSS px wide with no horizontal overflow; 13 focusable controls reachable in logical order with
  visible focus; no control under 44 px at 768. Follow-up review on 2026-11-03 added a same-origin
  JSON check and streaming byte limit to the policy proxy and kept malformed limit input visible
  for validation. Playwright covers cross-origin and oversized requests and malformed form input.
  Run links
  record the version *active while the run was open*, not enforcement. Still open: enforcement
  (O03), the finished controls UI (O05), real-hardware evaluation (O06) and the optimization
  contract's acceptance (O01; now `opt-contract-v2`).
- [ ] O03 — Akshayaa: bounded runner admission and cleanup after O02/A02/A03.
  Implemented 2026-11-09 on branch `feature/runner-concurrency-limits` (not yet merged),
  [ADR 0010](adr/0010-runner-process-admission-limits.md): `run` and the new `batch` command read
  the active `coding-agent` policy and admit every model request and test job through one
  runner-process controller, with first-in-first-out queues bounded in length and wait,
  cancellation and run-deadline exits, permits returned on every path (an abandoned model
  request keeps its permit until it really ends), and new versions applied to new admissions
  only. The inference limit applies only to the service the policy names, so vLLM runs record
  it as not enforced. Scope is one process; no global limit is claimed. Admission records in
  `agent-evidence.json` correlate policy version, limit, step, span, resource and clock;
  `coverage-v4` splits each step's queue into admission wait and dispatch.
  Verified locally with test doubles for the model: `services/agent/tests/test_admission.py`,
  `test_runner_admission.py`, `test_cli.py` and `test_coverage.py`, plus two dedicated-PostgreSQL
  tests in `test_live_integration.py` that set and change policy through the real API. Each of
  18 admission controls was also removed once to confirm its test fails. Real CPU batch
  2026-11-09 (`batch --task fix-mean-empty --repeat 2`, Docker Ollama `qwen3:1.7b` on the
  development Mac, isolated test-database worker, policy version 1 with `inference_requests` 1):
  the two runs' inference permits never overlapped and alternated first in, first out (each
  wait matched the other run's request time), every permit came back, and the runs shared one
  clock domain. Both runs then **failed** at their 1800 s limit: CPU model calls took 57-430 s
  each, and at limit 1 each run also waited for the other's. That is the cost of the limit on
  this host, not an evaluation (O06). Rerun the same day with a 3600 s limit, from a script
  using the `batch` wiring with 0.5 s sampling (the CLI's 0.25 s caps a GPU-registered run at
  2000 s): both runs **completed** with verification passed in 858 s of batch time; 12 model
  requests and 4 test jobs were admitted, no inference permits overlapped, none was refused or
  held at closure, and 775 policy polls had no failures. Model calls took 16-279 s this time;
  CPU inference speed on this Mac varies several-fold between runs. Evidence is local to the
  Mac, not committed. Review fixes 2026-11-10 (PR #60, Benoy and Allen): a policy failure
  during a run now refuses queued and new admissions at once and fails each run with its own
  reason (exit 1) instead of a runner error; a run's evidence counts its own admissions, with
  the process's state under `admission.process`; waits are tick differences from one arrival
  instant; a version without a limit records `enforced: false`; coverage joins admission
  records by step and span and treats duplicates as inconsistent; a batch run without an
  outcome records `task_passed: null`. Covered by new tests in `test_admission.py`,
  `test_runner_admission.py` and `test_coverage.py`, and each of the 13 fixes was removed once
  to confirm a test fails. The CPU batch above predates these fixes and was not rerun. Open:
  PR review and CI, Benoy's GPU validation, and O02's formal acceptance.
- [x] O04 — Akshay: paired-run manifests and comparison validation after O01/D02.
  Implemented 2026-11-05 in PR #58, merged to `main` as `346525e` on 2026-11-10:
  [optimization experiment evidence](optimization-evidence.md), preregistration manifests checked
  against `opt-contract-v1` (contract hash, frozen tasks, model/hardware/power/state identity,
  arrivals, one-control candidates, queue bounds, repetitions), policy hashes, a seeded paired
  schedule, batch records rejected with a code on any identity, schedule, policy or task mismatch,
  and deterministic paired comparison records that keep failed, rejected and unpaired attempts and
  leave unobserved values null. Batches must also match the condition's injection state, the
  preregistered arrivals (within a declared tolerance) and the schedule order, and admission waits
  are judged against the declared queue bounds. Failures in failed or aborted batches still count,
  and any rejected, missing or unpaired evidence makes a comparison insufficient. Gates stay
  `not_evaluated` (O06). Each completed batch must also record the injector set it applied,
  equal to the preregistered one, and every started task must link agent evidence proving its
  task content, configuration and acceptance, with a present non-boolean `task_passed` rejected
  as malformed (reviews on PR #58). Verified on synthetic experiments only: 156 cases in
  `pipelines/data/tests/test_optimization_{manifest,batches,comparison}.py`. Open until O06
  records a real experiment in this format.
  2026-11-21 (branch `fix/optimization-policy-enforcement`, review finding on PR #100): a batch
  record's `policy` showed only what the experiment set, so a candidate run whose inference
  limit named another model server, and so was never enforced, was accepted as that
  candidate. Batches are now also rejected as `policy_not_applied` unless each linked run's own
  admission evidence (final control state and every request's `limit_at_arrival`) shows exactly
  the slot's limits, for baseline and candidates alike. Synthetic experiments only: 169 cases
  in the same three test files.
  2026-11-26 (Benoy, ticked with the O06 evaluation): the first real experiment in this format,
  the O06 evaluation on the GPU laptop (manifest `67cde32f…`), validated all 82 batch records
  and wrote a comparison with every pair `sufficient` (10 of 10 per condition and candidate;
  details and hashes under O06).
- [ ] O05 — Meghana: manual controls and UUID-specific comparison UI after O02/F02.
  Implemented 2026-11-11 on branch `feature/optimization-controls-compare`, rebuilt on the glass
  workspace (not yet pushed or reviewed; supersedes the unmerged `feature/optimization-view`).
  **Assumption, with Allen's decisions:** "selected saved UUIDs" means the saved `/v1/runs`
  experiments, not live runs. Saved runs record no concurrency policy, so the policy is always
  unknown: when every recorded setting matches, Compare shows neutral observed differences with
  "Policy not recorded; full compatibility cannot be verified", never "Configuration match".
  Controls (`components/concurrency-controls.tsx`, glass `FieldRow`, `KeyValueList`,
  `AlertBanner`, `StatusBadge`): the form starts from the active limits, previews the change,
  refuses no-op sets, confirms disable and restore, tells a stale `expected_version` from a
  reused `request_id` (by the service's `detail` text; no error code exists), retries
  unconfirmed changes with the same `request_id`, shows the last read time and pauses changes
  after an inconsistent read. A live run's Live status tab (`/live`, `/runs/UUID?tab=status`)
  lists the versions linked while open, the limits its runner applied (not recorded) and the
  current policy. Compare and the Runs selection share one rule (`lib/run-compatibility.ts`):
  every setting is match, mismatch or unknown, including competing iterations (contention) and
  the policy; a mismatch suppresses every delta, ratio, ranking and headline and lists the
  differing settings; no faster/slower claims or better/worse colouring (`DeltaChip neutral`).
  Compare shows exactly the `?baseline=` and `?run=` UUIDs and never substitutes another run.
  Not shown, because no API serves them: limits a runner actually applied (admission records
  stay in local `agent-evidence.json`), O04 comparison records, batch completion time,
  throughput and p95 task latency (shown as "Not recorded"). No automatic actuation. Verified
  locally 2026-11-11 on `origin/main` at `50f393d`: `make check` passed (249 web unit tests
  including `tests/compare-page.test.ts`, `runs-page.test.ts` and `policy-api.test.ts`; 2,521
  Python passed, 177 skipped for no test database, Docker or OpenMP; Go tests passed), and 50
  Playwright tests passed against the production build, including
  `e2e/concurrency-controls.spec.ts` (11), `e2e/run-policy.spec.ts` (5) and
  `e2e/compare-runs.spec.ts` (9: direct URLs, recorded mismatch, differing and missing
  contention, unknown policy, missing and invalid UUIDs, keyboard selection, the Runs
  selection link, unavailable history). Deliberately breaking delta suppression, the unknown
  policy, the contention check or the neutral colouring each made a test fail. Viewports
  (Playwright, production build): Controls, the live and run-page Live status tabs, and Compare
  (unverified, blocked and empty) at 390, 768, 1280×800, 1440×900, 640 (1280 px at 200%) and 384
  (768 px at 200%) CSS px: no horizontal page overflow; no page scroll at 1280×800 and
  1440×900. Open: Allen's API gaps (applied admission limits, saved-run policy linkage, a `409`
  error code, a consistent active-plus-history read); owner browser check, PR review and CI.
  Review follow-up 2026-11-12 (PR #73, reviews at `fb61185`; merged `origin/main` at `b3197f8`):
  a mismatch draws no paired bars on Compare (`pairedBarLengths` in `lib/compare-page.ts`;
  values listed as text); the Live status tab reads its policy again every 10 s while the run
  is open (`nextRunPolicyReadMs`), dates the current policy, reads only the active version and
  the newest history entry (`/api/policies/concurrency/current`) and shows an inconsistent read
  as not confirmed (`currentPolicyText`, `controlsConsistent`); a coding run without agent
  evidence has an unknown model, never a match; the policy row is found by ID and one
  `verdictBadge` serves the Configuration tab and panel; `deltaTone` keeps a faster neutral
  delta uncoloured; Controls notices are linked to their inputs, Retry states the change it
  resends and Read again keeps focus. Verified locally: web lint, typecheck, 261 unit tests,
  production build and 55 Playwright tests passed. Not yet pushed or re-reviewed.
- [x] O06 — Benoy: real hardware evaluation and restore checks after O03/O04/O05/A05/A07.
  Done 2026-11-26: no promotion, both candidates fail (evaluation entry at the end of this item).
  2026-11-21 prerequisite (branch `feature/vllm-inference-admission`,
  [ADR 0015](adr/0015-policy-versions-name-their-inference-service.md)): a policy `set` may
  name the inference service (`ollama` or `vllm`), stored in that version's
  `controlled_services`; omitted keeps the active one, disable keeps it and restore takes the
  restored version's. Runners on the named server apply the limit, so vLLM runs can now be
  limited; the runner itself is unchanged. API, both SDKs and the Controls page (service choice,
  "Inference: 1 on vLLM") updated. Verified locally with synthetic policies: worker suite and
  agent policy tests against PostgreSQL (WSL 410 passed, Windows attribution modules 119
  passed), web lint, typecheck, unit tests, production build and Playwright
  `concurrency-controls` and `run-policy` specs (21 passed). No hardware run; O06 stays open.
  2026-11-22 admission overhead measurement (branch `feature/admission-overhead`,
  [admission overhead](admission-overhead.md)): `make agent-admission-overhead` alternates the
  runner's first model request without and with admission (a policy watcher and an inference
  permit under the active policy, limits unchanged and re-read at the end), protocol
  `admission-overhead-v1`. `overhead-verdict` judges it against the contract's
  `max_median_admission_overhead`, which `OptimizationContract` now loads. Verified with test
  doubles only: `services/agent/tests/test_admission_overhead.py`,
  `tests/contract/test_admission_overhead_attempts.py` (the verdict reads a saved measurement)
  and `pipelines/data/tests/test_overhead_verdict.py`. No hardware measurement yet.
  2026-11-24 GPU measurement (Benoy, RTX 5070 Laptop/WSL2, host label `rtx5070-laptop-wsl2`):
  `within_budget` under `opt-contract-v2` (`8e9bba65`). vLLM `Qwen/Qwen3-1.7B@70d244cc86cc`
  (`max_num_seqs` 2, `gpu_memory_utilization` 0.6), task `fix-mean-empty`, the candidates'
  policy set (`inference_requests` 1 on vLLM, enforced, policy version 14 for both attempts),
  1 s poll. Two attempts of 3 warm-ups and 30 pairs, 22 tokens and one reply digest in every
  request:
  - attempt 1: median −1.54% [−2.66%, −0.20%], baseline CV 0.027, 6 of 30 requests overlapped a
    poll;
  - attempt 2: median −1.58% [−4.88%, +1.19%], baseline CV 0.034, 11 of 30 overlapped a poll.

  Admission cannot make a request faster; the negative medians are most likely the recorded
  ABAB order (`admission_off` always runs first), so this shows no measurable overhead, not a
  speed-up. The policy was restored to no limits afterwards (version 15).
  Two earlier attempts the same session were lost unsaved: the command wrote its report into a
  directory nothing had created (`FileNotFoundError`). Their results were never seen; the
  measurement was repeated after the fix in this PR (commit `4f2b761`, which changes only that
  directory creation), and the lost attempts' remaining files are kept with the evidence.
  Display apps (browsers) stayed open on the measured GPU, as in A07. Reports are not in the
  repository; SHA-256:
  - `attempt-1/…-0117df/admission-overhead.json`: `3e638f3bd5dd9bceb98407fdbe825360cd10a2880e6ec748c79a82081839fada`
  - `attempt-2/…-59606a/admission-overhead.json`: `7606f7e6e47a9a935430994d0139322444b1df4cec4b07b9b43da3257e566614`
  - `verdict/overhead-verdict.json`: `bc8fc5c595c9abd3fd04ba6de5c6c3e601188337c072708b4a18ac7c16b53536`
  2026-11-24 clean re-measurement for O06 (Benoy, same host, label `rtx5070-laptop-wsl2`, main
  `f5f4fdd`): the attempts above had browsers open, which the contract's deviation rule
  (#109) excludes from promotion, so the two verdicts the vLLM evaluation needs were measured
  again with browsers and other apps closed. Only Windows display processes (shell, Start,
  Search, input, Widgets) and the operator's VS Code held contexts on the GPU, the same list
  before and after the attempts. Same settings as before; under `opt-contract-v2` (`8e9bba65`):
  - A07 GPU vLLM (`resource-sampling-overhead-v2`, DCGM and GPM probes, 0.25 s):
    `within_budget`; attempt 1 +1.13% [−0.50%, +3.17%], CV 0.026; attempt 2 +0.80%
    [+0.63%, +1.15%], CV 0.016; 30 pairs each.
  - Admission (`inference_requests` 1 on vLLM, enforced, policy version 16, 1 s poll):
    `within_budget`; attempt 1 −1.93% [−3.20%, +1.72%], CV 0.028, 4 of 30 requests
    overlapped a poll; attempt 2 −0.33% [−3.34%, +4.00%], CV 0.029, 7 of 30; 22 tokens and
    one reply digest throughout. The policy was restored to no limits (version 17).
    **Superseded** (2026-11-26): these attempts are `admission-overhead-v1`, which paced the
    two conditions unevenly (#111), so this verdict cannot judge the admission gate and is
    replaced by a v2 re-measurement. The cause of the negative medians (fixed order, the
    uneven pause, or both) is undetermined; they mean no measurable overhead, not a speed-up.

  Reports are not in the repository; SHA-256:
  - `vllm-sampling-attempt-1/…-3b93ea/sampling-overhead.json`: `7aa92658bb65a3a513f8ca4d1998a534016577af7d904ef8a815be2230b7ef25`
  - `vllm-sampling-attempt-2/…-dae3b6/sampling-overhead.json`: `46445a4bf388a1aab851fbe77c6efadfceefa977917b92366870fe03658d64f7`
  - `admission-attempt-1/…-f22a73/admission-overhead.json`: `9e0a69fd3f58148fb18050c5c6e8728bc300c6a7d0938c00b3277bb5b4663c90`
  - `admission-attempt-2/…-fb0554/admission-overhead.json`: `dea7197990c6d7fe07dadf269fd38f7c36ccdd36eaaa8d516bfaa93f1d49275e`
  - `verdict-sampling/overhead-verdict.json`: `0b3ccab4a3fdea69f665909e7b3cca04dca497476e9dfa5e91fcc2f139f88476`
  - `verdict-admission/overhead-verdict.json`: `002b8a8858b46c695db8bf7be316e6e9380ce7b3f0f496a701b932d783834806`
  2026-11-22 batch runner (branch `test/optimization-evaluation`,
  [running an optimization experiment](optimization-run.md)): `make optimization-plan` prints
  the manifest blocks this host preregisters (task configuration digests, queue bounds, and the
  measured model, hardware, power and fixture state); `make optimization-run` derives the
  schedule and runs its slots in order, applying and reading back each batch's policy,
  submitting tasks at the preregistered offsets in one runner process, running the contended
  condition's injectors and writing one `opt-batch-v1` record per attempted batch. Records are
  never overwritten, any batch that does not complete stops the experiment, and the baseline is
  restored and read back on every exit. A host that no longer matches the manifest stops before
  the batch is attempted. `AgentRunner.configuration_digest()` gives the digest before a run.
  Verified at that point with test doubles only: `services/agent/tests/test_optimization_run.py`,
  `test_host_identity.py`, and `tests/contract/test_optimization_batch_records.py`, whose
  records the O04 checker accepts for both conditions (it found that a pre-run digest omitted
  the task's tools). The hardware pilot below came later; gate evaluation is a separate PR.
  2026-11-22 development pilot on the GPU laptop (runner `fde030f`, vLLM `max_num_seqs` 2,
  [results](optimization-run.md#development-pilot-2026-11-22)): two development manifests
  (`fix-mean-empty-r1`, `fix-median-even-r1`; candidates `inference-1`, `tests-1`; prefill flood
  at concurrency 2), each stopped after 7 records; 14 batches completed with every run passing,
  policies enforced and restored, no starvation or leaks. Contended baseline batches took
  14.8–15.0 s and `inference-1` batches 22.3–22.4 s; clean batches 7.2–7.5 s for every
  configuration. Development evidence only, never compared. It also showed that
  `optimization-run` takes queue bounds from the manifest only, so the run's documented flags
  were corrected. The evaluation keeps this design and waits for contract acceptance.
  2026-11-22 review fix: a batch interrupted after submission (sleep, WSL shutdown, kill) is
  no longer rerun into the same run directories on resume. An attempt marker written before
  submission lets the next run record it as `failed` from what it left, an error after
  submission also gives a `failed` record, and finish ticks come only from the run's own
  journal records. A Ctrl+C during the pre-batch wait now leaves the next slot unattempted
  and runnable (the waits wake on the cancel), and a batch that cannot be prepared after its
  policy is applied gets a `not_started` record. Regression tests in `test_optimization_run.py`,
  `test_optimization_host.py` (waits, model identities, injectors, command refusals) and the
  O04 contract test.
  2026-11-22 gate evaluation (branch `feature/optimization-gates`,
  [optimization gates](optimization-gates.md)): `make optimization-gates` recomputes the
  comparison and judges every contract gate per condition and candidate from the contract's
  `[gates]` table (same file, checked by hash), including baseline stability from each
  baseline run's root step and the A07 overhead verdict for the experiment's model. Zero-tolerance
  failures decide a candidate on any sample; otherwise insufficient evidence or an unstable
  baseline is inconclusive. Nothing is promoted while the contract is proposed. Admission
  overhead comes from an `admission-overhead-v1` verdict (`ADMISSION_VERDICT`); without one it
  is not evaluated and no candidate can pass. Verified on synthetic experiments only:
  `pipelines/data/tests/test_optimization_gates.py`.
  2026-11-25 admission pacing fix (branch `fix/admission-overhead-pacing`): Akshay's acceptance
  on #109 found that `admission-overhead-v1` paused only before `admission_on` requests, so
  idle time before the timer differed by condition. `admission-overhead-v2` pauses before
  every timed request in both conditions, drawn from the same seeded distribution and recorded
  as `untimed_pause_seconds`. The verdict judges v1 and v2 against the admission budget; the
  optimization gates use only v2 groups, and no admission group judges instrumentation
  overhead. Regression tests in `services/agent/tests/test_admission_overhead.py` and
  `pipelines/data/tests/test_optimization_gates.py` fail on v1 and pass on v2; agent, data and
  contract suites 2,425 passed in WSL with PostgreSQL. The admission verdict O06 uses is
  re-measured with v2 on the GPU laptop, under the clean setup.
  2026-11-26 v2 measurement (Benoy, same host, label `rtx5070-laptop-wsl2`, branch at
  `3a27801`, `opt-contract-v2` accepted `0981612d`): `inconclusive`, so the O06 admission gate
  cannot pass and the evaluation can at most conclude "no promotion". vLLM
  `Qwen/Qwen3-1.7B@70d244cc86cc`, `inference_requests` 1 on vLLM (enforced), 1 s poll, 30
  pairs per attempt, 22 tokens and one reply digest in every request. Both runs are kept:
  - Run 1 (policy version 18): attempt 1 +1.55% [−3.91%, +10.88%], CV 0.083; attempt 2 −0.99%
    [−8.60%, +6.66%], CV 0.078. Deviation: Phone Link restarted itself 27 s before attempt 1
    and held a context on the GPU throughout, so under the contract's rule this run could
    never support a promotion; the per-process GPU utilization capture also failed (a path
    error in the operator's script), so none was recorded.
  - Run 2, repeated once because of that deviation (policy version 20): attempt 1 +5.91%
    [−2.38%, +10.40%], CV 0.084, `inconclusive`; attempt 2 −0.04% [−0.34%, +0.19%], CV 0.058,
    `within_budget`. Clean: a watcher stopped Phone Link every 2 s and logged no restart, the
    GPU process list was the same before and after, and only Windows display processes and
    the operator's VS Code held contexts. Their GPU utilization before and after each attempt
    (Windows per-process GPU Engine counters, NVIDIA adapter): `dwm` 0.06–0.34%, VS Code
    0.08–0.19%, System 0.04–0.17%.

  No further run was made: run 2 had no deviation, so repeating it would only be rerunning
  until it passes. v2's attempts are noisier than v1's (baseline CV 0.06–0.08 against
  about 0.03), and run 2's baseline median moved from 0.28 s to 0.32 s between attempts a
  minute apart, more than the 5% budget. A likely but unverified cause is the GPU clocking
  down during the idle pauses v2 adds before every request. A protocol that keeps the GPU
  warm, uses more pairs and counterbalances the order would need declaring and reviewing
  before any new measurement. The policy was restored to no limits after each run (versions
  19 and 21). Reports are not in the repository; SHA-256:
  - run 1 `attempt-1/…-2c9a2a/admission-overhead.json`: `62d692a63a29196486c7e86b9c406f1e184604cf217951271aca094344175535`
  - run 1 `attempt-2/…-718c33/admission-overhead.json`: `e0fd4cfeb1c5eb72599003285511c7dc4b130865e6ca67287f54bf4441cad0ad`
  - run 1 `verdict/overhead-verdict.json`: `581268d4a0064c9a50bbd800b62993b4a6a40f6546560011e50b1d8855950219`
  - run 2 `attempt-1/…-d7e2e4/admission-overhead.json`: `dc18b579760d6c3e0e0344cd3f9ef9a740acc1200cfe26ab956841e69322098e`
  - run 2 `attempt-2/…-dc715d/admission-overhead.json`: `2d98618a64eb4498e99c13e494291f288ac08aad87dea3dd36d6808c8ad65c5b`
  - run 2 `verdict/overhead-verdict.json`: `f099280f38f4265b0f71ebdc1d1ac7ce16b785a9b6969a45d422d0736767cb97`
  2026-11-26 evaluation (Benoy, same host, label `rtx5070-laptop-wsl2`, runner at main
  `d84e0b6`, `opt-contract-v2` accepted `0981612d`): **no promotion**; both candidates fail.
  One `evaluation` manifest, written before any batch: frozen tasks `fix-window-count-r1`,
  `fix-slug-case-r1`, `fix-config-precedence-r1`, `fix-fahrenheit-offset-r1` at offsets 0, 5,
  10 and 15 s (development tasks `fix-mean-empty-r1`, `fix-median-even-r1`); otherwise the
  pilot's design unchanged: vLLM `Qwen/Qwen3-1.7B@70d244cc86cc` (`max_num_seqs` 2), candidates
  `inference-1` and `tests-1`, conditions clean then contended (`prefill-flood-openai-chat-v1`,
  concurrency 2, 2,048 prompt tokens), 10 pairs and 1 warm-up per condition, run timeout 450 s,
  seed 2559796868923549909. A first manifest file failed validation (no `development_tasks`)
  and was deleted before any batch; nothing ran from it. All 82 slots completed (21:52–22:50
  UTC), every comparison was `sufficient` (10 of 10 pairs), and the baseline was restored and
  read back at the end (policy version 89). Median batch time over 10 pairs:

  | Condition | Baseline | `inference-1` | `tests-1` |
  |---|---|---|---|
  | clean | 17.0 s | 17.0 s | 17.0 s |
  | contended | 31.9 s | 82.0 s | 31.6 s |

  - `inference-1` fails under contention: −157% improvement [−236%, −154%], throughput 0.32
    of baseline, p95 ratio 5.28. The flood reaches vLLM without admission, so a limit on the
    agent's own requests only queues them behind it, as in the pilot. Clean guardrails pass.
  - `tests-1`: improvement +0.7% [−14.6%, +23.6%] (below 10%, interval includes zero), p95
    ratio 1.17 under contention (fail), throughput 1.11. Clean guardrails pass.
  - Admission overhead `inconclusive` (v2 run 2 above); instrumentation overhead
    `within_budget` (the clean 2026-11-24 A07 GPU vLLM verdict, re-judged under `0981612d`).
  - Task outcomes: `fix-window-count-r1` failed its acceptance tests in every batch, baseline
    included, and `fix-config-precedence-r1` passed in 5 of 20 contended baseline batches and
    no clean batch. Its contended candidate failures count as new failures (4 for
    `inference-1`, 1 for `tests-1`), failing quality and failures for both, and its spread
    fails `inference-1`'s contended baseline stability (largest CV 0.352). The two other
    tasks passed in every batch. Neither candidate was faster, so the result does not depend
    on these tasks; a later evaluation should freeze tasks the model passes reliably.

  Overhead verdicts admitted under the contract's deviation rule (OS display processes and
  the operator's VS Code only): admission v2 run 2. Corrected 2026-12-01 (#115): this entry
  first also listed the A07 GPU vLLM verdict, but its 2026-11-24 attempts also go past the
  protocol's attempt limit, a second deviation, so the rule does not admit it; the O06 result
  (no promotion) does not change. The
  evaluation itself had the same processes on the NVIDIA adapter (Windows per-process GPU
  Engine counters; before the run `dwm` 2.52%, VS Code 1.94%, System 0.15%, Explorer 0.02%;
  after it `dwm` 0.50%, VS Code 0.32%), with one deviation: Phone Link restarted itself 4 times
  and a watcher stopped it within a second each time. Under the rule that would bar a
  promotion; none was possible. Evidence (manifest, schedule, 82 batch records, run evidence,
  runner log, comparison and gates) is not in the repository; SHA-256:
  - `manifest.json`: `5bd2bf47ed0219ee916865b67a51fc62e29673ca975491e48af0c0ad82c46b88`
    (canonical `67cde32fe5312f4044e4e2e845d82d73e8f35f7e9fc1f34ed3bafe72478befc1`)
  - `schedule.json`: `853c2c86a79af210e5c570ebd34157d678d14cd343012452e121d5d9d4ed1475`
  - `runner-log.jsonl`: `326ec2b1718fd3739eeea2f330ae8bb727eb067df99d48a0bb7770117e384c0b`
  - `comparison.json`: `6394ad90897576df7e11df277abbfe6fcb72cf03bd491320724cae02d2576acc`
    (canonical `610a5898f4f3c46461bb13f190b5844e2f88da906fd9860b69abe322f3c1071f`)
  - `gates.json`: `383c0be3a4710562d057687e9a16860de31b0190018b9566c93b34aa674936d0`
- [ ] O07 — Rohit, stretch: shadow-first bounded adaptive rules after O06; accepted gates
  and operator opt-in required for actuation.
- [ ] X01 includes evaluated manual controls and honest pass/fail/inconclusive results after O06.
- [ ] X02 retains optimization contracts, manifests, runbooks and failed/inconclusive evidence.

**Exit test:** Compare preregistered fixed limits against baseline on compatible repeated
workloads; record completion time, throughput, tail latency, task quality, overhead and failures.
Prove cancellation/permit cleanup, missing-evidence handling and disable/restore. Keep numerical
gates proposed until O01 accepts them, preserve the existing CPU noise gate, and do not claim
improvement or enable adaptive control from an uncontrolled/inconclusive comparison.

### Deeper diagnosis and investigation planning — 2026-11-11

Planning only: [PR #67](https://github.com/all3n2601/AgentWatch/pull/67) adds the
[diagnosis milestones](implementation-plan.md#7-deeper-inference-and-gpu-diagnosis) and
[investigation workflow](implementation-plan.md#8-investigation-and-improvement-workflow).
All remain open; this entry records scope, not implementation or hardware verification.
Assign owners before implementation. Reuse the existing trace join, PR #65's baseline logic
after acceptance, and O04's paired evidence; coordinate GPU sessions with O06.

- [ ] G01 — Persist/expose backend-specific request phases; extend identity joins and record the shared-interface ADR.
- [ ] G02 — Extend matched-baseline and threshold logic with compatible request-phase comparisons.
- [ ] G03 — Explain likely causes with existing signals and evidence-gated new instrumentation.
- [ ] G04 — Confirm hypotheses using O04 paired evidence and bounded injectors on coordinated test capacity.
- [ ] G05 — Present selected-run diagnosis, alternatives, evidence quality and next experiments.
- [ ] G06 — Optional targeted GPU profiling after support and overhead verification.
- [ ] U01 — Expose comparison context and telemetry health.
- [ ] U02 — Guide investigation of additional run latency without double-counting parallel/nested steps.
- [ ] U03 — Suggest bounded experiments and verify repeated before/after results, including task success.
- [ ] U04 — Detect regressions automatically after the manual investigation workflow is accepted.
- [ ] U05 — Present measured capacity trade-offs from accepted sweep evidence.
- [ ] U06 — Investigate failures, retries, timeouts and cancellation with correlated attempts.
- [ ] U07 — Export shareable, redacted investigations with source lineage and reproduction settings.
- [ ] U08 — Extend the existing SDK for instrumentation beyond the fixed agent workload.

Acceptance gates and dependencies are in the implementation plan. Add dated test and real
artifact references here as milestones are verified; keep failed/inconclusive work open.

### Core acceptance targets

These are project targets, not achievements inferred from the current demo.

- [ ] All three resource classes work on the chosen workload.
  2026-10-24 (A04): CPU and GPU samples and per-call inference and retrieval timing are
  recorded for the fixed agent tasks on one laptop. Retrieval has no sampled resource, and no
  contention has been attributed yet (A05, rule attribution).
- [ ] Clean evaluation steps are classified none at least 95% of the time on a declared test set.
- [ ] Learned attribution improves the chosen mixed-contention metric over a strong rule baseline;
  the original plan targets roughly 10 percentage points, subject to honest measured results.
- [ ] Attribution is visible within approximately 15 seconds of step completion under declared load.
- [ ] Instrumentation overhead meets a numerical budget chosen before final evaluation.
- [ ] Confidence is calibrated on held-out evidence and uncertainty is visible.
- [ ] An independent reviewer can choose a resource to contend and inspect the resulting diagnosis.
- [ ] Results, dataset/model versions, deployment instructions, and backup demonstrations are reproducible.

## Decisions to settle during the remaining work

C01 proposal (2026-10-11): [shared live contracts](shared-event-contracts.md) documents
StepEvent, ResourceSample, FeatureRow and Prediction, including identity, clocks, unavailable
readings, retries, failure/cancellation and abstention. This is a specification for team review,
not implemented live ingestion. All three teams' acceptance, API/SDK implementation and lifecycle
verification remain open; no milestone or verification checkbox is completed by this proposal.

- [ ] Define the duration/clock contract and what the UI may call queue, execution, or estimated work.
- [ ] Define which infrastructure telemetry can support a resource attribution versus contextual evidence.
- [ ] Choose the live transport and resource identity scheme.
- [ ] Decide the minimum role of Grafana/Prometheus alongside the custom dashboard.
- [ ] Set the primary evaluation metric, overhead budget, abstention criteria, and promotion gates.
  Proposed in `eval-contract-v1` (2026-10-09): [the evaluation contract](evaluation-contract.md)
  and `pipelines/model/evaluation-contract.toml`. Open until reviewed by the dataset and
  promotion-check owners. 2026-11-05: `eval-contract-v2` (`9b55506c`) accepted by Rohit, told to
  the owner directly; his approval of the D03 PR is the written confirmation. Its thresholds are
  unchanged and still marked proposed, and the `mixed` scoring rule is not encoded (M02).
- [ ] Confirm cloud budget and hardware access before adding deployment obligations.

## Commands and supporting evidence

```sh
# Local infrastructure and services, in separate terminals where needed
make infra-up
make dev-worker
make dev-web

# Import existing evidence or record a new run
make import-runs
make record-coding
make record-cpu

# Existing automated checks with PostgreSQL integration enabled
AGENTWATCH_TEST_DATABASE_URL=postgresql://agentwatch:agentwatch_dev@localhost:5432/agentwatch uv run pytest
pnpm --filter @agentwatch/web test
pnpm --filter @agentwatch/web lint
pnpm --filter @agentwatch/web typecheck
pnpm --filter @agentwatch/web build
uv run ruff check .
```

The database test connection above is the local development default. Each integration test uses its
own temporary schema. Without `AGENTWATCH_TEST_DATABASE_URL`, those database tests are skipped;
a passing reduced suite must not be reported as a complete database verification.

Implementation and test evidence lives in [the worker service](../services/worker/src/agentwatch_worker/),
[Python tests](../services/worker/tests/), [the test-tool runtime](../services/sandbox/),
[the web app](../apps/web/), and [web contract tests](../apps/web/tests/).
Setup details are in [the CPU demo guide](cpu-demo.md), [ingestion guide](ingestion-api.md),
and [database guide](../db/README.md).

## Keeping this checklist current

Mark implementation complete when its behavior exists and its stated exit test has evidence.
Keep remaining testing items open until they have been exercised. Record dates and artifact/test
references for new verification; distinguish manual checks from automation. Update this snapshot
when milestones change rather than converting all items into one overall progress percentage.

### D03 acceptance and evaluation merge conditions (2026-11-10)

PR #59 must not merge until Rohit (M02/promotion-check owner) supplies written
confirmation of `eval-contract-v2` and the final revision has the required two
non-author approvals. The owner's report of verbal acceptance is not that record.
The frozen contract's `status = "accepted"` and hash `9b55506c` are preserved to
avoid silently changing published split identities; this metadata does not prove
that the written merge condition has been satisfied. That condition remains open.

The test split crosses feature definitions: 350 CPU/coding rows use `steps-v1.2`,
while replay rows use `step-features-v1`. Model and rule evaluation now refuse a
combined population with differing feature versions (including present versus
missing identity), even after M02 defines mixed-label scoring. A future versioned
split/report design must evaluate compatible populations separately. Model and
serving metadata retain the full label-version set beside the legacy singular field.

### D03 review fixes — 2026-11-10

- [x] Reject all replay experiments sharing run UUIDs across source folders; curation
  rejects overlapping stored replay UUIDs before publishing, with serialized publication.
  Regression evidence: renamed copies, edited manifests, independent surviving experiments,
  and concurrent-publication refusal in `test_replay_rows.py` / `test_replay_store.py`.
- [x] Refuse combined model/rule evaluation across feature definitions; retain every
  label and feature version in model, serving and tracking metadata. Regression evidence:
  `test_rule_baseline.py` and `test_train_candidates.py`.
- [x] Current release references identify `steps-v1.3+aafae73eb211` and
  `split-v2+febe942a2b59`; format 2 predecessor history remains immutable.
- [x] Ruff and diff checks passed. Full Python suite with dedicated PostgreSQL and
  Docker enabled: 2,205 passed, no skips. Final affected data/model/contract suite:
  1,225 passed. DVC-aware integrity: 50 runs, 54 experiments, three releases,
  three build reports, three gate attempts and three splits verified.
- [ ] Fresh PR CI and two non-author approvals, including Rohit's written contract
  confirmation, remain required before merge. Non-blocking fingerprint/journal/legacy
  gate-fixture follow-ups are recorded in the data card, not marked implemented.

### Dashboard information architecture — 2026-11-10

- [x] Web app reorganized per `docs/ui-redesign-plan.md` (web only, no API or schema change):
  Investigate / Trust / Operate sidebar, one Runs list over live and saved runs, one Run page
  (`/runs/UUID`) with Diagnosis plus the existing live and saved-run views as tabs, Experiments
  and Data quality pages, redirects for the retired Trace, Agents, Resources and Dataset routes.
  Regression evidence: `apps/web/tests/unified-runs.test.ts` (state groups, filters, ordering,
  live diagnosis never names an attribution, experiment grouping and ratios); the 27 live-view
  Playwright tests still pass.
- [ ] Backend gaps from section 5 of the plan remain open: stored `source_run_id`, a unified run
  read model with counts, measurement-state fields, per-step attribution endpoint, experiments in
  the database. Not verified: dark mode and 768 px layouts of the new pages, keyboard operation
  of the Run page tabs.

### Optional AI summaries — 2026-11-10

- [x] Overview and the run Diagnosis tab can show a model-written summary through any
  OpenAI-compatible endpoint (`AGENTWATCH_INSIGHTS_*`, off by default). Facts are rebuilt on the
  server from computed aggregates; replies are accepted only for points that cite known facts and
  repeat only figures those facts contain. Regression evidence: `apps/web/tests/insights.test.ts`
  (fact content, live steps never called attributed, grounding keeps and drops the right points,
  config validation, request shape, no key or endpoint body in errors). Tested against stub
  transports only.
- [ ] Not verified against a real 9router or model, and the model's wording quality is unmeasured.
  The summary can still be unhelpful even when every figure is grounded.

### Glass design system base — 2026-11-11

- [x] Tokens, glass surface utilities, primitives, data widgets and the workspace shell for the
  approved glass design (`docs/design-system.md`), reviewed at `/design-system` (development
  only, illustrative values). Regression evidence: `apps/web/tests/design-system.test.ts`
  (missing versus measured zero, estimate marking, unit precision, status and slowdown tones,
  segment validation, donut arcs, scene manifest bounds).
- [x] Overview campus scene generated in Blender by `apps/web/scenes/overview_campus.py`, light
  and dark renders with projected label anchors. Decorative only: it encodes no telemetry.
- [x] Overview moved to the glass shell at `/` (`/overview` redirects): one agent model's runs in
  the newest release, from `lib/model-overview.ts`, with failed runs in the assistant rail.
  Regression evidence: `apps/web/tests/model-overview.test.ts` (default and requested model,
  unrecorded outcomes kept apart, call-type and label counts, slowdown over the own clean median,
  import-map links) and `tests/dataset.test.ts` (per-run call-type counts). Checked in a browser
  at 390, 768 and 1440 px, light and dark.
- [x] The Overview campus is a real-time three.js scene (GLB exported from Blender) with status
  halos, traffic and stage cards computed from the release by `lib/campus-status.ts`, a pause
  control, reduced-motion and off-screen pausing, and a static fallback for missing WebGL or a
  failed GLB load. Regression evidence: `apps/web/tests/campus-status.test.ts` (tone thresholds,
  per-stage shares, unrecorded outcomes, bead spreading) and per-call-type excess counts in
  `tests/dataset.test.ts`. Checked in a browser (2026-11-11): 1440 px light and dark, 768 and
  390 px, orbit, label tracking, stage cards, reduced motion, GLB 404 fallback. Not measured:
  frame rate and GPU cost on low-end devices.
- [x] Overview investigation assistant: a chat over the dataset release and the ingestion
  database's live and saved runs through the configured OpenAI-compatible endpoint, with four
  read-only, schema-checked tools, bounded tool rounds, figure grounding and cited run links
  (`docs/dashboard.md`). Regression evidence: `apps/web/tests/assistant.test.ts` (refused tool
  calls, failed-run search with an unreachable store, prefix lookup and import labelling,
  grounding, the tool loop, the no-tools fallback, the round limit, safe endpoint errors). Checked
  end to end on 2026-11-11 against the configured 9router gateway (`cc/claude-sonnet-5-5`): failed
  runs, stage excess wait, condition slowdown and a run's slowest steps answered from real data
  with nothing removed. Not evaluated: answer accuracy over a fixed question set.
- [x] Routing: one App Router segment per page instead of the `[section]` catch-all, links
  built from `lib/routes.ts` with `typedRoutes` (checked by `pnpm typecheck` via `next typegen`),
  legacy redirects in `next.config.ts`, per-route titles, branded 404 and error pages, and the
  header search wired to `/runs?q=`. Regression evidence: `apps/web/tests/routes.test.ts`.
  Checked 2026-11-11 by crawling every linked page from `/` (all 200, no console errors) and
  requesting each legacy, unknown and invalid-run URL.
- [x] Overview campus no longer rotates (orbit controls removed). Clicking a stage zooms to it and
  opens an animated component model (GPU card, CPU board, database, router, output store) built
  in Blender by `apps/web/scenes/component_models.py`, tinted by the stage's measured status.
  Regression evidence: `apps/web/tests/design-system.test.ts` (each model's glow material and
  spinning parts). Checked 2026-11-11 in a browser: drag does not move the view, all five stages
  open and close (button, Escape, ground click), fans animate and stop when paused, reduced
  motion, dark mode, 390/768/1440 px with no horizontal overflow.
- [ ] The Overview has no **Summarize** button: the insight facts still describe the earlier
  command-center figures and need rebasing on the model overview first.
- [ ] The command-center panels dropped from the Overview (replay dot plot, slowest runs,
  per-task slowdown) have no other home yet.
- [x] Runs, Run detail, Experiments, Compare, Data quality and Settings rebuilt on the glass shell
  (2026-11-11), each in `apps/web/components/pages/<page>/` with logic in `lib/<page>-page*.ts`.
  Regression evidence: `tests/runs-page.test.ts`, `run-detail.test.ts`, `experiments-page.test.ts`,
  `compare-page.test.ts`, `quality-page.test.ts`, `settings-page.test.ts` (63 tests). Checked in a
  browser: every page 200 with no console errors, no horizontal overflow at 390 and 768 px. Compare
  no longer fills in a missing baseline with another run.
- [x] One persistent workspace layout (`app/(workspace)/layout.tsx`) with a fixed, labelled sidebar
  listing every page; Controls and Live moved onto it (their inner components are unchanged and
  still use the earlier styling). Every page fits one screen at ≥ 1280×760 with tabs
  (`TabbedView`, `?view=`). Checked 2026-11-11 in a browser: page and main overflow 0 on all nine
  pages at 1440×900 and 1280×800, sidebar item positions identical on every page, no horizontal
  overflow at 390 px, arrow keys switch tabs, no console errors.
- [ ] Controls' inner components have no approved glass design yet.
- [x] Live runs and the Run page's Timeline, Resources and Evidence tabs redesigned on the glass
  system (2026-11-11): a shared `TimelineChart` (`lib/run-timeline.ts`) for saved worker spans
  and live wall-clock steps, CPU pressure with the clean and contended windows marked
  (`lib/run-samples.ts`; missing readings stay gaps), evidence files with acceptance checks, and
  Live runs as a run list beside Status / Timeline / Resources / Evidence tabs sharing one poll.
  `duration()` now picks its unit after rounding (no "1000 μs"). Regression evidence:
  `tests/run-timeline.test.ts`, `tests/dashboard-data.test.ts`, and the live browser tests
  (`apps/web/e2e/live-*.spec.ts`, 27 pass, updated to open the tab that holds each view; a
  failed step's reason is shown on the Status tab without selecting it). Checked in a browser: page
  overflow 0 on every new tab at 1280×800 and 1440×900, no horizontal overflow at 390 px, no
  console errors from the new views.
- [ ] `components/dashboard.tsx` (the earlier layout) is no longer rendered by any route and can be
  removed once nothing else needs its helpers. Removed 2026-11-11 with its `matchingWorkload`
  helper on branch `feature/optimization-controls-compare` (O05; not yet reviewed or merged).
  `components/command-center.tsx`, `dataset-views.tsx`, `experiments-view.tsx` and
  `run-page.tsx` were imported only by it and now have no importers; they are left for their
  owner to remove.
- [x] Display density, sidebar and refresh preferences apply to every workspace page
  (`components/shell/workspace-preferences.tsx`, `nav-rail.tsx`).

### Command-center Overview — 2026-11-10

- [x] Overview rebuilt as small tiles and panels around time lost against each experiment's own
  clean replays, with a dot plot of all replay runs. Finding behind it: in the dataset's replay
  runs, inference and mixed contention raise total time several-fold while median queue delay
  stays near 0.02 s, so queue delay does not show the slowdown. Regression evidence:
  `apps/web/tests/overview-model.test.ts` (own-baseline ratios, worst-run ordering, dots, task
  ratios, optional import map).
- [ ] The Run page's Diagnosis tab still ranks steps by queue delay and should show time lost
  against a baseline where one exists. Live runs outside an experiment have no baseline, and only
  the untracked import map links dataset runs to live runs until a stored source run ID exists.

### Enterprise identity and tenant isolation in the worker — 2026-12-02

Branch `feature/enterprise-identity-worker` (not yet reviewed or merged). Design:
[enterprise accounts](superpowers/specs/2026-12-02-enterprise-accounts-design.md); decision and
known limits: [ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md); HTTP behaviour:
[ingestion API](ingestion-api.md#authentication-and-tenancy). Current behaviour, worker side only.

- [x] Migration `0007_enterprise_identity.sql`: enterprises, users, invites, sessions, API keys,
  audit events, nullable `enterprise_id` on `live_runs` and `runs`, `request_id` unique per
  enterprise, live record and change ids unique per run. Existing rows stay unassigned and no
  history is rewritten. Verified by `test_identity_migration.py` (4 tests, upgrade from a `0006`
  schema holding runs, a live record and a live run change; since 2026-12-02 the seeded record and
  change are checked to survive under the `(run_id, record_id)` and `(run_id, change_id)` primary
  keys) against `AGENTWATCH_TEST_DATABASE_URL`, in isolated schemas.
- [x] Argon2id passwords, hashed random session, invite and SDK-key tokens, login rate limit and
  bounded hashing concurrency, audit events, suspension and revocation on the next request, and
  `make create-admin`. Verified by `test_credentials.py`, `test_identity_store.py` (39),
  `test_identity_sessions.py` (34), `test_identity_api.py` (64), `test_identity_cli.py` (16),
  `test_auth.py` (76).
- [x] 2026-12-02 final-review fixes. A failed sign-in whose typed value is not a valid email
  (`validate_email`) is audited (and rate limited) as `hash:` plus 16 hex characters of its
  SHA-256, never as the typed text (a password that passes the email check is still stored); `revoke_key` filters by enterprise in its `WHERE`, so a member never waits on another
  enterprise's key row lock; a service token that is not valid UTF-8 stops startup. Verified by
  `test_identity_sessions.py` and `test_auth.py`.
- [x] 2026-12-02: the auth settings are parsed before migrating, so a malformed
  `AGENTWATCH_AUTH_MODE`, `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES` or service token leaves the
  schema untouched; `open` mode logs a warning at every startup and refuses to start when any
  enterprise exists unless `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES=1`. Verified by
  `test_worker_startup.py` (8, each against an empty isolated schema).
- [x] 2026-12-02: `GET /v1/live/runs/{id}/policy` returns `operator`, `reason` and `request_id` as
  `null` to members and SDK keys and in full to platform principals (route description in
  `api/openapi/live.json` regenerated). Verified by `test_tenancy_other_routes.py`
  (`test_run_policy_withholds_platform_operator_detail_from_enterprises`).
- [x] Tenant scope in the store queries for live runs, records, state changes, policy links and
  attributions; legacy `/v1/runs*`, policy writes and the model status route are platform-only;
  body caps (live and policy 1 MiB, identity 16 KiB, legacy 16 MiB, 10 s) with 408. Verified by
  `test_live_limits.py` (the 408 timeout, `/v1/live` only),
  `test_tenancy_live.py` (28) and `test_tenancy_other_routes.py` (23), including the cross-tenant
  404s, a chunked oversize legacy body without `Content-Length` rejected `413` (added
  2026-12-02) and a route-inventory test that fails on an unclassified route.
- [x] `api/openapi/identity.json` generated by `export_live_contracts.py`; 401/403 (and
  400/408/413/429 where they apply) documented on the guarded routes in the live, policy,
  attribution and identity documents; the committed documents are compared with the routers by
  `test_live_contracts.py`, `test_policy_contracts.py` and `test_attribution_api.py`. No
  generated TypeScript changed (wire schemas are unchanged).
- [x] Local checks run 2026-12-02 on the final commits: `uv run ruff check .` clean; `ruff format
  --check` clean on every Python file the branch touches (`tests/test_health.py` already fails
  format on `origin/main` and is untouched); full `uv run pytest` with a dedicated PostgreSQL
  test database: 4374 passed, 32 skipped, 0 failed (28 container-isolation tests need
  `AGENTWATCH_TEST_DOCKER=1` and the sandbox image; 4 held-out tests need DVC data), 748 of those
  in `services/worker/tests`; `docker compose -f deploy/compose/compose.yaml config --quiet`
  and the GPU/`llm` variant pass. A manual run against a throwaway database with
  `AGENTWATCH_AUTH_MODE=required` over real HTTP (login, enterprise, invite, accept, SDK key,
  run registration, a second enterprise's `404` and empty list, `401` without a credential,
  suspension `403`) matched the tests; the transcript is in the PR description. Re-run after
  the final-review fixes (2026-12-02): `services/worker/tests` 774 passed, 0 skipped;
  `services/agent/tests/test_live_integration.py` 5 passed; `ruff check .`, `ruff format --check`
  on touched files, `git diff --check` and the Compose config clean. The full repository
  `pytest` was not re-run after these fixes.
- [x] `requirements.txt` re-exported (`make requirements`) for `argon2-cffi`, which CI checks.
  The agent's live integration tests first ran their worker in `open` mode because the agent sent
  no credential; since PR 3 task 1 they run it in `required` mode with the service token as
  `AGENTWATCH_API_KEY`.
- [ ] Not run locally, so unverified here: `pnpm lint/typecheck/test/build` and Playwright, the Go
  checks, the pipelines versioning/orchestration/validation suites, `make sandbox-image` with
  `AGENTWATCH_TEST_DOCKER=1`; the required `javascript`, `python`, `go` and `infrastructure` CI
  checks must pass on the PR. None of these areas changed except `requirements.txt`,
  `.env.example`, the `dev-worker` line and the `measure-attribution-latency` help text of the
  `Makefile`, and the up-front `401` probe in `deploy/diagnostics/gpu-sampled-llm-run.sh`
  (exercised by hand against a `required` and an `open` worker on 2026-12-02).
- [x] Worker support for the admin pages (2026-12-02, branch `feature/enterprise-web-admin`):
  `GET /v1/admin/enterprises/{id}/keys`, admin-issued single-use password reset
  (`POST /v1/admin/users/{id}/password-reset`, public `POST /v1/auth/reset-password`, migration
  `0008`), tested in `services/worker/tests/test_identity_reset.py` and
  `test_identity_admin_keys.py` (including the 0007 to 0008 upgrade over existing invites);
  full `services/worker/tests` 804 passed against a dedicated PostgreSQL test database, `ruff
  check .` clean. Open: an operator CLI to reset the last platform admin, and the web pages
  that call these routes.
- [x] Web sign-in, accept-invite and admin pages, the role-aware shell and the key manager (PR 2,
  2026-12-02, branch `feature/enterprise-web-admin`, not yet reviewed or merged); see "Web sign-in
  and the admin dashboard" below for what was verified and what was not.
- [x] Python SDK API key and `model` label (PR 3 task 1, 2026-12-02, branch
  `feature/enterprise-sdk-download`, not yet reviewed or merged): `LiveClient(api_key=...)` or
  `AGENTWATCH_API_KEY` sends `Authorization: Bearer`, rejects a key with whitespace or
  non-ASCII characters at construction, never forwards it across a redirect or prints it, and
  raises `AgentWatchAuthError` (an `HTTPError`, so the agent's retry logic is unchanged) on `401`
  or `403`; `RunCreate.model` (optional, omitted when unset, a changed value is a `409`); the
  agent runner sends its model name, the attribution-latency client sends the bearer, and
  `packages/sdk-python/examples/record_run.py` plus its README are run against a real
  `required`-mode worker. Verified by `services/worker/tests/test_sdk_client.py` (37, including a
  real worker, an enterprise key, a revoked key, the shipped example and the redirect diagnostic:
  a `401` after a redirect says the key was not forwarded and names the final address), the `model` cases in
  `test_live_api.py` and `test_live_contracts.py` (contracts regenerated), and the agent's
  `test_delivery.py`, `test_runner.py` and `test_live_integration.py` (now against a `required`
  worker with the service token as `AGENTWATCH_API_KEY`); `services/worker` and
  `pipelines/data` 2218 and `services/agent/tests` 1369 passed against the dedicated
  `agentwatch_test_web` PostgreSQL database in the final run (2026-12-02), `ruff check .` clean. `deploy/diagnostics/gpu-sampled-llm-run.sh` was exercised only against a stub `curl`,
  not a GPU host. Still open: the run
  publisher (`agentwatch_worker.publish`) and the dataset extractor's API source
  (`agentwatch_data.extract`, used by the pipeline DAG when `AGENTWATCH_DATASET_API_URL` is set)
  still send no credential and get `401` from a `required` worker (the extractor is part of the
  replay label fingerprint, so changing it needs a label-version decision; the Go CLI never calls
  the worker); the SDK does not require `https`; a worker that predates `model` answers
  `422` to the agent runner, so upgrade the worker first.
- [x] Reproducible SDK wheel and manifest (PR 3 task 2, 2026-12-02, branch
  `feature/enterprise-sdk-download`, not yet reviewed or merged): `make sdk-wheel`
  (`scripts/build_sdk_wheel.py`) builds `agentwatch_sdk-<version>-py3-none-any.whl` and
  `manifest.json` (`filename`, `version`, `sha256`, `size_bytes`, `requires_python`,
  `built_from_commit`) into the gitignored `dist/sdk/`; `SOURCE_DATE_EPOCH` defaults to the HEAD
  commit time; the wheel is built in a scratch directory and moved into place, manifest last.
  The version has one source (`agentwatch_sdk.__version__`, read by hatch) and the build backend
  is pinned (`hatchling==1.33.0`). The same commit, `SOURCE_DATE_EPOCH`, uv and hatchling give the
  same SHA-256; the manifest records the commit, not the toolchain, so the build prints the uv and
  hatchling versions. Verified by `services/worker/tests/test_sdk_wheel.py` (two builds in
  different directories give the same SHA-256, a different clock changes it, manifest equals the
  wheel's own metadata, the pin matches the wheel's `Generator`, wheel holds only the SDK package,
  a missing `uv` or clock fails with a message, and the wheel installs into a clean venv with
  its locked `pydantic` from uv's wheel cache and imports: `uv sync --frozen --offline
  --no-install-project`, `uv pip install --offline --no-deps`, `uv pip check`). That test needs
  the wheels `uv sync --frozen` caches, as CI's step does; it was run after a fresh-cache,
  fresh-venv `uv sync --all-packages --frozen`, but not in CI itself. Still open: reproducibility
  was checked on one machine and one platform (macOS arm64, uv 0.13.1), not across machines or
  CI; wheel signing and publication to a package index (the SHA-256 in the manifest is an
  integrity check against corruption on the server, not a signature).
- [x] SDK download in member Settings (PR 3 task 3, 2026-12-02, branch
  `feature/enterprise-sdk-download`, not yet reviewed or merged): the **SDK** tab shows the
  wheel's version, its own Python requirement, file name and size, the manifest's build label,
  the SHA-256 (copy button), a download button, the `pip` and `uv pip` install commands and the
  first-run steps with the text of `packages/sdk-python/examples/record_run.py`;
  `GET /api/sdk/wheel` (`guardedRoute("session")`, so members and platform admins; `401` JSON
  with no session, `403` suspended) reads the manifest and the wheel once, checks size and
  SHA-256, and returns those bytes, or `503` JSON (`not_built`, `unreadable`, `integrity`) with
  no wheel bytes; the file name is taken only from a manifest value matching the wheel pattern
  and is read from inside `AGENTWATCH_SDK_DIR` without following a symlink on POSIX (`O_NOFOLLOW`;
  where it is missing, such as Windows, the guard is not applied). Verified by
  `tests/sdk-wheel.test.ts` (20: valid, wrong-shape and traversal manifests, tamper, truncation,
  symlink, route status and headers, no query input), `tests/sdk-snippets.test.ts` (6, including
  the drift test against the example file), `tests/sdk-api-address.test.ts` (5: validation of the
  operator-set `AGENTWATCH_SDK_API_URL`, one warning that never repeats the value) and `tests/guard-coverage.test.ts`; `e2e/sdk.spec.ts`
  (6: download bytes equal the displayed SHA-256, copy buttons, tampered and not-built states,
  `401`, admin) and `e2e/auth-layout.spec.ts` (ready and damaged SDK tab at 390, 768, 1280 and
  200% zoom, no page-level horizontal scroll, no serious or critical axe finding), all against a
  tiny fake wheel in a temporary `AGENTWATCH_SDK_DIR` for the auth web server only. Real-wheel
  hand check, 2026-12-02: `make sdk-wheel`, a throwaway database (dropped afterwards), the worker
  in `required` mode, the production web build; an admin created two enterprises and invited a
  member to each; member A downloaded the wheel in the browser (SHA-256 equal to the one shown
  and to the manifest), installed it into a fresh venv (`uv pip install --offline`), and ran the
  shipped example with a new SDK key and `--model qwen3:1.7b`: the run appeared for member A, the
  admin unscoped and the admin filtered to enterprise A, not for member B (also with a forged
  `?enterprise=`, and `404` on its id), not under Beta Corp or Unassigned; the registration held
  `model`; a revoked key printed the `401` message that names `AGENTWATCH_API_KEY` and Settings >
  SDK keys and not the key. One run on one machine, not a repeatable test; the screenshots are
  not committed. Still open: no per-download audit event (the worker audit log has no such
  action); members are not shown the API address (the tab gives a placeholder), so an operator
  has to tell them; the platform admin's Settings has no SDK tab (the route works for admins);
  the wheel is only as trustworthy as the directory (no signature); the run publisher and dataset
  extractor still send no credential (an owner decision on the frozen replay label version);
  200% zoom and screen readers were not checked against the real stack. Final-review fixes
  (2026-12-02): an operator-set `AGENTWATCH_SDK_API_URL` replaces the placeholder in the tab's
  environment commands (otherwise `https://<worker-address-from-your-administrator>`), the
  not-built text names `make sdk-wheel`, the tab shows `sha256sum`, `shasum -a 256` and
  `Get-FileHash` commands, and a `401` after a redirect says the key was not forwarded.
  Final-run counts: `pnpm test` 542 passed, `pnpm test:e2e` 183 passed (`e2e/sdk.spec.ts` 6),
  `pnpm lint`, `typecheck` and `build` clean.
- [x] Enterprise Home on live runs (PR 4, 2026-12-02): `/` shows a member's own recorded runs
  grouped by the SDK's `model` label, with runs that sent none as "No model recorded"; a platform
  admin without a scope still sees the dataset Home and, with the selector or `?enterprise=<id>`
  (or `unassigned`), that scope's live Home. Counts come from the newest 50 runs; step figures
  from the newest 20 runs of the selected model, and the page states both. A figure a live run
  cannot supply (largest observed slowdown, task pass or fail, host telemetry or attribution
  readings that were not read or not recorded, the learned model unless promoted) reads
  "Unavailable" with its reason. Behaviour:
  [enterprise accounts](enterprise-accounts.md#enterprise-home).
  Verified: unit tests (`live-overview`, `live-overview-load`, `live-home-view`, `home-audience`);
  scripted-worker browser specs `e2e/home-live.spec.ts` (grouping, model switch, other
  enterprise absent, unavailable rows, a truncated attribution page, forged `?model=` and
  `?enterprise=`, empty state, list failure, admin scope), `e2e/web-auth-off.spec.ts` (an admin's
  `?enterprise=` with web auth off) and `e2e/auth-layout.spec.ts` (390, 768, 1280 and 200% zoom,
  axe serious or critical clean, no sideways scroll, targets of at least 44 px; this found and
  fixed two layout faults, a long model label overflowing the header and a keyboard-unreachable
  scrolling main column). Real stack (2026-12-02, a throwaway database, the worker in `required`
  mode, the production web build, the SDK wheel installed offline into a fresh venv): member A's
  Home grouped exactly its runs (two of `qwen3:1.7b`, one of `llama3:8b`, one with no model),
  queue and execution totals matched the run pages, enterprise B's run with the same label was
  absent and a forged `?enterprise=` changed nothing; a failed and a cancelled run counted apart;
  the admin saw the dataset Home's unavailable state without a scope (no dataset configured) and
  each enterprise's live Home through the selector. One run on one machine, not a repeatable
  test. Final-run counts before the final-review fixes: `pnpm test` 600 passed, `pnpm test:e2e`
  202 passed (`e2e/home-live.spec.ts` 9, the Home layout tests in `auth-layout.spec.ts` at four
  viewports), worker and `pipelines/data` pytest 2218 passed and `services/agent/tests` 1369
  passed against `agentwatch_test_web`, `ruff`, `pnpm lint`, `typecheck` and `build` clean.
  Final-review fixes (2026-12-02): a signed-in user runs one Home load at a time (another request
  shows "Your Home is still loading from another request. Reload in a few seconds." without a
  worker read), requests are compared by the group they resolve to rather than by `?model=` text,
  a settled successful load is reused for 5 seconds per user, scope and group
  (`AGENTWATCH_HOME_COOLDOWN_SECONDS`, 0 turns it off), the "no attributions" reason separates
  none recorded, recorded under an earlier configuration and a truncated first page, timing notes
  name only the cause that applies, and a truncated page's telemetry ratio is no longer worded as
  a lower bound. Unit tests cover each (`pnpm test` 615 passed after these fixes; the e2e
  suite, 202 passed, ran with the Home reuse set to 0 for the auth web server).
  Not verified: **CI has not run** the new `home-live` and Home layout e2e specs (local runs
  only); 360 and 1440 px and 200% zoom on the real stack; web auth `off` with `?enterprise=` on
  the real stack (scripted only); a truncated attribution page on the real stack (scripted
  only); behaviour under load (no load test was run, so no latency or connection count is
  claimed); screen readers and browsers other than Chromium.
  Still open: the sample is the newest 50 and 20 runs, not every run (exact counts need a
  worker aggregate such as `GET /v1/live/runs/summary` with an expression index; since
  2026-12-02 `GET /v1/live/runs/counts` gives all-time state totals per scope, not per model); no
  self-refresh; an uncached load makes up to 1 list + 20 snapshot + 20 attribution reads (41
  requests), each request opens its own database connections (the worker has no pool) and
  snapshot reads lock the run row; the per-user limit and the 5 s reuse are per web-server
  process (several instances multiply them) and there is no worker-side rate limit; a request
  that joins a running load or hits the reuse is served from reads made with the first
  request's session (same user id, within the 20 s read deadline plus the 5 s reuse); no pass or
  fail figure because live runs record no task result.
  2026-12-02, the 3D campus on the enterprise Home: the live Home now draws the dataset Home's
  campus scene, fed by `lib/live-campus-status.ts`; `lib/campus-status.ts` behaviour is unchanged
  (an optional `statusWord` field was added to `StageStatus`). Excess wait is intentionally
  unmeasured for live runs (no clean-replay baseline), so the model, retrieval and CPU-tool
  buildings show recorded call counts with no colour and read "Not judged" or "Unavailable"; the
  Complete building judges only the failed share of completed or failed runs (never "passed");
  the middle roads carry plain beads and the exit road flags failed runs. Every step-derived
  count (chip names, cards, gateway "Steps recorded") names the runs it covers ("across 5 of 20
  sampled runs", "Step figures from: 5 of the newest 20 runs of <model>") and reads "at least"
  when some sampled run's steps were not read or steps wait for a revision.
  Shared interfaces changed by this (see `docs/enterprise-accounts.md`): `CampusLiveScene` takes
  a required `caption` instead of `releaseName` plus optional `legendItems` and `legendClassName`
  (the only other caller, `components/model-overview.tsx`, passes the same text as before);
  `StageStatus.statusWord`; `KeyValueList` values may wrap; the scene's stage chips and its
  pause and back buttons gained a 44 px invisible hit area (classes only); the 44 px gate in
  `auth-layout.spec.ts` also accepts a 44 px `::after` and now fails when page title or legend
  text runs under a stage chip.
  Verified by automated checks: `tests/live-campus-status.test.ts` (wording, null tones,
  unavailable steps, covered < sampled, covered = sampled, no run read, state counts, shares, no
  NaN or Infinity), `pnpm test` 636 passed, `pnpm lint`, `pnpm typecheck` and `pnpm build` clean,
  full `pnpm test:e2e` 204 passed (including the known expected failure in `keyboard.spec.ts`),
  with `home-live.spec.ts` (scene status text, coverage in chip names, legend, caption, no scene
  when the list is down, admin scope) and the Home layout spec at 390, 768, 1280 and 200% zoom
  (no sideways scroll, axe, 44 px, no title or legend over a chip, including a 128-character
  model label).
  Checked by eye on the final layout (Chromium, real stack, member `member@acme-labs.test`,
  2026-12-02): 1280x800 with WebGL (also with a 128-character model label, and a model card
  opened), 768 wide and 390 wide full-page with WebGL, and 1280x800 with WebGL disabled (static
  picture with the same chips, legend and caption). The admin view and 640 px (200% zoom) were
  checked only by spec and by scroll-width, not by eye, on the final layout. No browser test
  renders the dataset Home's ready-state scene (no dataset is configured on the dev stack or in
  CI), so the dataset defaults (`DATASET_LEGEND_ITEMS`, the caption text, `statusWord` absent)
  are verified by code reading and unit tests only.
  Not verified: a real screen reader, 360 and 1440 px, browsers other than Chromium, WebGL on a
  low-end GPU. Open: the static fallback picture and the 3D buildings carry green accent
  panels that are art, not status. Closed: the "Agent gateway" chip is cut at the left edge at
  390 px on the dataset Home as well (same anchor, centring and `overflow-x-clip` in the shared
  scene; the live Home adds nothing to it). Not done: beads still move on roads whose stage has
  0 recorded calls.
  2026-12-02, Home review fixes (branch `fix/enterprise-home-labels-and-window`): model labels
  are shown exactly as the SDK recorded them (the dataset's `modelDisplayName` is no longer
  applied, so `review-model:1b` stays `review-model:1b` and `qwen3:1.7b` and `Qwen3:1.7B` stay
  apart); under the title the Home states the listed window with its UTC dates ("Newest 50 runs ·
  Nov 26, 2026, 22:38–22:48 UTC"), an all-time line from the new worker route
  `GET /v1/live/runs/counts` (one aggregate statement in the list's exact scope: member's own
  enterprise, admin's chosen enterprise or Unassigned; "Unavailable" with the reason when it cannot
  be read, never zero) and the step-figure sample; the Run states donut repeats its window; the
  duplicate Run states callout and the Unavailable cards for the slowdown, the learned model and
  task pass or fail are one "Not measured for live runs" line with a "Why" disclosure; the scope
  lines are in normal flow above the scene, and the legend and one-sentence caption are 14 px.
  Shared interfaces: the new route and `RunStateCounts` (Python SDK model and
  `LiveClient.run_state_counts`, regenerated `api/openapi/live.json` and
  `packages/sdk-typescript/src/live.ts`), `CampusLiveScene`'s optional `interactiveCaption` and
  `legendSize` (the dataset Overview keeps its defaults), and the Home loader's required
  `runCounts` dependency. Verified: `services/worker/tests/test_live_counts.py` (7, PostgreSQL
  isolated schemas: every state, more runs than one page, empty scope, member and key pinning,
  platform filters, refused filters and credentials, route order) and the SDK counts test;
  `tests/live-run-counts.test.ts`, `live-overview` (label regression), `live-home-view`,
  `live-overview-load` (counts read once per load and shared, failure unavailable and not
  reused) and `live-campus-status`; `pnpm test` 645 passed with 3 failures that also fail at the
  branch's base on this Windows machine (`sdk-snippets`, `sdk-wheel`); `pnpm lint`,
  `pnpm typecheck` and `pnpm build` clean; e2e `home-live.spec.ts` 12 passed, and
  `web-auth-off.spec.ts` and `auth-layout.spec.ts` passed in the same run (41 tests, the 2
  `home-live` failures there fixed in the spec and rerun); `uv run ruff check .` clean;
  `services/worker/tests` 896 passed, 13 failed, all in `test_gpu_probe_script.py` (a shell probe
  run on Windows; untouched here). Checked by eye in Chromium against a copy of the review
  database: admin Unassigned (newest 50 from Nov 26; all time 5,928 runs, 5,750 completed, 177
  failed, 1 cancelled, matching SQL on `live_runs`), admin Review Co and member, at 1366x800 and
  390 px, plus 1280x800 and 1920x1080 for Unassigned; no sideways scroll. Not verified: CI; the
  full root `uv run pytest` (on Windows `services/agent`, `tests/contract` and
  `packages/attribution` fail to import or abort for platform reasons); the count's cost on a
  large history (no index covers state, so it scans the scope's rows within the 5 s statement
  timeout); 768 px and 200% zoom by eye (spec only); the scene is shorter in the one-screen
  layout because the title block no longer floats over it.
  2026-12-06, SDK `whoami` (branch `feature/sdk-whoami`): new worker route
  `GET /v1/live/whoami`, which reports the identity the worker resolves for the presented
  credential: `kind` (`sdk_key`, `member`, `platform_admin` or `platform_service`), the
  enterprise (id, name, status) and, for an SDK key, the key's id, name and visible prefix; never
  the token or its hash, and the response is `Cache-Control: no-store`. A revoked or unknown key is
  401 and a suspended enterprise's key is 403, as on every live route; only a request without a
  credential in open mode is `platform_service`. Shared interfaces: the models `WhoAmI`,
  `WhoAmIEnterprise` and `WhoAmIKey` (Python SDK), `LiveClient.whoami`, regenerated
  `api/openapi/live.json` and `packages/sdk-typescript/src/live.ts`, and the SDK example
  (`record_run.py`) that prints it. Verified: `services/worker/tests/test_whoami.py` (13, PostgreSQL
  isolated schemas: key, second enterprise, member, platform admin, service token, revoked 401,
  suspended 403, missing credential 401, open mode, unknown key in open mode, no secret material,
  and a key or member whose record vanishes between authentication and lookup is 401),
  `test_live_contracts.py` and `test_live_audit.py`, and the whoami and example tests in
  `services/worker/tests/test_sdk_client.py`. Not verified: the e2e `sdk.spec.ts`; the route
  against a live Cloud Run deployment; CI.
- [ ] Assigning existing unassigned runs to an enterprise with an audit event.
- [ ] Opaque per-scope cursors. Global `sequence` values still let one enterprise infer the
  other enterprises' aggregate registration and telemetry volume, so the spec anti-goal on
  counting is not fully met (ADR 0016, gap 1).
- [ ] Open limits recorded in ADR 0016: learned-model readings stay visible to a run's own
  enterprise (a refinement of the spec); a suspended enterprise's member cannot log out;
  hashing limits are per process; platform principals may ingest into any enterprise's run;
  `audit_events` is append-only by convention only; `/docs` and `/openapi.json` are public and
  malformed JSON can get `422` before `401`; after accepting an invite on an email under a
  sign-in lockout the new user cannot sign in until the 15-minute window passes; migration
  `0007` cannot be rolled back in place once enterprises share ids, and rolling the application
  back removes all authentication and tenant scoping, so recovery is a backup restore (an
  application-only rollback only on a private single-operator network before any enterprise data).
- [ ] Password recovery is admin-issued only (2026-12-02): the worker routes are done (see above)
  and the admin dashboard's "Reset password" and `/reset-password` page call them. Still open: an
  operator CLI to reset the last platform admin when no admin session is left; the web reset flow
  was not exercised against the real worker in the 2026-12-02 hand check (only the invite flow);
  it has the scripted-worker browser spec named above and unit tests of its actions.
- [ ] The per-email sign-in lockout (10 failures per 15 minutes, counted for unknown emails too)
  can be sustained indefinitely by anyone who can reach the worker, including against every
  platform admin. It blocks new sign-ins, so `/v1/admin/*` administration is blocked once
  existing admin sessions expire (12 h idle, 7 d absolute); live sessions keep access. Follow-up: per-source limiting (the
  web server forwards the client address as a trusted service principal) and/or an operator-side
  unlock command. The limiter is unchanged in this PR.
- [ ] No load or latency measurement of sign-in or of the added per-request principal lookup was
  made; the login limits are bounded by design and tested for correctness, not measured.
- [ ] Open gaps recorded 2026-12-02 from the final branch review (ADR 0016, gaps 12 to 18), not
  built here: unauthenticated `login.failed` rows can flood `audit_events` and bury admin events
  (follow-up: a separate prunable `login_attempts` table); invites cannot be listed or revoked
  and a `platform_admin` invite stays valid for 7 days (follow-up before the admin dashboard PR);
  SDK keys keep working after their creator is deactivated; the service token needs only 16
  characters and its attempts are not throttled (use 32+ random bytes); every authenticated
  request opens an extra PostgreSQL connection and `resolve_session` writes `last_seen_at` on
  each request, unmeasured; the same record or change UUID in two runs of one enterprise is now
  accepted (it was `409`); all enterprises share advisory locks 730502 and 730503 and there are no
  per-enterprise quotas.

### Account sessions, key revocation and password change — 2026-12-02

Branch `fix/enterprise-account-controls` (base `feature/enterprise-home-live-runs`; split on
2026-12-04 from `fix/enterprise-review-fixes`, PR #120, where it was first built as
`fix/account-sessions-and-keys`; not reviewed or merged). Operator steps: [enterprise accounts](enterprise-accounts.md#suspending-deactivating-and-revoking);
worker contract: [ingestion API](ingestion-api.md#authentication-and-tenancy); ADR 0016 gaps 10
and 14. No migration: keys already record `created_by`.

- [x] Deactivate can revoke the user's SDK keys: the Deactivate dialog's key option (unticked by
  default since 2026-12-04, see below) sends `revoke_keys: true`, and the worker revokes every active key whose
  `created_by` is that user in the deactivation's transaction, with one `key.revoked` event per
  key (`reason: creator_deactivated`). Keys created by other members and keys with no recorded
  creator are untouched; reactivating does not restore revoked keys. Verified by
  `services/worker/tests/test_identity_account_security.py` (revoked keys get `401` on
  `POST /v1/live/runs`, unticked keeps them `201`, other creators' keys keep working, rollback
  when the audit write fails leaves user, session and keys unchanged, `422` for `revoke_keys`
  with `active`), `apps/web/tests/admin-actions.test.ts` and `e2e/admin.spec.ts` "deactivating
  keeps the member's keys unless the admin ticks the counted option".
- [x] Sign out everywhere: the Reset dialog's "Sign out everywhere now" calls
  `POST /v1/admin/users/{user_id}/sessions/revoke`, which ends every live session of the user and
  audits `user.sessions_revoked`; the password and a pending reset link are unchanged. Verified by
  the same worker test file, `tests/admin-actions.test.ts`, `tests/identity-api.test.ts` and
  `e2e/admin.spec.ts` "the reset dialog signs a member out everywhere at once".
- [x] Change password in Settings > Account (`components/pages/settings/change-password-form.tsx`,
  `lib/account-actions*.ts`) calls `POST /v1/auth/change-password`: the current password is
  verified under the sign-in lock and failure count (a wrong one is `400` and a `login.failed` row
  with `via: change_password`, sharing the 10-per-15-minutes lockout), the caller's session stays,
  the others end, `password.changed` is audited. Verified by the worker test file (wrong current
  rejected and counted, lockout `429`, other sessions ended and current kept, body validation
  without echo, keys and service token refused), `tests/account-actions.test.ts` and
  `e2e/auth.spec.ts` "a member changes their password in Settings and their other browser is
  signed out".
- [x] Users table (`components/pages/admin/user-table.tsx`): Email column and an Actions column on
  the right; the reset button's accessible name is "Reset password for <email>" (WCAG 2.5.3).
- [x] Real-stack check, 2026-12-02: a copy of the review database (`agentwatch_wt_accounts`,
  dropped afterwards), the worker in `required` mode and `next dev` with web auth `required`,
  driven by a Playwright script (not committed), while the option was still ticked by default:
  ticked deactivation revoked the user's key (the
  ingestion endpoint then answered `401`), unticked kept it (`201`), sign out everywhere sent two
  open member browsers to sign-in, change password reported the wrong current password, kept the
  changing browser signed in and signed the other out, the old password then failed and the new
  one worked, audit rows present without passwords or keys, no page-level sideways scroll at 390
  and 768 px and at 200% zoom (Settings): 33 of 33 checks passed. One run on one machine.
- [ ] Not built or not verified: platform admins have no Account tab, so they cannot change their
  password from the web (the worker route accepts an admin session; deferred item X4); sign out
  everywhere does not block sign-in with the current password (deactivate for that); the new
  Deactivate option and Reset dialog buttons were not axe-scanned (the Account tab with the new
  form is, by `e2e/auth-layout.spec.ts` "member Settings fits" at 390, 768, 1280 px and 200%
  zoom); screen readers and browsers other than Chromium were not tried; the Playwright specs
  still need to pass in PR CI.
- [x] Checks on Windows, 2026-12-02: `pnpm lint`, `pnpm typecheck`, `pnpm build` clean; `pnpm test`
  648 tests, 645 pass, 3 fail in files this branch does not touch (`sdk-snippets` and `sdk-wheel`
  assume POSIX path separators and symlink rights); `playwright test e2e/admin.spec.ts
  e2e/auth.spec.ts e2e/auth-layout.spec.ts` 53 passed; `ruff check .` clean; `pytest
  services/worker/tests` with `AGENTWATCH_TEST_DATABASE_URL` set: 904 passed, none skipped, with
  `test_gpu_probe_script.py` (13 tests that run a POSIX shell script) deselected. The root
  `uv run pytest` cannot collect on Windows (`import resource` in the sandbox and agent
  packages); CI on Linux is the full Python run.
- [x] Real-stack smoke pass of the combined #120 branch, 2026-12-03, on a scratch copy of the
  review database, admin and member at 1366 and 390 px (before the 2026-12-04 changes below):
  member Settings change password ended 12 other sessions; admin Users columns, sign out
  everywhere, reset link, deactivate with and without key revocation (revoked key `401`, kept key
  `200`) and audit rows without secrets.
- [x] Decided 2026-12-03 (owner): a password change keeps a pending admin-issued reset link
  valid, as sign out everywhere does. Expiring it would stop a leaked link, but it would also let
  someone holding the current password void the link given to the real user, who then could
  not recover the account; an admin who suspects a leaked link deactivates the user instead.
  Reversed on 2026-12-05 after the review of #122 (see below).
- [x] Review of #120, 2026-12-04: the Deactivate dialog's key option is unticked every time the
  dialog opens and names how many active SDK keys the member created ("Also revoke the 3 SDK keys
  they created"), counted from the enterprise's key list read with the users
  (`loadEnterpriseUsersWith`, `lib/revoke-keys-choice.ts`). With none it is not offered and the
  dialog says no key is revoked; when the key list cannot be read the option is still offered and
  says the count could not be read. Tenancy and admin guards are unchanged (the worker still
  revokes only keys whose `created_by` is that user, inside the deactivation). Tests:
  `tests/admin-data.test.ts` (counts 3, 0 and unreadable, and the wording) and `e2e/admin.spec.ts`
  (unticked by default, ticking revokes, the no-key text without a checkbox, untouched keeps the
  key working).
- [x] Review of #120, 2026-12-04: web length checks count Unicode code points, as the worker's
  Python `len` and pydantic limits do (`lib/character-count.ts`): new password 12 to 256 in
  Change password and the invite and reset pages, enterprise name up to 80, invite email 3 to
  254 and key name up to 80. Before, a JavaScript `length` counted an emoji as 2, so the web
  refused a 130-emoji password the worker accepts and accepted a 6-emoji password the worker
  refuses as shorter than 12. Each check was compared with its worker limit; emoji cases in
  `tests/account-actions.test.ts`, `auth-actions.test.ts`, `admin-actions.test.ts` and
  `key-actions.test.ts`. The inputs' HTML `maxLength` still counts UTF-16 units, so the browser
  stops typing earlier for names or emails made of astral characters (stricter, never looser,
  than the worker).
- [x] `e2e/sdk.spec.ts`, 2026-12-04: the Copied button is matched by its exact name (from #121's
  `b360f69`), and the SDK hash is read inside its tab panel. On this branch alone
  `sdk.spec.ts:39` failed in 5 of 8 runs because a hidden streamed copy of the panel also
  matched the page-wide test id; after the change it passed in all 5 runs.
- [x] Checks on Windows, 2026-12-04, on this branch: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 651 of 654 (the 3 Windows-only `sdk-snippets` and `sdk-wheel`
  failures, also failing at the base); Playwright 206 of 207 (the Windows-only clipboard line
  ending in `sdk.spec.ts:68`, also failing at the base); `uv run ruff check .` clean; worker
  `pytest` 904 passed against PostgreSQL (`test_gpu_probe_script.py` deselected, Windows-only).
  The exported contracts match the committed ones apart from line endings.
- [x] CI fix, 2026-12-04: the `javascript` job of PR #122 timed out (30 s) in
  `auth-layout.spec.ts` "the enterprise Home fits in every state" in all four layout projects,
  the failure #120 fixed in `fe5f16a`: under software WebGL each audited Home load takes about
  2 s. The test is split into one test per Home state in the same way, with the base branch's
  assertions; `auth-layout.spec.ts` 40 of 40 passed locally. `fix/enterprise-home-and-search`
  has the same split, so a merge of both branches keeps that branch's version of the test.
- [x] CI fix, 2026-12-04: after the per-state split, the `javascript` job of PR #122 still
  timed out (30 s) in `auth-layout.spec.ts` "with coverage notes" and "with a long model
  label" at 200% zoom.
  The cause is the animated campus: under software WebGL it starves the page's main thread, so
  sign-up, link clicks, streamed sections and page evaluations all slow down (a click on Pause
  took 11 s at 200% zoom in a 4-CPU Linux Playwright 1.64.1 container). The Home layout tests and
  the Home tests in `home-live.spec.ts` and `web-auth-off.spec.ts` now load with reduced motion,
  which still draws the scene, only on demand; the layout tests then turn motion back on and
  pause it with a dispatched click, so the audits still check the pause control. Assertions are
  unchanged. The animated 3D campus test in `home-live.spec.ts` also timed out once (39.5 s) in
  that container, so it loads with reduced motion too. The forged-address test in
  `home-live.spec.ts` loaded Home seven times (16–23 s on CI), so each forged address is now its
  own test. In that container, on the final commit: `pnpm lint` and `pnpm typecheck` clean;
  `home-live.spec.ts` and `web-auth-off.spec.ts` with `--repeat-each=3` passed 60 of 60, the
  slowest 15.9 s (switching models, which took up to 27.2 s before the change); the Home
  layout tests with `--repeat-each=2` passed 48 of 48, 200% zoom at most 14.3 s (31.5 s
  and a timeout on CI before). `keyboard.spec.ts:94` is not flaky: it
  is the `test.fail()` known failure (F04 finding 3), which the list reporter marks with a cross
  and counts as passed.
- [x] Review of #122 (r7bb), 2026-12-05. Change password now expires the user's unused reset
  link in the same transaction: a user who changes a password they think is compromised no
  longer leaves an older link that could replace it (someone who changed the password without
  the user's knowledge is answered by the admin issuing a new link). `reset_password`'s locked
  re-check compares `expires_at` with `clock_timestamp()`, not `now()` (the transaction start),
  so a reset that began before a password change or a newer link, and waited for the locks,
  is refused once that change commits. The worker refuses a new password equal to the current
  one with `422`, after the session and lockout checks (`401` and `429` still come first) and
  before the current password is verified or a failure counted; the web form shows its own
  wording for that refusal. `create_key` takes `FOR SHARE` on the creator's row and refuses a
  deactivated creator (`409`), so a key created during a deactivation with `revoke_keys` is
  either refused or revoked with the others. The web now shows a `409` from key creation as
  the account's state (deactivated user or suspended enterprise, "Contact your
  administrator"), not as a duplicate name: the worker has no unique-name rule, and the e2e
  fixture no longer invents one (it can script the worker's `409` instead). The runbook notes
  that wrong current passwords from a stolen session can lock the real user out of sign-in
  for the failure window.
  Tests in `services/worker/tests/test_identity_account_security.py`; each of these failed with
  its fix removed:
  `test_change_password_expires_a_pending_reset_link` (without the expiry),
  `test_a_reset_begun_before_its_link_expired_is_refused` for a password change and for a
  newer link (with the re-check back on `now()`),
  `test_a_new_password_equal_to_the_current_one_is_refused` (without the equality check) and
  `test_a_key_created_during_a_deactivation_is_revoked_with_the_others` (without `FOR SHARE`).
  `test_a_refused_password_change_keeps_the_reset_link` and
  `test_a_deactivated_user_cannot_create_a_key` cover the refusals; the first passes without
  the expiry. Web: `tests/account-actions.test.ts`, `tests/key-actions.test.ts` and
  `e2e/auth.spec.ts` "a new key's token is shown once" (a scripted `409` shows the account
  message and leaves the name field valid).
  Checks, 2026-12-05, on the final code (no new commits on the base or `main`): in WSL, on a
  copy without `.git`, `uv run ruff check .` clean and `uv run pytest` against PostgreSQL 4557
  passed, 32 skipped (28 Docker container tests without `AGENTWATCH_TEST_DOCKER`, 4 needing
  DVC data), 2 failed only because the copy has no git metadata
  (`test_sdk_wheel.py::test_manifest_matches_wheel`, `test_tasks.py::test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`);
  both passed in a git clone of the same commit. On Windows `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 652 of 655 (the 3 Windows-only `sdk-snippets` and
  `sdk-wheel` failures, left to PR CI on Linux); Playwright 225 of 227: `sdk.spec.ts:70` is the
  Windows-only clipboard line ending, and `home-live.spec.ts:293` (the 3D campus) failed once
  while the Python suite loaded the machine; a rerun of it and `auth.spec.ts`, each twice,
  passed 42 of 42.
  Not changed: the Deactivate dialog's key count is still read when the page loads (the result
  message reports the number actually revoked).
- [ ] Still open: on a computer without GPU acceleration the animated campus slows the whole Home
  in the same way; whether the product should draw it only on demand there is not decided.
- [ ] Still open: CI; the real-stack pass was not repeated after the 2026-12-04 changes.

### Web sign-in and the admin dashboard — 2026-12-02

Branch `feature/enterprise-web-admin` (stacked on `feature/enterprise-identity-worker`; not yet
reviewed or merged). Operator steps and what a member can see:
[enterprise accounts](enterprise-accounts.md); decision and limits:
[ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md#web-layer-pr-2).

- [x] Sign-in, invite acceptance, password reset and sign-out pages; session cookie
  (`HttpOnly`, `SameSite=Lax`, `Secure` in a production build); proxy plus per-page, per-route and
  per-action session checks; a safe `?next=`; a suspended-account notice; role-aware navigation
  (members: Home, Runs, Compare, Live, Settings); admin-only pages answer 404 and admin-only API
  routes 403 for members. Verified by `apps/web` unit tests (`pnpm test`: 510 pass, 0 fail,
  including the guard-coverage test that fails when a page, route or action lacks its guard) and
  by the browser specs `e2e/auth.spec.ts` and `e2e/admin.spec.ts` against a scripted worker
  (`e2e/fixture-identity.ts`, web auth `required`, synthetic `aw_*_TEST_*` tokens). The password
  reset is covered in the browser only against that scripted worker, by the `admin.spec.ts` test
  "an admin issues a reset link shown once, and the user resets and is signed in" (confirm sheet,
  link shown once and gone after dismiss and reload, the user sets a new password on
  `/reset-password` and is signed in, the old session and old password stop working, the link is
  single use, audit events); the worker side is covered by `test_identity_reset.py`. It was not
  run against the real worker.
- [x] Final-review fixes (2026-12-02, same branch): with `AGENTWATCH_WEB_AUTH=off` the Admin link,
  `/admin/**` (404), the Settings "Open Admin" link and the Runs/Live enterprise selector are
  hidden, because the worker's admin routes need a real platform-admin session
  (`e2e/web-auth-off.spec.ts`, `tests/session.test.ts`, `tests/navigation.test.ts`); a member's run
  page no longer polls the admin-only current-policy route (`tests/run-policy-read.test.ts`,
  `e2e/auth.spec.ts` "member run policy"); deactivating a user and suspending an enterprise
  expire pending reset links (and, for a suspension, unused invites)
  (`services/worker/tests/test_identity_reset.py`); `pnpm test` 510 pass, `pnpm test:e2e` 173
  passed, `services/worker/tests` 804 passed against a dedicated PostgreSQL test database, `ruff
  check .` clean.
- [x] Member Settings: account details and an SDK key manager (a key's token is shown once, in
  component state only; revoke asks for confirmation); admin dashboard: enterprises, users,
  invites (link shown once), resets (link shown once), suspend and reactivate, key revoke and
  audit log. Verified by the same specs (token and link absent after dismiss and after reload,
  and absent from the audit page).
- [x] Layout and accessibility: `e2e/auth-layout.spec.ts` checks `/login` (including its error and
  suspended states, `/accept-invite`), member Settings (account, empty keys, new-key notice,
  revoke sheet) and the admin enterprises, enterprise (with the invite-link notice) and audit
  pages at 390, 768 and 1280 px and at 200% zoom (a 640 by 400 CSS pixel viewport at device scale
  factor 2, the audit's `zoom-200`): no page-level horizontal scroll, wide content only inside
  labelled regions, and no serious or critical axe-core finding (WCAG 2.x A/AA). The member and
  admin pages were also measured at 390, 768 and 1280 px against the real worker (below).
- [x] Real-stack hand check, 2026-12-02: a throwaway database (`agentwatch_web_demo`, dropped
  afterwards, the development database untouched), the worker in `required` mode and the production web
  build with `AGENTWATCH_WEB_AUTH=required`; the first admin from `identity_cli create-admin`.
  Driven with a Playwright script (not committed): admin sign-in, two enterprises, two invite
  links copied and accepted in separate browser contexts, one SDK key per member, one live run
  registered with each SDK key over the worker's HTTP API, a member sees only its own run (a
  forged `?enterprise=` and the other enterprise's run page give nothing and 404), the admin
  sees both through the enterprise scope, suspend and reactivate, key revoke (the worker then
  answers 401 to the key), audit events present with no token or password, sign-out, and no
  horizontal scroll at 390, 768 and 1280 px: 50 of 50 checks passed. Screenshots are listed in the
  PR description, not committed. This was one run on one machine, not a repeatable test.
- [ ] Not verified: the web password-reset flow against the real worker; 200% zoom against the real
  worker (zoom was checked only against the scripted worker); screen reader use; browsers other
  than Chromium; any load or latency measurement; the Playwright specs in CI (they run in the
  existing `javascript` job through `pnpm test:e2e` and must be confirmed on the PR).
- [ ] Known web limits, listed in [enterprise accounts](enterprise-accounts.md#known-limits): a
  member's run page shows the run's own concurrency policy but not the operator's current policy
  ("Not shown to enterprise accounts"; that route is admin-only); Compare shows a
  member's own live runs since 2026-12-08 (see the entry at the end of this file); the admin enterprise page shows 10 recent
  runs and reads the enterprise list twice; Server Actions behind a proxy need
  `serverActions.allowedOrigins`; per-source login rate limiting is not built.
- [x] The SDK `api_key` argument, the SDK download button (PR 3) and the enterprise Home (PR 4)
  are built (see above).

### Per-minute live record roll-up — 2026-12-03

Branch `feature/live-record-minute-rollup` (base `fix/enterprise-home-and-search`, which it uses
nothing from; split on 2026-12-04 from `feature/live-and-platform-analysis`, PR #121, where it was
built on `feature/admin-customer-health-and-server-load`; not reviewed or merged). Its reader, the
Server load analysis, is `feature/admin-customer-health-and-server-load-pages`, stacked on it.
Design: [ADR 0017](adr/0017-live-record-minute-rollup.md); operation and recovery:
[live ingestion](live-ingestion.md#per-minute-record-totals-migration-0009).

- [x] Migration `0009_live_record_minutes.sql` and per-batch counting at ingestion
  (`agentwatch_worker/ingest_rollup.py`, called from `LiveStore` in the accepting transaction);
  roll-up chosen over a `received_at` index with `EXPLAIN ANALYZE` measurements and recorded in
  ADR 0017. Regression tests in `services/worker/tests/test_ingest_rollup.py`: totals match a
  fresh count, a retried or duplicate batch is not counted twice, rejected batches (`409`
  conflict, `422` invalid clock) roll their counts back, enterprise runs count under their
  enterprise, `verify` and `rebuild`, and an upgrade from `0008` backfills exactly.
- [x] Review of #121, 2026-12-04: migration 0009's comment, ADR 0017, `ingest_rollup.py` and the
  live ingestion runbook agree. No API moves a run between enterprises; a run moved by hand in SQL
  keeps its old enterprise in the roll-up until `ingest_rollup rebuild`
  (`test_a_run_moved_by_hand_keeps_its_old_enterprise_until_rebuild`: `verify` reports it and
  `rebuild` repairs it). The migration's comment used to say a run's owner never changes; the
  edit is to a comment only, and the migration is not applied anywhere shared. Counting and
  `rebuild` take only the foreign key's key-share lock and never rewrite a `live_runs` row
  (`test_counting_and_rebuild_never_rewrite_the_run_row` compares the row's `xmin`), which the run
  analyses' change marker (ADR 0018, on `feature/live-run-analysis-page`) relies on.
- [x] Checks on Windows, 2026-12-04, on this branch: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 657 of 660 (the 3 Windows-only `sdk-snippets` and `sdk-wheel`
  failures, also failing at the base); Playwright 224 of 225 (the Windows-only clipboard line
  ending in `sdk.spec.ts:68`, also failing at the base); `uv run ruff check .` clean; worker
  `pytest` 936 passed against PostgreSQL (`test_gpu_probe_script.py` deselected, Windows-only),
  `test_ingest_rollup.py` and the upgrade from `0008` included. The exported contracts are
  unchanged apart from line endings.
- [ ] Not measured: the per-batch cost the roll-up adds to ingestion.
- [ ] Still open: CI.

### Platform-admin Customer health and Server load — 2026-12-03

Branch `feature/admin-customer-health-and-server-load-pages` (stacked on
`feature/live-record-minute-rollup`, whose `live_record_minutes` Server load reads; split on
2026-12-04 from `feature/live-and-platform-analysis`, PR #121, where it was built as
`feature/admin-customer-health-and-server-load`; not reviewed or merged). Specification: the
approved preview of the two admin analyses (C1 Customer health, P1 Server load and its storage
view).

- [x] `GET /v1/admin/analysis/customer-health` and `/server-load?days=` behind the platform-admin
  guard, one read-only snapshot each, `503` on the statement timeout; rules R1 to R11 and key risk
  F as a pure module with named thresholds (`customer_health.py`). Tests:
  `test_customer_health_rules.py` (every rule and boundary) and `test_admin_analysis_api.py`
  (PostgreSQL: access `401`/`403`/`200`, empty history, each journey and activity rule, run time
  from one clock, server-load figures after real ingestion, `days` validation, the storage
  projection, `503`). `api/openapi/identity.json` regenerated with the exporter.
- [x] Web pages `/admin/health` and `/admin/load` in the Admin sub-navigation, platform admins
  only, with zod-checked clients, unavailable and empty states kept distinct, one-sentence
  answers, "How to read this" lines, keyboard-readable charts and a stacked table at 390 px.
  Unit tests (`node:test` through `tsx`, the repository's runner, not vitest):
  `customer-health-view.test.ts`, `server-load-view.test.ts`, `storage-chart.test.ts`, and the
  analysis cases in `admin-data.test.ts` and `identity-api.test.ts`. Browser tests:
  `e2e/admin-analysis.spec.ts` (both pages, keyboard readout, empty, unavailable, member `404`,
  390 px) and the analysis case in `auth-layout.spec.ts` (every tab, every audit viewport, axe).
- [x] Real-stack check on a scratch copy of the review database (1,835,811 records, not the
  shared databases), worker and web dev server with sign-in required, 2026-12-03: admin sees both
  pages at 1366 and 390 px; member gets `404` on both pages and `403` from both routes; no
  credential `401`; `days=0` and `days=367` `422`. Statuses on the real calendar: Review Co,
  Demo — Northwind (with key risk "creator deactivated") and Demo — Saltmarsh New (R10); Flow Co
  Nobody active (R4); Demo — Juniper Bay and Demo — Lantern Works Setting up (R6, R5); Demo —
  Quarry Lane Invited, waiting (R3); the unassigned producers Failing more than usual (R8,
  155 of 328 finished runs this week against a usual 0.4%). The demo companies are a few hours
  old, so none is stuck on the real calendar. Server load: 1,835,811 reports, the busiest minute
  Nov 11 21:20 UTC with 71,810 (33 times a typical busy minute of 2,182), resource samples 87.5%
  of payload bytes, records table 2.32 GB on disk (the preview's 2.51 GB was measured before the
  copy was restored compactly). Customer health took 0.36 s and Server load 0.07 s on that copy.
- [x] Review fixes, 2026-12-03: Server load storage figures keep a readable unit (4 MB no longer
  reads "0.00 gigabytes"), declared sampling intervals are named as declared (1.5 s no longer
  reads "2 second"), and the daily chart's last day is the UTC day
  (`tests/server-load-view.test.ts`). The admin analyses run with the session time zone set to UTC, so windows are whole UTC days in
  a daylight-saving database zone, and each finished run's weight counts every record it stored,
  not only the part inside the window (`test_admin_analysis_api.py`:
  `test_window_starts_at_midnight_utc_in_a_daylight_saving_session`,
  `test_run_weight_counts_a_run_whole_when_it_began_before_the_window`).
- [x] Review of #121, 2026-12-04: run weight groups declared sampling intervals by their numeric
  value in the worker's query, so `1` and `1.0` are one group
  (`test_runs_declaring_equal_intervals_written_differently_are_one_group`).
- [x] Review of #121, 2026-12-04: with older payload stored but no report in the window, Storage
  says "No reports arrived in the last N days, so there is no resource-sample share or run weight
  for it" and its figure reads "No reports" instead of a dash (`tests/server-load-view.test.ts`,
  "older payload with no reports in the window says so instead of a missing share").
- [x] Review of #121, 2026-12-04: Customer health's typical run time, its only statement over
  `live_records`, no longer turns a timeout into a `503` for the whole page. It is read last, in
  a savepoint, under a 2 s statement timeout; when that runs out the answer is `200` with
  `run_times_available: false`, every other figure and status is unchanged, and the Activity tab
  shows the run times as "Unavailable" ("could not be read in time") with a sentence in its
  answer. The newest-200 bound stays per company: a global bound would let a busy company leave a
  quieter one's run time unmeasured, so the statement's cost grows with the number of companies,
  which the timeout bounds. Tests:
  `test_run_times_that_run_out_of_time_are_unavailable_and_the_rest_is_read` (compares every
  other field with the full answer), `tests/customer-health-view.test.ts` and
  `e2e/admin-analysis.spec.ts` (the `no-run-times` fixture mode). `api/openapi/identity.json`
  regenerated.
- [ ] Not built: collecting request timings, rejected requests, CPU and memory (P1-collect), so
  Server load remains volume, not strain.
- [ ] Not measured: Customer health's cost with many enterprises (bounded by the 2 s run-time
  timeout and the 5 s statement timeout, not measured).
- [x] `e2e/admin-analysis.spec.ts`, 2026-12-04: the run-times test reads its sentence from the
  Activity panel (a region named "Activity of companies that have keys or runs"); the page's own
  answer is about status, so the first version of the test failed.
- [x] Checks on Windows, 2026-12-04, on this branch: `uv run ruff check .` clean; worker `pytest`
  979 passed against PostgreSQL (`test_gpu_probe_script.py` deselected, Windows-only); `pnpm test`
  694 of 697 (the 3 Windows-only `sdk-snippets` and `sdk-wheel` failures, also failing at the
  base). After the rebase onto the roll-up branch with the Home test fixes, on the final code:
  `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; Playwright 238 of 240. The two failures
  are the Windows-only clipboard line ending in `sdk.spec.ts:70` and `live-run-page.spec.ts:160`
  ("polling pauses while the page is hidden"), a test from `main` this branch does not touch,
  which failed 1 of 15 repeats on its own. The exported contracts match the committed ones apart
  from line endings.
- [ ] Still open: CI; the real-stack check above was made before the 2026-12-04 changes.

### Runs search and filters across the live history — 2026-12-02

Branch `feature/live-runs-server-search` (from `feature/enterprise-home-live-runs`; not yet
reviewed or merged). Review item B2: Runs search and State covered only the loaded page of live
runs, so a search that found nothing looked as if the run did not exist.

- [x] `GET /v1/live/runs` takes `q` (run id prefix, task id or model label; at most 200
  characters, control characters refused), repeated `state` and `include_counts=true`
  (`counts: {total, matched}` for the caller's whole scope, read in the page's snapshot). The
  filter is SQL with bound parameters inside the existing tenancy predicate and pages with the
  existing `sequence` cursor; no migration or index ([ingestion API](ingestion-api.md#searching-the-live-run-list)).
  OpenAPI, the Python SDK (`list_runs(search=, states=, include_counts=)`) and the TypeScript
  types are regenerated. Verified by `services/worker/tests/test_live_run_search.py` against
  PostgreSQL (isolated schema): prefix, full id, task and model search, state mapping, cursor
  paging under a filter with counts unchanged across pages, isolation between two enterprises
  (including a member's forged `?enterprise=`), admin enterprise and Unassigned scopes, `%`,
  `_`, `\` and quote input matched literally, empty results, `422` for overlong, control
  character, unknown-state and over-repeated input, and the SDK's request and checks.
- [x] `/runs` asks the worker for each new search or State (typing waits 300 ms; a newer request
  aborts an older one), keeps `?q=` and `?state=` in the address, drops `?liveBefore=` when a
  new filter reads the newest page, and says how many live runs match across the whole history.
  Kind and Top resource stay page-local and say why (every live run is an agent run; the live
  list records no attribution); saved-run filters say they apply to loaded saved runs. The
  State labels and groups are unchanged. Verified by `apps/web` unit tests
  (`tests/runs-live-list.test.ts`, `live-api.test.ts`, `runs-page.test.ts`,
  `role-loaders.test.ts`) and the browser specs in `e2e/runs-filters.spec.ts` against the
  scripted worker (search beyond the loaded page, State with Next/Previous and Older live runs,
  the Kind and Top resource labels).
- [x] Checks on 2026-12-02 after the final code change: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` pass; `pnpm test` 643 of 646 pass, the 3 failures being Windows-only path and
  symlink assumptions in `sdk-snippets.test.ts` and `sdk-wheel.test.ts`, untouched here;
  `pnpm test:e2e` 206 passed and 1 failed (`sdk.spec.ts` first-run commands, the same Windows
  line difference); `uv run ruff check .` clean; `uv run pytest` in a Linux container
  (`python:3.13-bookworm`, PostgreSQL test database, no database test skipped) 4,560 passed,
  38 skipped (container isolation without `AGENTWATCH_TEST_DOCKER`, root permissions, DVC
  data) and 2 failed because `git` cannot read this worktree from the container
  (`test_sdk_wheel.py::test_manifest_matches_wheel`, which passes on Windows, and
  `test_tasks.py::test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`, which fails the
  same way in WSL). CI must confirm the Linux results.
- [x] Real-stack check on a copy of the review database (5,929 live runs, 1,835,229 live
  records; the copy dropped afterwards), worker in `required` mode and `next dev` with web auth
  `required`, driven with a Playwright script (not committed): the oldest run (21 October, not
  in the newest 100) found by id prefix and full id; 681 `fix-mean` runs, 178 needing
  attention, 5,751 done and 0 in progress, each matching SQL counts; Next and Previous and
  four Older live pages under Needs attention (50 + 50 + 50 + 28, ending with the one cancelled
  run); the Unassigned scope (178 of 5,928); a Review Co member sees only its own run, also with
  a forged `?enterprise=unassigned`; no page-level horizontal scroll at 390 px: 35 of 35 checks
  passed. Timings are in the ingestion API document.
- [ ] Not verified: the browser checks at 768 px and 200% zoom on the real stack (the scripted
  specs `responsive.spec.ts` and `a11y.spec.ts` cover all audit viewports); behaviour with far
  more runs in one scope than the 5,929 measured; screen reader announcement of the match line.
- [ ] Known limits: Kind and Top resource are applied in the browser (a kind other than agent
  excludes every live run, and Top resource leaves live runs out); saved-run search and filters still cover loaded saved runs only; a run whose
  state changes while it is paged can be missed or repeated under a State filter; live search
  does not match the workload or a substring inside a run id.

### Workspace UI cleanup — 2026-12-02

Branch `fix/workspace-ui-cleanup` (from `feature/enterprise-home-live-runs`; not yet reviewed or
merged). Review items U1, U2, U6–U9, S3, S4 and S5 (404 script).

- [x] Top bar stays on one row from 1024 px with the enterprise selector shown: the search
  shrinks and the workspace name and buttons do not wrap (`components/shell/top-bar.tsx`).
- [x] Admin, Audit log, Live and Settings headers have one subtitle line; the how-it-works
  sentence moved into an info tooltip (`components/ui/info-tip.tsx`, `PageHeader`'s `info`),
  opened by hover, focus or tap and closed by Escape or an outside tap.
- [x] Members whose server has no SDK package built see only "Ask your administrator"; the
  operator hint travels only in a platform admin's `/api/sdk/wheel` 503 body (`operatorHint`).
- [x] Below 768 px the navigation is a labelled grid with every page in view (two rows for a
  platform admin, one for a member); the Collapsed preference applies from 768 px.
- [x] Settings has one subtitle line and a full-width member Account card.
- [x] The live run header reads "N records received" with the full ID kept in the copy chip.
- [x] "Check for late evidence" shows when it checked and what the response reported (no new
  records, N new records, or the failure).
- [x] The enterprise selector's list closes before navigation starts (checked with the CPU
  throttled 6×).
- [x] The 404 theme script no longer warns when `notFound()` re-renders the root layout on the
  client, and the stored theme is re-applied, so a light-theme user stays light on 404 pages
  (`components/theme-script.tsx`, `lib/theme.ts`).
- [ ] Not reproduced, so not fixed: the hydration mismatches reported on the enterprise page
  after Suspend and on admin Settings (tried suspend and reactivate, de-DE with Asia/Tokyo,
  non-default saved preferences).
- [x] Checks on Windows, 2026-12-02: `pnpm lint`, `pnpm typecheck`, `pnpm build` clean;
  `pnpm test` 634 of 637 pass, the 3 failures being the Windows-only `sdk-snippets` and
  `sdk-wheel` path, symlink and line-ending assumptions, which also fail at the branch base;
  Playwright `live-feed`, `live-smoke`, `a11y` and `responsive` 31 of 31 passed.

### Combined review of the four enterprise branches — 2026-12-03

Branch `fix/enterprise-home-and-search` (base `feature/enterprise-home-live-runs` at `d97a79c`;
not yet reviewed or merged). Split on 2026-12-04 from `fix/enterprise-review-fixes` (PR #120),
which merged `fix/account-sessions-and-keys`, `fix/workspace-ui-cleanup`,
`fix/enterprise-home-labels-and-window` and `feature/live-runs-server-search`: this branch keeps
the Home, search and workspace changes, and the account changes are on
`fix/enterprise-account-controls`, which merges independently of this one.

- [x] The enterprise selector switches scope when a scope is chosen by typing on the closed
  selector (Radix typeahead): it used to wait for a list close that never came, then applied the
  stale choice on the next Escape (`components/shell/enterprise-selector.tsx`,
  `home-live.spec.ts` "typing a scope's first letter").
- [x] When no attribution row could be read, the learned model reads "Unavailable — <reason>" in
  its own section beside Host telemetry and Rule baseline instead of being listed as "Not measured
  for live runs" (`learnedModelPlacement` in `lib/live-home-view.ts`).
- [x] `live-scenarios.spec.ts` checks the Live subtitle the page now shows, and
  `home-live.spec.ts` and `web-auth-off.spec.ts` wait for the streamed Home before reading its
  scope sentence:
  the loading state shares that sentence, and React keeps the streamed copy hidden in the DOM
  until it reveals it, so only one copy is ever visible.
- [x] Real-stack smoke pass on a scratch copy of the review database (5,928 unassigned runs),
  admin and member at 1366 and 390 px: raw label `review-model:1b`, window, all-time and step
  lines, one scope sentence and no hidden copy after load; Runs search of the oldest run, State
  counts 178 / 5,750 / 0 matching SQL, paging under a filter; Live header and late-evidence
  check; member Settings (full-width Account card, SDK tab "not built" with no operator hint);
  404 page keeps the light theme; no page-level overflow at 390 px. (The account checks of the
  same pass are recorded with the account changes, now on `fix/enterprise-account-controls`.)
- [ ] Not fixed, explained: the hydration warnings reported on the enterprise page and Settings
  were reproduced only when the script clicked during hydration (a Radix dialog's
  `aria-hidden` on a not-yet-hydrated sibling, and a Radix radio bubble input's style); not seen
  on an idle load. Pre-existing component behaviour, not changed by these branches.
- [x] Checks on Windows, 2026-12-03, after the last change: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 669 of 672 (the 3 Windows-only `sdk-snippets` and `sdk-wheel`
  failures, also failing at the base); Playwright 211 of 212 (the Windows-only clipboard line
  ending in `sdk.spec.ts`, also failing at the base); `uv run ruff check .` clean; worker
  `pytest` 944 passed against PostgreSQL (`test_gpu_probe_script.py` deselected, Windows-only).
- [x] `e2e/sdk.spec.ts`, 2026-12-04: the Copied button is matched by its exact name (from #121's
  `b360f69`), and the SDK hash is read inside its tab panel, so a hidden streamed copy of the
  panel never matches too (the same change as on `fix/enterprise-account-controls`, where
  `sdk.spec.ts:39` failed without it).
- [x] Checks on Windows, 2026-12-04, on this branch: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 657 of 660 (the 3 Windows-only `sdk-snippets` and `sdk-wheel`
  failures, also failing at the base); Playwright 224 of 225 (the Windows-only clipboard line
  ending in `sdk.spec.ts:68`, also failing at the base); `uv run ruff check .` clean; worker
  `pytest` 928 passed against PostgreSQL (`test_gpu_probe_script.py` deselected, Windows-only).
  The exported contracts match the committed ones apart from line endings. Not yet run: CI.
- [x] CI fix, 2026-12-03: the `javascript` job of PR #120 timed out (30 s) in
  `auth-layout.spec.ts` "the enterprise Home fits in every state" at 1280 px and 200% zoom. Under
  software WebGL (no GPU, as on CI) the animated campus keeps the page's main thread busy, so each
  page evaluation took about 2 s and the test's five audited loads ran 28–32 s; the same test
  timed out at the base `d97a79c` too (3 of 4 viewports in a 4-CPU Linux Playwright 1.64.1
  container). The test is now one test per Home state with the same assertions; in that container
  `--repeat-each=3` of the spec passed 120 of 120, the slowest Home state 20.7 s.
- [x] CI fix, 2026-12-04: after the per-state split, the `javascript` job of PR #123 still
  timed out (30 s) in `auth-layout.spec.ts` "with coverage notes" at 200% zoom, and on PR #124
  `home-live.spec.ts` (switching models; the admin's Home) and `web-auth-off.spec.ts` (the
  unassigned scope) timed out or missed a navigation or a streamed section.
  The cause is the animated campus: under software WebGL it starves the page's main thread, so
  sign-up, link clicks, streamed sections and page evaluations all slow down (a click on Pause
  took 11 s at 200% zoom in a 4-CPU Linux Playwright 1.64.1 container). The Home layout tests and
  the Home tests in `home-live.spec.ts` and `web-auth-off.spec.ts` now load with reduced motion,
  which still draws the scene, only on demand; the layout tests then turn motion back on and
  pause it with a dispatched click, so the audits still check the pause control. Assertions are
  unchanged. The animated 3D campus test in `home-live.spec.ts` also timed out once (39.5 s) in
  that container, so it loads with reduced motion too. The forged-address test in
  `home-live.spec.ts` loaded Home seven times (16–23 s on CI), so each forged address is now its
  own test. In that container, on the final commit: `pnpm lint` and `pnpm typecheck` clean;
  `home-live.spec.ts` and `web-auth-off.spec.ts` with `--repeat-each=3` passed 66 of 66, the
  slowest 15.7 s (switching models, which took up to 27.2 s before the change); the Home
  layout tests with `--repeat-each=2` passed 48 of 48, 200% zoom at most 13.2 s (31.5 s
  and a timeout on CI before). `keyboard.spec.ts:94` is not flaky: it
  is the `test.fail()` known failure (F04 finding 3), which the list reporter marks with a cross
  and counts as passed.
- [ ] Still open: on a computer without GPU acceleration the animated campus slows the whole Home
  in the same way; whether the product should draw it only on demand there is not decided.

### Unusually slow runs and passed vs failed paths on the Analysis page — 2026-12-03

Branch `feature/run-slowdown-and-path-analysis` (from `fix/enterprise-review-fixes` at `1f64733`),
then part of #121; since 2026-12-04 on `feature/live-run-analysis-page` (from
`fix/enterprise-home-and-search`), not yet reviewed or merged. Contract `api/openapi/analysis.json`; behaviour in
[live ingestion](live-ingestion.md#run-analyses) and
[the Analysis page](enterprise-accounts.md#unusually-slow-runs-and-passed-vs-failed-paths).

- [x] `GET /v1/live/analysis/slow-runs`: ended runs grouped by registered task, model server and
  limit setting; unusual is slower than the group's 95th percentile and more than twice its
  median, with groups under 20 timed runs not judged (named constants in `run_analysis.py`);
  extra seconds split into queue wait, model, tools, retrieval and other from each run's own
  ticks; untimed runs counted by reason, never timed as zero; vLLM queue time as a separate
  estimate shared by overlapping runs, never mixed into the measured parts
  (`services/worker/tests/test_run_analysis.py`, `test_run_analysis_api.py`).
- [x] `GET /v1/live/analysis/paths?task=&model_server=`: tasks with passed (ended `completed`)
  and failed counts; the most common passed and failed step paths aligned by longest common
  subsequence, failed and refused steps marked with their most common reason, rarer paths
  counted. Both reports are read-only, scoped by `read_scope` (a forged `?enterprise=` from a
  member changes nothing, tested), bounded to the newest 10,000 runs and 400,000 step events,
  and say when cut.
- [x] Python SDK `slow_runs()` and `run_paths()`, TypeScript types, and the web client validate
  responses with zod (`tests/run-analysis.test.ts`, 16 tests with `node:test`, the repository's
  unit runner).
- [x] The analyses have their own page, **Analysis** (`/analysis`), in the side and mobile
  navigation for members and admins, and Home no longer reads them (first built as two Home
  sections; the browser test checks that a Home view makes no `/v1/live/analysis` request). The
  page is guarded like the other workspace pages and scoped like Live and Runs: a member's own
  enterprise whatever `?enterprise=` says, an admin's choice from the header's Enterprise
  selector (an enterprise, Unassigned, or every enterprise), which drops `?task=` and
  `?server=` when it changes. A one-line subtitle names the scope, with an info tooltip.
- [x] A summary at the top answers both questions with the real numbers and links to each
  section; a summary and its section share one worker read per view (React `cache`). Each chart
  leads with a sentence holding the real number and a "How to read this" line; "Where the extra
  time went" is one directly labelled bar per part, largest first and highlighted, with its share
  of the time the drawn parts added (the lead sentence's and the chart name's denominator, so the
  drawn shares add up to 100%); run bars are labelled on the bar where wide enough (a
  container query) and named in a line of words; colours keep one meaning across the page (amber
  waiting, green working, grey outside the steps, red a failed step, orange a step one path
  skipped). Task and model server chips became `FilterSelect` menus whose values are the page
  URLs, so the choice survives a reload (`useNavigatingChoice`, now shared with the Enterprise
  selector). Empty, not judged and unreadable states stay distinct and no figure is filled in
  (`tests/run-analysis.test.ts`, `tests/home-audience.test.ts`, `tests/navigation.test.ts`,
  `tests/routes.test.ts`; `e2e/analysis.spec.ts`, 11 tests against the scripted worker; the
  Analysis case of `e2e/auth-layout.spec.ts` at 390, 768, 1280 and 200% zoom with the axe scan).
- [x] Checked by hand on the review copy (dev server, `?enterprise=unassigned`, and the review
  member with a forged `?enterprise=unassigned`, which still shows only Review Co) at 1366 and
  390 px in light and dark themes: no sideways scroll, the menus change `?task=` and `?server=`
  by pointer and keyboard and survive a reload.
- [x] Measured on a scratch copy of the review database (5,928 unassigned runs, 1.8M records),
  2026-12-03, warm cache, 5 runs each: the slow-runs store call took a median 970 ms, one task's
  paths 230 ms and the task list 28 ms. `EXPLAIN ANALYZE` with the store's own parameters: runs
  16 ms (index on `live_runs.sequence`), steps 250 ms and vLLM counters 254 ms (sequential scans
  of `live_records`), tasks 2 ms. No index was added: the scope here holds every record, and the
  plans are far inside the 5 s statement timeout.
- [x] Real numbers on that copy: 292 slow runs with 3,337 s extra, 93% of it model time (which
  includes waiting inside the model server); for the 43 slow vLLM runs about 361 s of the model's
  586 s extra is the queue estimate, so without it model work is about 82% of the extra.
  `fix-window-count-r1`: 507 passed (Ollama) and 94 failed (vLLM); the failed path skips the
  second file read and the passed path's refused call and adds a test run.
  `fix-config-precedence-r1` on vLLM only: 9 passed, 73 failed; the most common failed path (53
  runs) adds a second, refused patch.
- [x] Checks on Windows, 2026-12-03, for the endpoints and the first Home sections:
  `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; `pnpm test` 685 of 688 (the 3
  Windows-only `sdk-snippets` and `sdk-wheel` failures, also failing at the base); Playwright 219
  of 220 (the Windows-only clipboard line ending in `sdk.spec.ts`, also failing at the base);
  `uv run ruff check .` clean; worker `pytest` 983 passed against PostgreSQL
  (`test_gpu_probe_script.py` deselected).
- [x] Checks on Windows, 2026-12-03, after moving the analyses to the Analysis page (web only, no
  Python changed): `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; `pnpm test` 692 of 695
  (the same 3 Windows-only failures); Playwright 242 of 243 (the same `sdk.spec.ts` clipboard
  line).
- [x] Slowest-run rows redrawn so each says its purpose (2026-12-03, web only): the run time as
  the headline with "51.1 seconds extra · 3.2× normal" beside it (one full sentence for screen
  readers), then one bar of the run time on one scale under two edge-to-edge brackets, "normal
  23.1 seconds" over an empty outline (no longer a light grey fill that could read as time
  outside the steps) and a bolder "extra 51.1 seconds" over the coloured parts; a label that does
  not fit moves to its own line with a leader. A key in the bar's colours lists the parts largest
  first, with parts under 1% of the extra added into "Other parts"; the slowest step, quicker
  parts, the vLLM estimate and exact part seconds sit behind a per-row Details. The bar now adds
  up to the run time: a part quicker than normal shortens the outline and is said in words,
  instead of the bar being drawn longer than the run (`tests/run-analysis.test.ts`,
  `e2e/analysis.spec.ts`). Checked on the review copy at 1366 and 390 px, light and dark, with no
  sideways scroll; `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; `pnpm test` 695 of 698 (the same 3 Windows-only failures);
  `e2e/analysis.spec.ts` and `e2e/auth-layout.spec.ts` 55 of 55, with the axe scan.
- [x] The worker reuses each report until the runs it reads change (2026-12-03,
  `run_analysis_cache.py`, [ADR 0018](adr/0018-run-analyses-reused-until-their-runs-change.md)):
  one report per endpoint, resolved read scope and query parameters, at most 128 per process,
  least recently used dropped first. Every request reads the scope's change marker (count, newest
  sequence and a `(run_id, xmin)` hash sum of its ended runs, and their policy links) and gets
  the kept report only when it equals the marker read in that report's own snapshot. Reports gain
  an optional `computed_at` (OpenAPI, both SDKs). Tested against PostgreSQL in
  `test_run_analysis_cache.py` (15 tests): a repeat read with no change is not recalculated;
  a new ended run, a state change to an ended state, late records for an ended run, an
  enterprise reassignment (written in SQL; no API does it yet) and a policy link added to an
  ended run each recalculate; registering, running and recording a run that has not ended, and
  a retried batch that adds nothing, do not; members, keys, an admin per enterprise, every
  enterprise and unassigned each get their own report; a failed calculation is not kept, a
  failed marker read answers 503 instead of the kept report, identical concurrent misses share
  one calculation, and the entry bound holds. Breaking the marker (no `xmin`, or no policy link
  count) fails the late-record, reassignment and policy-link tests.
- [x] Measured on `agentwatch_enterprise_review`, 2026-12-03, read-only: `EXPLAIN ANALYZE` of the
  marker, six runs each, 3.0 to 5.0 ms for every enterprise's runs, 4.1 to 6.1 ms for the
  unassigned scope (5,928 runs; a hash join of the links and two bitmap scans of
  `live_runs_enterprise_sequence`) and 0.4 to 0.5 ms for the one-run enterprise. Through a worker
  on that database with the platform service token, first and then five repeat requests: the
  unassigned slow-run report 0.95 s, then 21 to 45 ms; every enterprise's 0.97 s, then 21 to 45
  ms; one task's paths 0.23 s, then 19 to 43 ms; the task list 48 ms, then 29 to 43 ms. The
  repeats are mostly the request's new database connection and authentication.
- [x] Checks on Windows, 2026-12-03, for the reuse: `uv run ruff check .` clean; worker `pytest`
  998 passed against PostgreSQL (`test_gpu_probe_script.py` deselected); `pnpm lint` and
  `pnpm typecheck` clean; `pnpm test` 694 of 697 (the same 3 Windows-only failures); Playwright
  `e2e/analysis.spec.ts` 11 of 11 (no web code changed).
- [ ] Not verified: CI; behaviour under load, and the cost at larger histories (the step and
  counter statements scan `live_records` and grow with it, and the change marker reads every
  ended run of the scope); screen readers and browsers other than Chromium; reuse across
  several worker processes (each keeps its own reports).
- [ ] Still open: the web still asks the worker on every Analysis view, outside the per-user load
  limit and the 5 s reuse (the worker now answers from its kept report while the runs are
  unchanged); "passed" is a run that ended `completed`, not a recorded task result; tool names
  come only from the `tool-<n>-<name>` step id convention and tool arguments are not recorded;
  the vLLM queue estimate is server-wide; Ollama reports no queue time.

### Analysis page split from #121 and Allen's review — 2026-12-04

Branch `feature/live-run-analysis-page` (from `fix/enterprise-home-and-search`; replaces the run
analysis part of #121, which also held the record roll-up and the admin analyses, now
`feature/live-record-minute-rollup` and `feature/admin-customer-health-and-server-load-pages`).
It does not depend on the roll-up: no file here reads `live_record_minutes`.

- [x] Slow-run part shares use one denominator, the seconds the drawn parts added: the chart,
  its accessible name, the lead and the page summary agree and add up to 100% (before: 91% and
  11% drawn, 89% in the chart name, and "250%" with a large quicker part). Tests:
  `tests/run-analysis.test.ts` ("a part quicker than typical never pushes a drawn share past
  100%"), `e2e/analysis.spec.ts`.
- [x] A request that waited for another request's calculation checks that report's marker again
  and calculates anew when the scope changed after the shared calculation began, so a report
  older than the request is never served (`run_analysis_cache.py`, ADR 0018 "Never stale").
  Test: `test_run_analysis_cache.py::test_a_waiter_recalculates_when_the_scope_changed_after_the_shared_calculation_began`
  (fails on the previous cache).
- [x] The slow-run baseline (median, 95th percentile, typical parts and typical estimate) comes
  from a group's completed runs only, so quick failures cannot lower it; completed and failed
  runs are both judged, cancelled runs are not read (as in the paths report), and a group needs
  20 timed completed runs. Groups report `runs` and the new `baseline_runs`
  (`api/openapi/analysis.json`, both SDKs, web schema). The page's rule text, "How to read
  this" and info tooltip say so. Tests: `test_run_analysis.py` (quick failures do not lower the
  baseline, a failed run judged against completed runs, the minimum counts completed runs,
  cancelled runs refused), `test_run_analysis_api.py`
  (`test_cancelled_runs_are_not_read_and_failed_runs_do_not_set_the_baseline`),
  `tests/run-analysis.test.ts`, `e2e/analysis.spec.ts`.
- [x] The vLLM queue estimate is unavailable (null) for a run whose server-wide counters went
  down inside its window (a restart or reset); it was last minus first, which could pass the
  `requests > 0` and `queue_seconds >= 0` guards. Test:
  `test_run_analysis_api.py::test_a_queue_counter_that_went_down_during_the_run_gives_no_estimate`.
- [x] The combined branch's test that rebuilt the roll-up (`ingest_rollup`) is replaced here by
  one that needs no roll-up: a key-share lock on an ended run's row, which any table referencing
  `live_runs` by foreign key takes, leaves the kept report in use
  (`test_a_foreign_key_lock_on_an_ended_run_does_not_recalculate`). The roll-up branch tests
  that `ingest_rollup rebuild` rewrites no `live_runs` row.
- [x] Docs agree: no API moves a run between enterprises; a run moved by hand in SQL rewrites
  its `live_runs` row, which the change marker covers (ADR 0018, `run_analysis_store.py`,
  [live ingestion](live-ingestion.md#run-analyses)).
- [ ] Still open from the review: a slow run's "normal" time is the sum of its group's per-part
  medians, which can differ from the group median the rule uses, so "N times normal" can read
  below 2 for a run the rule judged more than twice the median.
- [x] `e2e/analysis.spec.ts`, 2026-12-04: the slow-runs test expects the new rule wording
  ("slower than 95% of the completed runs …") and the sentence that cancelled runs are left out;
  the first local run after the baseline fix still expected the old wording.
- [x] Checks on Windows, 2026-12-04, on this branch: `pnpm lint`, `pnpm typecheck` and
  `pnpm build` clean; `pnpm test` 684 of 687 (the 3 Windows-only `sdk-snippets` and `sdk-wheel`
  failures, also failing at the base); Playwright 242 of 244, the two failures being the
  Windows-only clipboard line ending in `sdk.spec.ts:70` (also failing at the base) and the
  slow-runs wording test above, which then passed with the whole `analysis.spec.ts` (11 of 11);
  `uv run ruff check .` clean; worker `pytest` 990 passed against PostgreSQL
  (`test_gpu_probe_script.py` deselected, Windows-only). The exported contracts match the
  committed ones apart from line endings.
- [ ] Still open: CI; the real-stack pass was not repeated after the 2026-12-04 review fixes.

### Overhead protocol v8 for agent-runner-v8's step timings — declared 2026-12-06

- [x] Implemented 2026-12-06 (local branch `feature/overhead-protocol-runner-v8`, on
  `feature/live-step-timings`): `overhead --step-timings` (`agent-overhead-v3`) ends each
  instrumented step as agent-runner-v8 ends a `run_tests` step (finish tick first, then the test
  run's CPU time and `test_run_timing` on the terminal event) and times it from just before the
  step's start to just after its terminal event; `sampling-overhead --model-server-cgroup-reader
  --step-timings` (`resource-sampling-overhead-v7`, `-v8` with service probes) streams every
  request on a request thread and runs each sampled request as a model call step whose terminal
  event carries `model_call_timing`. Both report `step_timings` counts
  (`agentwatch_agent.step_timing_counts`). `overhead_verdict` accepts
  `instrumentation-overhead-acceptance-v8` and the three measurement protocols. Tests:
  `test_overhead.py`, `test_sampling_overhead.py`, `test_step_timing_counts.py`, `test_cli.py`,
  `pipelines/data/tests/test_overhead_verdict.py`.
- [x] Declared 2026-12-06, before any measurement:
  [`instrumentation-overhead-acceptance-v8`](instrumentation-overhead-protocol-v8.md) (v6's rules,
  budget and thresholds; attempt count from zero; per-attempt evidence of the timing objects).
  A proposal until the owner and the promotion-check owner approve it.
- [x] Measured 2026-12-06 on `rtx5070-laptop-wsl2`, attempt 2 of each accepted under
  `opt-contract-v2`: `agent-overhead-v3` +1.17%, `resource-sampling-overhead-v7` (Ollama)
  +1.71%, `resource-sampling-overhead-v8` (vLLM) +1.65%; attempts 1 kept
  ([record and verdicts](instrumentation-overhead/2026-12-06-protocol-v8/README.md)). Declared
  for `eval-contract-v9` as `overhead-evidence-v11` (`c486188`,
  `test_the_v11_declaration_accepts_protocol_v8s_three_measurements_for_eval_contract_v9`).
- [ ] Open: owner and promotion-check owner approval of the protocol, the measurements and
  `overhead-evidence-v11`; a protocol for a runner that takes both agent-runner-v7's step-task
  readings and these timings; CI.

### Live step timings on terminal step events (agent-runner-v8, ADR 0024) — 2026-12-06

Local branch `feature/live-step-timings` (not pushed). A train-only study of readings the runner
records but only wrote to `agent-evidence.json` found per-call model-server timings, test
subprocess timings and retrieval service timings were the strongest unused `cpu_sandbox`
evidence; live ingestion could not see them.

- [x] `live-contracts-v1` gains three optional, strict StepEvent objects, allowed only on an
  executed step's terminal event of the matching type: `model_call_timing` (Ollama token counts
  and durations in seconds, the two derived differences, the runner's request wall time, the
  request tick inside the step's execution, time to first output and to the last chunk),
  `test_run_timing` (test subprocess wall time, unittest's own elapsed time) and
  `retrieval_timing` (search wall and thread CPU time). Unreported values are null, never 0.
  Absent fields are omitted from dumps, so older events serialize exactly as before. Updated
  together: `agentwatch_sdk.live`, `api/openapi/live.json`, `@agentwatch/sdk` `live.ts`, the web
  read schema (`apps/web/lib/live-api-schema.ts`, optional fields), `docs/live-ingestion.md`,
  `docs/shared-event-contracts.md` and `services/agent/README.md`.
- [x] Worker: payloads are JSONB and idempotency compares whole payloads, so no migration was
  needed. Tests (`services/worker/tests/test_live_step_timings.py`, PostgreSQL): stored and
  returned timings; an exact retry adds nothing; another timing (or none) under the same
  `event_id` is `409`; a misplaced timing is `422` and rolls back the whole batch; a terminal
  event stored as an older worker wrote it (no keys) reads back unchanged and its exact retry is
  still idempotent.
- [x] `agentwatch_sdk.evidence_timings` builds the objects from the runner's evidence records,
  using only what the runner knows when the step ends (no vLLM trace-joined breakdown;
  malformed values null). `agent-runner-v8` computes a model call's request timing before its
  terminal event and sends each timing; `services/agent/tests/test_runner.py` asserts every
  terminal event's timing equals the mapping applied to the evidence the run wrote, and that a
  failed call carries only the runner's own values. v7 is reserved by the unmerged
  `feature/per-step-cpu-wait` (ADR 0023); merge order per-step-cpu-wait, then this branch.
- [x] Checks, 2026-12-06: `uv run ruff check .` clean; full `uv run pytest` in WSL Ubuntu with
  the dedicated test database `agentwatch_test_live_timings`: 5,382 passed, 3 failed, 32
  skipped (28 Docker isolation tests without `AGENTWATCH_TEST_DOCKER`, 4 held-out checks
  whose DVC data is not in the copy). Two failures are environment-only in a non-git copy
  (`test_sdk_wheel.py::test_manifest_matches_wheel`, `test_tasks.py::test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`;
  both fail the same way on unmodified `origin/main`); the third was a wrong case in the new
  test file, fixed, and the file then passed 44 of 44. Windows: `pnpm lint`, `pnpm typecheck`
  and `pnpm build` clean; `pnpm test` 753 of 756 (the 3 Windows-only `sdk-snippets` and
  `sdk-wheel` failures, also failing on `origin/main`).
- [x] Review fixes, 2026-12-06: a model request the run stopped waiting for (run limit) sends
  null `client_wall_seconds` and `time_to_last_chunk_seconds` (lower bounds, not the
  request's); a derived difference within the Ollama request timing's 1 µs tolerance below zero
  is 0, not null; a `run_tests` call cut short by the run limit carries its `test_run_timing`
  and records its evidence; each step's finish tick is taken before its timing is built, so the
  timing work stays outside the step's execution; vLLM usage stays out of the token keys (its
  prompt count is the whole prompt) and the docs now say so. Tests: `test_runner.py`,
  `test_steps.py`, `test_live_step_timings.py`. Checks: `uv run ruff check .` and
  `ruff format --check` clean; in WSL with `agentwatch_test_live_timings`, `services/agent/tests`
  plus the worker's live timing, contract, API and Ollama tests: 1,754 passed, 1 failed (the
  non-git-copy `test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`, also failing on
  `origin/main`). `api/openapi/live.json` regenerated (description only); TypeScript unchanged.
- [ ] Open: instrumentation overhead must be re-measured for `agent-runner-v8` under a declared
  protocol before any model trained on these inputs is promoted (needs GPU runs and the owner's
  go-ahead); no agent-runner-v8 run has been recorded against a live worker yet; CI.

### step-features-v5 from live step timings, steps-v1.7 and split-v9 (ADR 0025) — 2026-12-06

Local branch `feature/step-features-live-timings` (not pushed), on top of
`feature/live-step-timings` (ADR 0024). Merge order: `feature/per-step-cpu-wait`, then
`feature/live-step-timings`, then this branch.

- [x] `agentwatch_features.live_v5`: `step-features-v3` unchanged plus the 37 `ALL_noC` inputs of
  the 2026-12-06 study (model server 11, GPU 5, previous-step gap 1, test and retrieval
  sub-timings 8, host PSI 5, within-run ratios 7), null never zero for missing operands, zero
  denominators, inapplicable step types and zero medians; no v5 value, context wait or history
  for unexecuted and `other` steps; per-clock histories; bounded lineage (`context_sample_ids`,
  `history_step_count`, `history_sha256`); live waits (`open_bracket_step_ids`, the host PSI
  total stream strictly past the window); only wanted rows extended in a live pass. No input
  excluded. Tests: `packages/features/tests/test_live_features_v5.py`.
- [x] Serving: `MODEL_INPUTS_V5` (57) in `INPUTS_BY_FEATURE_VERSION`; a 57-input pair loads and
  is served with v5 rows, 18- and 20-input pairs unchanged; the worker reads the whole run's step
  events for v5 and audits the new lineage (`test_inputs.py`, `test_served_model_load.py`,
  `test_live_feature_join.py`, `test_attribution_store.py`, `test_attribution_record.py`). The
  web attribution view reads v5 records and refuses a v5 value or lineage on an unexecuted or
  `other` step (`attribution-view.test.ts`). The close audit flags a row whose history changed
  (an earlier submission ingested late, which agent-runner never sends; `test_attribution_store.py`).
  Held-out scoring joins rows of the scored pair's feature version (`test_held_out_rows.py`).
- [x] Dataset `steps-v1.7` (37 appended nullable FEATURE columns) with step timings backfilled
  from `agent-evidence.json` by the runner's own mapping (`agentwatch_data.timing_backfill`),
  labelled in each manifest's `step_timings`; decided by `configuration.runner_version`
  (agent-runner-v8 or later used as recorded, never overwritten; contradicting timings
  rejected); a refused backfilled step is left out of the history (`test_replay_rows.py`,
  `test_dataset_schema.py`). Opt-in: the defaults stay `steps-v1.5`, `step-features-v3` and
  `eval-contract-v7` (`make dataset DATASET_SCHEMA=steps-v1.7`; a test asserts the defaults
  belong together, `pipelines/model/tests/test_features.py`). `tests/contract/test_step_timing_features.py`
  shows backfilled and carried timings give the same v5 rows, and the worker computes the same
  rows and model inputs as the dataset builder.
- [x] `split-v9` (`split-assignment-v9.toml`) and `eval-contract-v9` (proposed; thresholds of
  `eval-contract-v7`, which stays live) (`test_split_v9.py`, `test_dataset_splits.py`).
- [x] Local release `steps-v1.7+66d9c40a59b0` (94,990 rows, 1,537 rejections, TFDV gate passed;
  `steps-v1.7.pbtxt` frozen from it) and `split-v9+08abb3e976ce`, verified programmatically to
  place exactly `split-v7+8f30a508bba3`'s groups, validation experiments, excluded runs, counts
  and train/validation rows (test by groups and counts only). Neither is versioned with DVC.
- [x] Exploratory training (`train_candidates --explore`, `training-v3+71c4dd58`, validation
  only): classifier iteration 68; on the identical 14,187 validation rows, against the `split-v7`
  champion: macro F1 0.926 (0.911), `cpu_sandbox` AP 0.885 (0.824), argmax `cpu_sandbox` R/P
  0.829/0.801 (0.799/0.727), recall at precision ≥ 0.70 (validation oracle) 0.906 (0.848). Full
  table and deviations from the study in ADR 0025.
- [x] Checks, 2026-12-06: `uv run ruff check .` clean; full `uv run pytest` in WSL Ubuntu with
  the dedicated test database `agentwatch_test_features_timings`: 5,521 passed, 2 failed, 32
  skipped (28 Docker isolation tests without `AGENTWATCH_TEST_DOCKER`, 4 held-out checks whose
  DVC data is not in the copy); both failures are environment-only in a non-git copy
  (`test_sdk_wheel.py::test_manifest_matches_wheel`,
  `test_tasks.py::test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`).
  `pipelines/validation/tests` 86 passed (TFDV 1.21.0); `pipelines/orchestration/tests` 95
  passed. Windows: `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; `pnpm test` 756 of 759
  (the 3 Windows-only `sdk-snippets` and `sdk-wheel` failures).
- [x] Review fixes, 2026-12-06 (ADR 0025, "Review fixes and value check"): defaults restored
  and v1.7/v5/v9 opt-in; held-out rows by the pair's feature version; strict host PSI total
  wait; per-clock history and bounded lineage; no v5 value or wait for unexecuted and `other`
  steps; only wanted rows extended (bisect peak stall, set of used readings); refused
  backfilled steps out of the history; backfill decided by `runner_version`; the web view
  refuses v5 values on unexecuted or `other` steps. Value check: `steps-v1.7` rebuilt from the
  same evidence with the changed code is the same `steps-v1.7+66d9c40a59b0` (same
  `rows_sha256`, 1,537 rejections); all 94,990 rows, 64,025 of them train and validation,
  equal NaN-aware in every column, so the release, split, candidate and validation table were
  not rebuilt. Checks: `uv run ruff check .` clean, `ruff format --check` on the 41 changed
  Python files clean; full `uv run pytest` (WSL, `agentwatch_test_features_timings`): 5,552
  passed, 2 failed, 32 skipped (the same two environment-only failures and the same skips as
  above); `pipelines/validation/tests` 90 passed; `pipelines/orchestration/tests` 95 passed.
  Windows: `pnpm lint`, `pnpm typecheck` and `pnpm build` clean; `pnpm test` 758 of 761 (the 3
  Windows-only `sdk-snippets` and `sdk-wheel` failures).
- [x] Merged `feature/live-step-timings` at `ccb5593` (abandoned requests, in-tolerance derived
  differences, run-limit test runs, earlier finish ticks), 2026-12-06. The recorded evidence has
  no abandoned request and no negative derived difference, so the rebuilt release is again
  `steps-v1.7+66d9c40a59b0` (same `rows_sha256`, 0 of 94,990 rows changed; TFDV gate passed),
  `split-v9+08abb3e976ce` re-verified against `split-v7+8f30a508bba3`, and a retrain with
  `train_candidates --explore` into a new directory chose iteration 68 with byte-identical model
  files and predictions; the validation table is unchanged (ADR 0025). Checks after the merge:
  `uv run ruff check .` clean, `ruff format --check` on the 48 changed Python files clean; full
  `uv run pytest` (WSL, `agentwatch_test_features_timings`): 5,558 passed, 2 failed (the same
  two environment-only failures), 32 skipped (28 Docker isolation, 4 held-out DVC data not
  pulled); `pipelines/validation/tests` 90 passed; `pipelines/orchestration/tests` 95 passed.
  No TypeScript or web file changed in the merge.
- [x] Combined branch `feature/cpu-contention-live-timings` (this branch merged with
  `feature/overhead-protocol-runner-v8`, `3f6e924`, `f94b85f`), 2026-12-06: full `uv run pytest`
  (WSL): 5,584 passed, 2 failed (the same two environment-only failures), 32 skipped; `pnpm
  test` failed only the 3 Windows-only `sdk-snippets` and `sdk-wheel` tests.
- [x] Test evaluation, 2026-12-06, the one Benoy authorised, at `c486188` after the evidence
  declarations (`overhead-evidence-v11`, the
  [latency declaration](attribution-latency/step-features-v5-pair-declaration.md), the
  [real-run check](real-run-checks/2026-12-06-step-features-v5/declaration.md)): macro F1 0.922
  (rules 0.210, `split-v7` pair 0.913), calibrated 0.920, MAE 0.0647, ECE 0.0023, abstention
  0.33%, bias check pass; `inference` recall 0.924 against the `split-v7` pair's 0.978. Ledger
  `test-split-uses-v3`; `split-v9` is development evidence
  ([record](model-evaluation/2026-12-06-step-features-v5/README.md)).
- [x] Real-pair latency, 2026-12-06 (identity `f3f65c8`): client p95 2.69 s over 203 steps,
  none never visible, `ready_not_promoted` throughout; one host deviation (Windows Settings app
  open, idle) reported ([record](attribution-latency/2026-12-06-step-features-v5-pair/README.md)).
  The final calibration with both evidence files passes all eleven `eval-contract-v9` gates
  (`blocks_promotion: false`, test predictions byte-identical).
- [x] Real-run check, 2026-12-06: **FAIL**. Live v5 rows, inputs and pair scoring 100% (a);
  clean steps predicted `cpu_sandbox` 0.0% (b, pass); 16-worker model-call and test steps
  predicted `cpu_sandbox` 86.0% against the `split-v7` pair's 90.1% on the same 659 steps (c,
  fail). Live latency median 0.28 s, timing coverage 100%, 0 rejected records
  ([record](real-run-checks/2026-12-06-step-features-v5/README.md)). The pair was therefore not
  registered, no `champion` change and no DVC push.
- [x] Post-hoc label-rule scoring of that check (`b4ee6e8`): 48 of the 51 16-worker model calls
  the v5 pair called `none` were not slowed under the label rule. A second real-run check,
  declared afterwards and disclosed as chosen after the first result (`a9a25ef`), scored both
  pairs against the label rule on fresh same-session baselines: **PASS** (`344789c`), v5
  `cpu_sandbox` recall / precision / F1 0.880 / 0.603 / 0.715 against the `split-v7` pair's
  0.852 / 0.595 / 0.701, clean false alarms 0%
  ([record](real-run-checks/2026-12-06-step-features-v5-label-rule/README.md)). The first
  check's FAIL stands as recorded.
- [x] A test split of new test tasks: `split-v10`, below.
- [ ] Open: owner acceptance of `eval-contract-v9`.

### split-v10: five fresh test tasks, split-v9's test groups retired (ADR 0026) — 2026-12-06

Local branch `feature/cpu-contention-live-timings` (not pushed). Decided by Benoy on 2026-12-06,
before any run of the five new tasks (commit `89cdf04`) was recorded.

- [x] `split-assignment-v10.toml` (`split-v10`, identifier `0ef40b71`): `split-v9` with
  `test_task_groups` = `fix-festival-days`, `fix-title-sort`, `fix-basket-default`,
  `fix-phone-digits`, `fix-timeout-units`, and a new `retired_task_groups` key naming `split-v9`'s
  five test task groups. Retired rows go to no split, held-out-method rows on them are left out
  rather than refused, and `split_v10_checks.retired_task_groups` counts rows and runs per retired
  group (slices count them as `excluded`). A retired group may not be a test group; only
  `split-v10` accepts the key, so `split-v9` and earlier are unchanged.
- [x] `eval-contract-v10` (`pipelines/model/evaluation-contract-v10.toml`, `proposed`,
  identifier `09a7ae79`): `eval-contract-v9` with only `version` and the split changed; every
  threshold unchanged. Kept beside the live `eval-contract-v7` (still the default) and the kept
  `eval-contract-v9`; selected with `EVALUATION_CONTRACT`. `overhead-evidence-v12`
  (`pipelines/model/overhead-evidence-v12.toml`) is `overhead-evidence-v11`'s three protocol v8
  verdicts for `eval-contract-v10`.
- [x] `PREFILL_TEST_TASK_GROUPS` is now the five new tasks, pinned to `split-assignment-v10.toml`
  by `services/agent/tests/test_experiment.py`; a flood on a retired group is refused.
- [x] Tests: `pipelines/data/tests/test_split_v10.py` (packaged assignment and contract, invalid
  assignments, retired rows in no split and counted, train and validation exactly `split-v9`'s
  without the new tasks and `split-v9`'s less their rows with them, test only the new tasks' rows,
  held-out methods on retired, new-test and training groups, `split-v9` retiring nothing, slices);
  `test_dataset_splits.py` (`split-v10` on a built `steps-v1.7` release: train and validation
  rows equal `split-v9`'s, empty test, retired counts, CLI line); `test_evidence_gates.py`
  (`overhead-evidence-v12`).
- [x] Checks, 2026-12-06 (WSL Ubuntu): `uv run ruff check .` clean; `uv run pytest pipelines/data
  pipelines/model services/agent/tests`: 3,636 passed, 11 skipped, 1 failed (the known
  environment-only `test_fixtures_are_lf_only_and_pinned_to_lf_on_checkout`, `git check-attr` in
  a worktree mounted from Windows).
- [x] Recorded the five new tasks, 2026-12-06, each batch declared before it ran:
  `replay-batch-20261206` (GPU Ollama, cgroup reader, 5 tasks × 12 conditions × 3 rounds = 180
  experiments, all `completed`; its first attempt stopped at a preflight-selection bug and is kept
  apart) and `prefill-batch-20261206` (vLLM prefill-flood, 20 experiments, all `completed`).
- [x] Release `steps-v1.7+53429e1e159d` (111,256 rows; TFDV gate passed) from the DVC v6 store
  plus the 200 experiments (1,134 entries; one store-wide replay identity check, 0 conflicts,
  because `add_experiment` re-reads the whole store per add). `split-v10+1412566426e7`: train and
  validation row-for-row `split-v9`'s (49,387 and 14,638), test 16,266 rows of the five new
  tasks only; the contract's held-out method count and the class minimums are met.
- [x] Held-out test evaluation, 2026-12-06, at `60de908`: the `step-features-v5` pair
  (byte-identical model files to the `split-v9` pair), macro F1 0.919 (rules 0.212), nine of
  nine quality gates pass, `cpu_sandbox` recall / precision / F1 0.871 / 0.780 / 0.823,
  `test_split_uses.evidence` `held_out`; ledger `test-split-uses-v4`
  ([record](model-evaluation/2026-12-06-step-features-v5-split-v10/README.md)).
- [x] Latency session under `eval-contract-v10` (identity `6bdceb1`): client p95 2.54 s over 203
  steps, none never visible ([record](attribution-latency/2026-12-06-step-features-v5-split-v10/README.md)).
- [x] Final calibration at `9d211bd` with `overhead-evidence-v12` and that report: all eleven
  gates pass, `blocks_promotion: false`, test predictions byte-identical. Registered with
  `register-model` (`registry-v2+63b9fa9b`): version 1, `champion`, eligible, bias pass.
- [x] DVC: `data/evidence.dvc` (38,080 files) and `data/datasets.dvc` (73 files) versioned and
  pushed; every file of the previous versions is kept unchanged.
- [ ] Open: owner and promotion-check owner acceptance of `eval-contract-v10`,
  `overhead-evidence-v12` and the declarations; PR CI.
- [ ] Open, separate task: `agentwatch_data.evidence.add_experiment` re-reads every stored
  experiment for each add (about one minute per experiment on a 900-entry store).

### Review fixes on PR #146 — 2026-12-07

A code review of the PR found five defects, fixed here with regression tests, and two docstring
claims, corrected. None changes a released row: the steps-v1.7 release rebuilt from the same
1,134 evidence entries with these fixes is byte-identical (`steps-v1.7+53429e1e159d`,
`steps.parquet` SHA-256 `b68334bd...`), so the split-v10 evaluation and the champion's evidence
are unchanged.

- [x] `timing_backfill`: only a `completed` or `failed` terminal event gets a backfilled timing,
  as agent-runner-v8 sends none on a cancelled step; a model call's request tick is kept only
  when its `stream_timing` names the step event's clock.
- [x] `runner`: a model call whose reply metrics cannot be read as a request timing still
  completes; the error is recorded as the call's `timing_error`.
- [x] step-features-v5 context features: a GPU or host PSI reading more than one second older
  than its feature's window is missing, never a stale value (`MAX_READING_AGE_NS`).
- [x] `sampling_overhead` (v7, v8): a sampled request's step is cancelled when a sampler or the
  cgroup read fails, so no step is left queued.
- [x] Docstrings: a live v5 pass computes the v3 rows of the whole run (one pass over the longest
  recorded run, 15 steps, takes under 10 ms); `overhead_verdict` does not check the step-timing
  counts, which the operator checks as the protocol v8 record does.
- [x] Checks (WSL Ubuntu): ruff check and format clean on the changed files; `pytest` of the
  agent runner, sampling overhead and step-timing tests, `packages/features`, the step-timing
  contract tests, the dataset split tests and `services/worker/tests`: 1,668 passed, 1 failed
  (`test_sdk_wheel.py::test_manifest_matches_wheel`: `built_from_commit` is `unknown` because
  the worktree's git metadata is a Windows path in WSL; unrelated to these changes).
- [ ] Not changed: one PR for the whole task, as the owner asked; the second real-run check's
  criterion stays as recorded in its README.

### AgentWatch logo and web test flakiness — 2026-12-07

- [x] The brand mark was replaced with the AgentWatch logo (#159, merged as `3cedbb1b`): an
  open-ring AW mark shown as the icon in the top bar and the sign-in card, and as the favicon.
  Checked at desktop width in the dark and the light theme. **Not checked:** mobile width, 200%
  zoom, and the favicon in a real browser tab.
- [ ] The web end-to-end suite has flaky tests (`apps/web/e2e/keyboard.spec.ts:94`,
  `live-run-page.spec.ts:160`, `home-live.spec.ts:159` and `:458`) that fail intermittently on
  unrelated changes; rerunning the failed job passes. Workaround: rerun. Open: a web-team
  follow-up to make them deterministic.

### Platform-admin Overview — 2026-12-05

Design: `docs/superpowers/specs/2026-12-05-admin-overview-design.md`. A new `/admin/overview` page,
first in the admin sub-navigation; `/admin` is still the enterprise list. It reads the Customer
health analysis and the first audit page only, so there is no worker or API change.

- [x] Summary figures, Needs attention (the worker's own "help" and "watch" judgements), Recent
  admin activity, a weekly runs-per-enterprise chart with an always-visible table, and the
  unassigned run counts. Unassigned runs are never added into the enterprise totals; "no baseline"
  is shown when last week had no run; each section says "could not be read" when the worker cannot
  answer, never an empty list or a zero. Verified by `tests/admin-overview-view.test.ts` and
  `tests/admin-overview-data.test.ts` (21), `e2e/admin-overview.spec.ts` (loaded, empty, analysis
  down), and the new Overview step in `e2e/auth-layout.spec.ts` ("the admin analyses fit …") at
  390, 768, 1280 px and 200% zoom, including the accessibility scan.
- [x] Local checks on this branch: `pnpm lint`, `pnpm typecheck`, `pnpm build` clean; `pnpm test`
  776 of 776; Playwright `admin-overview`, `admin-analysis` and `admin` specs 20 of 20.
- [x] The Overview was matched to the admin mockup (2026-12-05): title "Overview", a joined four-cell
  summary, Needs attention beside a sentence-style Recent admin activity feed, the weekly chart beside
  a Share of runs card. The weekly table moved under "Show the
  numbers". The mockup's period selector, daily chart and expired-invite and no-key counts are not
  built: the worker has no such data. Verified by `tests/admin-activity-view.test.ts`,
  `tests/admin-overview-view.test.ts` (824 of 824 unit tests), and `e2e/admin-overview.spec.ts` plus
  the layout and accessibility scan (134 of 134 `auth-chromium` and `auth-layout-*` tests).
- [x] The workspace page's scrollbar moved to the window's right edge (2026-12-05): on `fit` screens
  `<main>` grows into the frame's padding and takes it back inside, so the thin scrollbar no longer
  runs between the cards; a page with a rail is unchanged, and the empty rail column and gap are
  gone when there is no rail. Shared layout (`components/shell/app-shell.tsx`, all 21 pages). The
  full Playwright suite passed on this branch for the first time (274 of 274).
- [x] Unassigned history is no longer shown on the admin landing pages (2026-12-05): the owner expects
  every run to arrive through an SDK key, so the Unassigned history card on the Overview and the
  Unassigned section on `/admin` (Enterprises) are gone, with `unassigned-note.tsx` and the overview
  view-model's unassigned figures. Still available, unchanged: the Unassigned choice in the Runs and
  Home enterprise selector, and the Unassigned rows in Customer health and Server load, because
  history recorded before accounts existed stays in the worker. The overview totals still exclude it.
- [ ] Not measured: the page against a real worker with many enterprises (e2e uses the scripted
  fixture); the chart is weekly because the analysis is weekly, so there is no daily view.
- [ ] Still open: CI and review. The full Playwright suite was not run on this branch.

### Platform-admin Users and SDK keys pages — 2026-12-05

Design: `docs/superpowers/specs/2026-12-05-admin-users-and-keys-design.md`. Stacked on the Overview page
(`feature/admin-overview`), so it merges after it. No worker, API or database change.

- [x] `/admin/users`: every user from `GET /v1/admin/users` with enterprise, role, status and creation
  time; search and enterprise, role and status filters; read only (deactivate and password reset stay
  on the enterprise page, linked as Manage). `/admin/keys`: every key from the per-enterprise keys
  endpoint, read once per enterprise with at most 6 in flight; prefix only, creator email, last used
  ("Never used" when null), stale rule (active and never used or unused 30+ days); an enterprise whose
  keys cannot be read is listed and kept out of the totals, never counted as having zero keys.
- [x] The admin pages moved into the sidebar (2026-12-05): a signed-in platform admin's main navigation is
  the "Admin" group (Overview, Enterprises, Users, SDK keys, Data quality, Controls, Health, Audit log),
  then Settings. Health is one entry for Customer health and Server load, which link to each other.
  The workspace pages (Home, Runs, ...) are the members' sidebar. Model and DVC Registry and Reports and
  feedback are not listed: they have no page yet. The single "Admin" item and the
  pill row on every admin page are gone. Data quality and Controls are the workspace's existing pages,
  unchanged, listed in that group once there is a real sign-in (with web auth off they stay among the
  workspace pages and the group is absent). `/admin` is now titled "Enterprises". The workspace
  pages themselves are untouched. Verified by `tests/navigation.test.ts` and the admin,
  layout, home-live, accessibility and keyboard Playwright specs (80 of 80 plus the admin specs 45 of 45).
- [x] Enterprises, Users and SDK keys share one list layout (2026-12-06), taken from the owner's
  reference screenshot: a joined three-cell summary panel, status or role tabs with counts, a search and
  filter panel with a sort and quick filters, a Table / Cards switch, and a pager with rows per page
  (10, 25, 50, 100). Every figure is derived from the rows the worker returned: "Recording" is a last
  run inside 7 days (an enterprise with no run is "Never recorded", not zero), and "New ..." counts
  `created_at` per week over the last 12 weeks. The summary pieces are shared with the Overview. The
  Board view in the reference is not built. The Users role filter became tabs, the SDK keys status filter
  became tabs, and the summary lists are now regions. Verified by the new `tests/admin-list-page.test.ts`,
  `tests/admin-weekly-counts.test.ts`, `tests/admin-enterprise-list-view.test.ts` and sort tests
  (839 of 839 unit tests), new `e2e/admin-enterprises.spec.ts` and new steps in the Users and SDK keys
  specs; the `auth-chromium` and `auth-layout-*` projects 142 of 142 including the accessibility scan.
- [x] The Overview has richer charts (2026-12-06), drawn with Apache ECharts (ADR 0023, a new
  dependency, loaded on demand): the weekly runs chart is now a tooltip chart, and two new cards,
  "Activity by enterprise" (a heatmap of runs per week for the 12 busiest enterprises) and "How runs
  ended" (finished, failed and not finished per week, all enterprises together), read the same
  Customer health analysis. Each carries its numbers in a table under "Show the numbers". The Server
  load and Customer health charts are unchanged: their keyboard readouts have no ECharts equivalent.
  Verified by `tests/admin-chart-options.test.ts`, new grid and outcomes tests in
  `tests/admin-overview-view.test.ts` (858 unit tests) and a new step in `e2e/admin-overview.spec.ts`;
  `auth-chromium` and `auth-layout-*` for the Overview and layout specs 146 of 146 with the
  accessibility scan. Not verified: the charts in dark mode in a browser, and with a screen reader.
- [x] Health and the three lists have more charts, added beside the existing ones (2026-12-06, ADR 0023):
  Enterprises ("New enterprises per week", "When enterprises last recorded a run"), Users ("New users
  per week", "Users per enterprise"), SDK keys ("New keys per week", "When active keys were last used"),
  Health: Enterprises ("Companies by status" donut, "Time from creation to first run", "Companies
  recording each week") and Health: Our stack ("Last 7 days, hour by hour"). Bars print their values and
  every chart's numbers are also written out for a screen reader; the sparkline bars in the lists'
  summary cells were dropped because the new weekly charts replace them. No existing Server load or
  Customer health chart was changed. A company with no run, a key never used and an enterprise that
  never recorded are their own bars, never zero-length waits. Verified by `tests/admin-chart-data.test.ts`,
  `tests/admin-chart-options.test.ts` and chart steps in the four admin Playwright specs. Not verified:
  with a screen reader, and in dark mode on these pages.
- [x] The admin charts were restyled (2026-12-06): gradient fills, rounded caps, faint dashed grid lines,
  a frosted tooltip, a donut with rounded ends and the total in its middle, a smooth glowing line with a
  soft fill, and a short staggered entrance (cards rise in one after another). The reference repo
  (oncosys-cohort-studio) draws its own SVG and canvas and animates with GSAP; this keeps ECharts and
  uses its animation and CSS, so no dependency was added. Colour tokens are read through the browser so
  a token written as `oklch(...)` still blends. The Playwright config now sets `reducedMotion: "reduce"`
  so screenshots, scans and geometry checks never meet a half-played entrance. Verified by
  `tests/admin-chart-options.test.ts` (871 unit tests in all) and the chart, admin and layout Playwright
  specs, 150 of 150. Not verified: animation timing on a slow device, and dark mode on every chart.
- [x] New enterprises are onboarded one chapter at a time (2026-12-06), design in
  `docs/superpowers/specs/2026-12-06-enterprise-onboarding-design.md`. The worker gained migration
  `0010_enterprise_profile.sql` (additive; one table, droppable), `GET` and `PUT
  /v1/admin/enterprises/{id}/profile` (a stale `expected_updated_at` is refused with 409), an optional
  `profile` on `POST /v1/admin/enterprises` (stored in the same transaction, so a profile that cannot be
  stored creates nothing), `declared_gpu_count` and `declared_node_count` on the enterprise list, audit
  events that name changed sections only, and a 64 KiB body cap for those routes; `api/openapi/identity.json`
  is regenerated. The web app has `/admin/enterprises/new` (a storyboard of six chapters with a live card,
  a draft kept in this browser, review, and one-time invite links), a "Declared profile" section on the
  enterprise page and a Declared GPUs column and chart on the list. The profile is declared by an admin,
  labelled so, and never mixed with measured data; a field left out is "not provided", never zero.
  Verified: worker `pytest` against a disposable PostgreSQL (`services/worker/tests/test_enterprise_profile.py`,
  the migration list, the contract export and body caps; 1,169 passed, 2 skipped), `ruff check`, web unit tests
  (`enterprise-draft`, `enterprise-profile-view`, the create action) and the new `e2e/admin-onboarding.spec.ts`.
- [ ] Not built: enforcing any limit
  in the worker, and reading GPU inventory from customer systems.
- [x] The two Health halves fit the window and the admin pages are smaller (2026-12-06). On a screen that
  fits the page to the window, no Health tab scrolls the page: panels scroll inside themselves (each scroller
  is a keyboard tab stop). The Server load views gained a "Time of day" tab. Platform-admin pages now read at
  one step smaller, set once in `app/globals.css` from a marker the admin layout renders (spacing, type scale
  and radii; the sidebar and top bar shrink with them). Words moved behind an "i" and icons added: tab and
  section icons, service-check and Google Cloud icons with the measured figure beside them, funnel step icons,
  figure icons, chart notes and panel explanations (also written for screen readers, not removed), and
  slimmer chart cards on Enterprises, Users and SDK keys. Verified by the no-page-scroll Playwright test at
  1440 by 900 and by measuring all eight tabs at 1280 by 800, 1440 by 900 and 1920 by 1080 (no overflow).
- [x] The local demo has no sign-in step (2026-12-06): `apps/web/e2e/demo.sh start` puts a small proxy
  (`e2e/demo-autologin-proxy.ts`, 127.0.0.1 only, never started by the tests) in front of the web server
  that gives every request the scripted worker's synthetic admin session and redirects `/login` to the
  console. The app and its auth code are unchanged, and the token is accepted only by the scripted
  worker. `DEMO_AUTOLOGIN=0` turns it off to try the sign-in page. Checked with curl (no cookie, a stale
  cookie, `/login`) and in the Zen tab.
- [x] Health has two sections, Enterprises and Our stack (2026-12-06), design in
  `docs/superpowers/specs/2026-12-06-admin-health-stack-design.md`. Our stack (`/admin/load`) now
  leads with service checks measured by the web server when the page loads: the worker's `/healthz`
  (with the elapsed time, monotonic clock, 3 s limit), `/readyz` (database reachable; a 503 is "Not
  reachable", and an unanswered API leaves the database "Unknown"), and the time of the last stored
  report (shown, not judged). The Server load views follow unchanged. The sidebar's Health item is now
  also active on `/admin/load` (a path in `alsoActiveUnder` was ignored for non-exact items). Verified
  by `tests/stack-probe.test.ts`, `tests/admin-stack-health.test.ts` (850 of 850 unit tests) and new
  steps in `e2e/admin-analysis.spec.ts`; the scripted worker now answers `/healthz` and `/readyz`.
- [x] Our stack probes only the worker's `/readyz` (2026-12-08): Cloud Run reserves `/healthz` and answers
  404 from its front end, so the earlier `/healthz` probe would always have shown a deployed worker as
  down. One request now feeds both rows (the API "Answering" on a 200 or the worker's own 503, with
  "reports itself not ready"; the database "Reachable" or "Not reachable"); a platform 404 or a 503
  without the worker's body is "Answering with an error" and the database "Unknown". Verified by
  `tests/stack-probe.test.ts`, `tests/admin-stack-health.test.ts` and `e2e/admin-analysis.spec.ts`;
  not yet checked against a deployed `run.app` worker.
- [x] Admin Overview tidied (2026-12-08, branch `feature/tidy-admin-overview`): the summary is three cells
  (the fourth, "Needs attention", repeated the list below it, which now shows its count); the Enterprises
  cell lists only the health states that have an enterprise, as a legend with the tone's colour, and
  "Suspended" only when it is above 0; "Share of runs" names enterprises with a share of exactly 0 in one
  sentence instead of bars (a share that could not be worked out keeps its row); the two top cards are as
  tall as their own content; and the audit feed reads `enterprise.profile_created` / `_updated` as
  sentences with their sections as words (any other action and any detail in an unexpected shape keep
  the worker's text). Verified by `tests/admin-activity-view.test.ts`, `e2e/admin-overview.spec.ts` (6),
  the admin layout and accessibility case at 390, 768, 1280 and 200% zoom, and a browser pass at 1440 px;
  no measurement, query or data source changed.
- [ ] Google Cloud metrics on Our stack (2026-12-08, branch `feature/stack-cloud-monitoring`, **implemented
  locally, NOT verified live**): the "Google Cloud" panel now reads Cloud Monitoring
  (`projects.timeSeries.list`, last 15 minutes, one 900 s alignment period) with the Cloud Run metadata
  server's token, for `agentwatch-web`, `agentwatch-worker`, `agentwatch-worker-candidate` (requests, 5xx
  count, latency / CPU / memory 95th percentile, peak active and idle instances) and Cloud SQL
  `agentwatch-db` (mean CPU, memory, disk, peak connections). States are distinct: figures, no data in
  the last 15 minutes (not zero), permission denied (HTTP 403, names `roles/monitoring.viewer`),
  unavailable (timeout, error, malformed body), and not connected off Cloud Run. No threshold is applied.
  Design: [ADR 0031](adr/0031-cloud-monitoring-over-rest-for-our-stack.md); operator steps in
  [Cloud Run deployment](cloud-run-deployment.md#google-cloud-metrics-on-the-our-stack-page). Verified by
  `tests/gcp-monitoring.test.ts`, `tests/cloud-stack-view.test.ts`, `tests/admin-stack-health.test.ts` (fake
  `fetch`, no network), the updated `e2e/admin-analysis.spec.ts` (off-Cloud-Run state) and
  `deploy/gcp/tests/test_bootstrap.py` (the new binding). **Not verified:** any call against real Cloud
  Monitoring (the aggregation pairs and filter functions are from the API reference), the layout with
  real figures, and the IAM grant, which the owner has not run (`gcloud projects add-iam-policy-binding
  agentwatch-512815 ... --role=roles/monitoring.viewer` for `agentwatch-run`). Live verification needs
  that grant and a web deploy. The Go control plane is not probed.
- [ ] Landing page at the root address (2026-12-08, branch `feature/landing-page`, **implemented locally,
  NOT deployed, Chromium only**): a visitor without a session who opens `/` sees an animated landing page
  (the proxy serves `/welcome` there; the address stays `/`); a signed-in member and web auth off still get
  the app. It shows a night or morning campus (follows the app theme) in four parallax layers with agents
  walking and queueing, one run split into queue wait, execution and unmeasured time, a pinned
  "follow one run" scene, the measurement principles and the first-run steps. The page is static, shows no
  recorded data, and its chart is labelled as illustrative. Motion is CSS scroll-driven animation only
  where supported and not reduced. Design: [ADR 0032](adr/0032-landing-page-at-the-root.md). The web deploy
  check changed with it: `GET /` must answer 200 with the landing page and `GET /runs` the 307 to `/login`.
  Verified by `tests/proxy.test.ts`, `deploy/web-deploy/tests` (121), `e2e/landing.spec.ts`, the landing
  case in `e2e/auth-layout.spec.ts` (390, 768, 1280 and 200% zoom, dark and light, axe with no serious
  finding) and a browser pass of the page at 1440 and 390 px. **Not verified:** Safari and Firefox, the
  deployed page, and the first real run of the changed deploy check.
- [x] Every admin page shares one density (2026-12-06), scaled down to the owner's reference: 24 px page
  titles and 14 px subtitles, 40 px controls, 32 px quick filters, underlined tabs, smaller summary
  figures and panel titles. It is opt-in (`compact` on `PageHeader`, `PanelHeader`, `FilterSelect` and
  `TabbedView`, `density="compact"` on the summary panel, a new `underline` tab style), so the enterprise
  pages keep their size. `auth-chromium` and `auth-layout-*` 142 of 142 after the change.
- [x] Verified by `tests/admin-users-data.test.ts`, `tests/admin-users-view.test.ts` (21),
  `tests/admin-keys-data.test.ts`, `tests/admin-keys-view.test.ts` (22), `e2e/admin-users.spec.ts`,
  `e2e/admin-keys.spec.ts`, and the new steps in `e2e/auth-layout.spec.ts` at 390, 768, 1280 px and 200%
  zoom with the accessibility scan. Local: `pnpm lint`, `pnpm typecheck`, `pnpm build` clean;
  `pnpm test` 819 of 819; the five admin Playwright specs 32 of 32 and the admin layout specs 12 of 12.
- [ ] Not verified: the "users unavailable" and "one enterprise's keys unavailable" states in the browser
  (the scripted worker has no control to fail them; unit-tested only); the 30-day idle key path in the
  browser (the scripted worker never records a key as used); SDK keys' table is 59 px wider than its
  scroll region at 1280 px, so its last column scrolls inside the labelled region.
- [ ] Not built, no backend yet: Model and DVC registry, Reports and feedback, tenant-scoped Controls,
  Experiments and roles. Each needs its own design.
- [ ] Still open: CI and review.

### Enterprise pages: charts and motion (in progress)

- [x] Home, Runs and a run's Summary tab have charts (2026-12-06), drawn with the same ECharts setup as the
  admin console; the 3D campus on Home is unchanged. Home shows six counts (runs, completed, failed, in
  progress, failure share, queue share) that count up, a "How runs ended" ring, runs per model, and where
  step time goes, from the Home overview the page already loaded (`lib/live-home-rail.ts`). Runs shows runs
  per day, split done / need attention / in progress, for the runs that match the filters
  (`lib/runs-trend.ts`). A run's Summary tab shows queue and execution seconds per step and steps by type
  (`lib/run-step-charts.ts`). A timing the worker did not measure is left out and counted in a note, never
  drawn as zero; every chart's numbers are also written as text.
- [x] Verified by `tests/live-home-rail.test.ts` (5), `tests/runs-trend.test.ts` (4),
  `tests/run-step-charts.test.ts` (3), and the existing `e2e/home-live.spec.ts`, `e2e/auth-layout.spec.ts`
  (390, 768, 1280 px and 200% zoom with the accessibility scan), `e2e/a11y.spec.ts`, `e2e/runs-filters.spec.ts`,
  `e2e/run-evidence.spec.ts`, `e2e/keyboard.spec.ts`, `e2e/large-runs.spec.ts`. Local: `pnpm lint`,
  `pnpm typecheck` clean; `pnpm test` 903 of 903; those Playwright specs 124 of 124.
- [ ] Not verified: the new charts have no Playwright assertions of their own (the existing specs only prove
  the pages still fit and pass the accessibility scan); the Home rail was checked by screenshot at
  1440 x 900 only.
- [x] Data quality, Controls, Experiments and an admin's Settings are drawn at the admin scale like the
  `/admin` pages (2026-12-06): they live outside `/admin`, so each renders `AdminPageMarker`; a member's
  Settings is not scaled. Verified by screenshot at 1440 x 900 and by `e2e/concurrency-controls.spec.ts`,
  `e2e/a11y.spec.ts`, `e2e/auth-layout.spec.ts`, `e2e/responsive.spec.ts`, `e2e/keyboard.spec.ts`,
  `e2e/long-labels.spec.ts`, `e2e/admin.spec.ts`, `e2e/auth.spec.ts`, `e2e/sdk.spec.ts` (121 of 121).
- [x] The Enterprises, Users and SDK keys pages show the summary and two or three compact charts in one row
  (2026-12-06) instead of a summary strip over a row of charts: the summary's two cells stack on the left
  (`ListTopRow`, `SummaryPanel columns={1}`), the weekly and recency charts sit beside it, and the separate
  "New ..." count cell is gone (the count is in the weekly chart's note). Below 1280 px the summary takes its
  own row. A bar with no value prints no "0" in the compact charts. Verified by
  `e2e/admin-enterprises.spec.ts` (same-row check), `e2e/admin-users.spec.ts`, `e2e/admin-keys.spec.ts`,
  `e2e/auth-layout.spec.ts` and `e2e/a11y.spec.ts` (78 of 78). Also fixed: the "Last report received"
  chip on Health: Our stack overflowed the page by 1 px at 768 px when its text was "under a minute ago".
- [x] On a screen at least 1280 x 760 px the Enterprises, Users and SDK keys pages no longer scroll as a page
  (2026-12-06): the header, summary row, tabs, search and pager keep their height and the table takes
  the rest and scrolls inside itself under a header that stays put (the Cards view scrolls the same way).
  On a smaller screen the page scrolls as before. Verified by a new large-screen test in
  `e2e/admin-enterprises.spec.ts` (page and `main` do not scroll, table taller than 250 px, pager right
  under it) and by a 40-row check in the browser on Enterprises and Users (only the table scrolled);
  the same specs as above pass (96 of 96). Not checked in the browser: the SDK keys table with rows (the
  scripted demo has no keys) and the Cards view at this size.
- [x] Controls (2026-12-06) has a status strip (status and Read again, model-request limit, test-job limit,
  version), the limits form on the left, and the details and a scrolling version history on the right; on
  a screen at least 1280 x 760 px the page does not scroll. Its subtitle now says it is a platform setting
  for AgentWatch's own test runner, not an enterprise control. The local demo's scripted worker gained an
  in-memory policy API (`e2e/fixture-policy.ts`, demo only, synthetic, resets on restart), so the page reads
  instead of showing "Unavailable". Verified by the existing `e2e/concurrency-controls.spec.ts` and
  `e2e/run-policy.spec.ts` (unchanged, passing), and by a new step in `e2e/auth-layout.spec.ts` that checks
  the page fits and passes the accessibility scan at 390, 768, 1280 px and 200% zoom with the policy
  unavailable. Not scanned for accessibility: the page with a policy read (checked by screenshot at 1440
  x 900 and for sideways overflow at 390, 768 and 1280 px only).
- [x] Health: Our stack tells its story with pictures first (2026-12-06). The service checks are tiles with
  a pulsing status dot, one pill says whether the stack is answering, and Google Cloud is two dashed
  "Not connected" tiles. Under them four tiles show what the server stored (reports with a per-day bar
  strip, the busiest minute against a typical one, the top sender's share, the stored size and sample share).
  The sentences these replace, and the "volume, not strain" caveat, sit behind an "i" and are still in the page
  for screen readers; the hour chart names its busiest hour on the line (`markPoint`). Every figure is one the
  views already held; nothing new is measured. Verified by `e2e/admin-analysis.spec.ts` (updated: the
  headline and caveat are now checked as present, the story tiles as visible), `e2e/auth-layout.spec.ts`,
  `e2e/a11y.spec.ts`, `e2e/admin.spec.ts`, `e2e/analysis.spec.ts`, `e2e/responsive.spec.ts` (94 of 94) and by
  screenshots of all four tabs at 1440 x 900 (the page does not scroll). Not redesigned: the Enterprises tab
  of Health.
- [x] Every platform-admin page title is the same size (2026-12-06): 20.8 px with a 12.5 px subtitle, the
  SDK keys size, measured on Overview, Enterprises, Users, SDK keys, Health, Audit log, Data quality,
  Controls, Experiments and an admin's Settings. One rule in `app/globals.css` sets it for any
  `PageHeader` under the admin scale (the header marks its title and subtitle with `data-slot`), and the
  scope line under a title now follows `compact` too. Verified by those measurements in the browser and by
  134 of 134 admin, layout and accessibility specs. Not measured: the enterprise detail and New enterprise
  pages (they already pass `compact`).
- [x] Health: Our stack, Time of day (2026-12-06) has larger rounded cells (40 px tall) that print their
  count when they have reports (for example "90K"), and under the grid a strip of bars adds the days together by
  hour of day, so a few days still show when reports tend to arrive; the legend and the keyboard readout share
  one footer. The grid is still one tab stop read by the arrow keys, and the hour-of-day totals are also written
  for screen readers. Verified by screenshots in light and dark at 1440 x 900 (columns of the grid, the axis and
  the bars line up) and by 82 of 82 `e2e/admin-analysis.spec.ts`, `e2e/auth-layout.spec.ts`,
  `e2e/a11y.spec.ts`, `e2e/responsive.spec.ts` and `e2e/keyboard.spec.ts` checks. Not checked: the tab at
  390 px by eye (the grid scrolls sideways inside its labelled region there, and the layout specs pass).
- [x] The enterprise page is redesigned and has advanced controls (2026-12-06). Header with a copy-ID chip,
  one row of figures (status with Suspend or Reactivate, runs, users, active keys, declared GPUs), tabs for
  Users, SDK keys, Recent runs and the whole Declared profile, and a side column with a short declared
  profile and the invite form. On a screen at least 1280 x 760 px the page does not scroll; the lists scroll
  inside their tab. New controls: search and Active / Deactivated and Active / Revoked filters on the users and
  keys; tick rows and Deactivate, Reactivate or Revoke them together (one after another, a failure is named and
  never stops the rest, `lib/bulk-run.ts`); and **Edit profile**, a drawer with the new-enterprise chapters that
  saves through the existing `PUT /v1/admin/enterprises/{id}/profile` with the time the editor read it, so a save
  over another admin's newer one is refused and says so (`saveEnterpriseProfileAction`, `profileToDraft`,
  `checkedProfileEdit`). A profile that cannot be read cannot be edited. The profile stays declared, not measured,
  and its limits are still not enforced. Verified by `tests/bulk-run.test.ts` (4), new cases in
  `tests/enterprise-draft.test.ts` and `tests/admin-actions.test.ts`, the new `e2e/admin-enterprise-controls.spec.ts`
  (6: search and filters, bulk deactivate and reactivate, bulk revoke, add and edit with validation, the stale-save
  refusal, no page scroll at 1440 x 900, and an accessibility scan with the bulk bar and the editor open), the
  specs updated for the tabs, and the full Playwright suite (306 of 306; the one `✘` is the declared F04
  `test.fail()`). The scan also found "optional" tags at contrast 4.45; they now use the muted ink. Unit tests
  914 of 914. Not verified: a bulk batch that partly fails (unit-tested only; the scripted worker cannot fail one
  user of several), dark mode and phone width of the page by eye, and the editor against a real worker with two
  admins.
- [x] The local demo has an enterprise sign-in bypass like the admin one (2026-12-06): `e2e/demo.sh start` also
  serves 127.0.0.1:3398, signed in as `demo.member@acme.test`, a member of Acme Research with a fixed synthetic
  session in the scripted worker (`FIXTURE_DEV_SESSION=1` only; the tests never set it), and seeds 28 synthetic runs
  and a declared profile (`e2e/demo-seed.ts`; made-up data, gone when the demo's worker restarts). 3198 is still the
  admin. Checked by signing in on both ports (member lands on Home with the member sidebar, admin on Overview; the
  member gets a 404 on `/admin/overview`) and by `e2e/auth.spec.ts` and the new controls spec passing unchanged.
- [x] The enterprise pages follow the admin rules (2026-12-06). Every page title and subtitle is 20.8 px and 12.5 px
  (one rule in `app/globals.css` with fixed sizes, so it holds with and without the admin scale; measured on Home,
  Runs, Analysis, Compare, Live, a run and Settings). The summary and its chart(s) share one row on Runs and on a run's
  Summary tab (`StatStrip stacked` with `ListTopRow`), and the Analysis summary cards are shorter. The dataset Home
  (the admin's "All enterprises" Home, which I had not restyled) now has the live Home's layout: the 3D campus beside
  a rail of six figures (runs, measured steps, passed, failed, largest slowdown, host telemetry as a share of steps) and
  the run-outcome ring, call-type and excess-wait bars, replacing the callouts over the scene and the evidence panel
  (`lib/model-overview-rail.ts`, `components/pages/home/model-overview-rail.tsx`); a figure that cannot be computed is
  "not measured", never zero. Verified by `tests/model-overview-rail.test.ts` (5), unit tests 919 of 919, the full
  Playwright suite (306 of 306, F04 `test.fail()` aside) and screenshots of the dataset Home in light and dark at 1440 x 900
  (page does not scroll). Observed once and not reproduced in nine reruns: `keyboard.spec.ts` "the skip link is the first
  stop" failed on a cold start. Not checked by eye: the new rows at phone width, and the dataset Home with the assistant
  collapsed.
- [x] The Runs page summary is one row of tiles the size of the filter tiles above it (48 px tall): the four counts
  and a runs-per-day strip of stacked bars (done, needs attention, in progress), replacing the strip over a chart
  (`components/pages/runs/runs-summary-row.tsx`; the counts and the chart's numbers are also text). Verified by
  `e2e/runs-filters.spec.ts`, `e2e/large-runs.spec.ts` and `e2e/a11y.spec.ts` (30 of 30; only these were run for this
  change) and by screenshots in light and dark at 1440 x 900. Not checked by eye at phone width.
- [x] A tab bar with a single tab is not drawn (2026-12-06): the Runs page showed an "All runs 28" bar that only repeated
  the count above it; `TabbedView` now renders a lone tab's content without the bar or a tab panel. Verified by
  `e2e/runs-filters.spec.ts`, `e2e/compare-runs.spec.ts`, `e2e/large-runs.spec.ts`, `e2e/a11y.spec.ts`,
  `e2e/keyboard.spec.ts` and `e2e/responsive.spec.ts` (50 of 50, F04 `test.fail()` aside).
- [ ] Known limit, found 2026-12-06: the one-screen layout (`fit:`, pages do not scroll, only tables do) needs a window of at
  least 1280 x 760 px (`app/design-system.css`). In a smaller window every page stacks and the page scrolls. Lowering the
  threshold to 1024 x 640 was tried and reverted: the layouts that use `xl:` columns (the run detail, the enterprise page,
  Health, Runs) overlap or squeeze below 1280 px, so a smaller window needs those pages reworked first.
- [x] The enterprise Home has the research Overview's campus layout, and every enterprise page has the Investigation
  Assistant (2026-12-06). Home: the title block, then the 3D campus with three callouts over it (run outcomes, failure
  share, queue share; the lower two give way on a window shorter than 800 / 896 px) and a "Run evidence" panel
  overlapping its foot (runs per model or steps by type, how runs ended, where step time goes), with the detail panels
  below inside the page's own column. The assistant sits in the shared frame (`components/shell/member-assistant.tsx`),
  so every member page has it and it keeps its state between pages: open on Home from 1440 px, a slim tab on other
  pages and in a narrower window, and an opened or closed choice holds. The admin's dataset Home is as it was (I
  restyled it by mistake first, then restored it). **Access change:** `/api/assistant` was admin-only because its tools
  read the research dataset and saved history; it is now open to any signed-in session, and the server (never the
  request) picks the scope from the session role. A member's scope has two tools only (`search_runs`, `get_run`),
  reads only the live runs the worker returns for their own enterprise (`enterpriseSources`), never the dataset, import
  map or saved history, and uses an enterprise system prompt; a member's chat is told to ask their administrator rather
  than which server settings to change. Verified by new unit tests in `tests/assistant.test.ts` (sources that throw if
  the dataset or saved history is read, platform arguments and tools refused for a member, a short run id resolves
  only against their own runs, the endpoint receives the enterprise prompt and two tools) and an updated
  `tests/guard-coverage.test.ts` (the route must stay session-guarded and take its scope from the role), the new
  `e2e/member-assistant.spec.ts` (present on every page, open on Home and a tab elsewhere, choice persists, no operator
  text for a member, route answers a member and 401s a signed-out visitor, admin pages unchanged), `e2e/home-live.spec.ts`
  and the enterprise Home layout checks at 1280 and 390 px; unit tests 920 of 920. **Not verified:** the member assistant
  against a real model endpoint (only a fake one; the demo has none configured, so the chat box is off), the pages with
  the assistant open at widths below 1440 px, and the full Playwright suite after this change (only the specs above were
  run).
- [x] The local demo seeds its data again whenever its worker restarts (`e2e/demo-api.sh`, run under the restart loop;
  the restart loop now logs each exit status), so the demo no longer shows an empty enterprise after a restart.
- [x] `e2e/demo.sh` keeps each server running (restart loop), serves `next dev` with hot reload by default
  (`DEMO_MODE=prod` for the production build), and the auth Playwright suite moved to ports 3197 and 8197 so
  running it no longer takes over the demo's 3198 and 8198.
- [ ] Not built yet: the Live feed page, Analysis and Compare charts, and a Members page (needs a worker route
  that lists the caller's own enterprise's members).
- [ ] Not measured: the page against a real worker with many enterprises (e2e uses the scripted
  fixture); the chart is weekly because the analysis is weekly, so there is no daily view.
- [ ] Still open: CI and review of the Overview work, now on main as #144.
- [x] 2026-12-07: `LiveClient()` reads the worker address from `AGENTWATCH_API_URL` when `base_url` is not passed
  (the argument wins; no default; blank counts as unset) and refuses a URL that is not http(s) or that carries a
  username, password, query or fragment, without echoing it; tests in `services/worker/tests/test_sdk_client.py`
  (no network), and the submission guide's `verify_inference.py` re-run against a throwaway local worker. The
  TypeScript SDK has only types, no client, so it is unchanged. Not verified: PostgreSQL-backed SDK tests in that file
  (skipped without `AGENTWATCH_TEST_DATABASE_URL`).
- [x] 2026-12-08: an enterprise member's Compare page compares two of their enterprise's own live runs
  (`apps/web/lib/live-compare.ts`, `live-compare-load-core.ts`; the saved-run page and its worker access rules are
  unchanged). The compatibility check covers what a live run records (task, model label, configuration digest, steps
  recorded); a differing setting withholds every difference, an omitted model label is unknown, and an unfinished
  step or run has no timing rather than 0. 15 new unit tests in `apps/web/tests/live-compare.test.ts` use synthetic
  snapshots parsed through the live schema. Checked in a browser as the Acme Demo member against a local worker with
  recorded SDK-example runs, at about 1280 px and 390 px (no horizontal overflow).
- [ ] Not verified for member Compare: 768 px, 1440 px and 200% zoom, keyboard use and the run pickers' screen reader
  labels, a Playwright spec (the existing `compare-runs.spec.ts` covers only saved runs), the concurrency policy each
  live run ran under (not compared), and the Runs page selection (still saved runs only; members pick runs on Compare).
