# Live run page first render: plan

Status: plan, written 2026-11-29 on branch `fix/live-run-page-first-render` (draft PR #116).
Updated the same day for Benoy's review. Follow-up from F04 phase 2 (PR #112, merged).
Progress: the CI budget job (see "CI measurement") was written on 2026-11-29 in its own PR
(see #117), because GitHub can trigger a manual workflow only from the default branch. It
reaches this branch through `main`. On 2026-11-29, before any measurement, the measurement
design changed for Benoy's review of #117: ABBA run order, the judge checked as an identical
input and run from the merge base, at most 10 runs, and an A/A run for the noise floor.
The development-machine "before" numbers and the profile (plan step 1) were taken on
2026-11-29; see "Before numbers and profile". The changes and their development-machine
results, from 2026-11-29 to 2026-11-30, are in "Changes and results". #117 is merged. The
CI A/A run and the CI before/after run were run on 2026-12-01: criterion 1 was missed and
criterion 2 was not worse (see "CI results"). Decisions from Benoy's review of #116 at
`c0945a7` are in "Decisions". On 2026-12-01, before any further CI run, the next
before/after run was set to 7 runs per side (decision 4).

## Problem

A live run's page (`/runs/{id}?tab=timeline`) with a large run takes too long to show its first
tab. The run is synthetic: 2,000 steps, 10,000 records and 5,000 samples. The budget was declared
before the first measurement and is not loosened. It counts from navigation start until the
Timeline shows all 2,000 steps, so every record has been read.

| Where | First tab visible | Budget |
| --- | --- | --- |
| CI (required `javascript` check at `6b80a42`) | 15,078 ms | 5,000 ms |
| Development machine (`pnpm test:budgets`, 2026-11-26) | 4,414 ms (3.4–4.5 s across runs) | 5,000 ms |

`/live` reads the same run and was 5,329 ms on CI and 2,291 ms on the development machine.
On a live run's page the Timeline tab is open while the records arrive; on `/live` it is not.

## What the code does now (read on `main` at `5680817`)

Benoy checked this section against `main` in his review of #116.

- **About 40 reads, one after another.** The live API returns at most 256 records per read
  (`LIVE_RECORD_PAGE_LIMIT` in `lib/live-api.ts`, from the live contract). While more pages
  remain, `nextPollDelayMs` returns 0, so `useRunFeed` reads again at once.
- **Each read is validated twice.** The browser asks `/api/live/runs/{id}`, which validates the
  live API's response; the browser then validates the route's response with the same schema.
- **Each read rebuilds everything from all records so far.** `applySnapshot` appends the page,
  and `reconcileDispositions` maps every record and can change records that arrived earlier.
  `useLiveRun` then runs `liveFeedRun` over every record: `wallSteps` parses every step event
  again with zod, and `liveSampleSeries` rebuilds every series. Across 40 reads that is about
  200,000 record visits and 100,000 step-event parses, against 10,000 if each record were
  handled once.
- **The open Timeline redraws each time.** `wallTimeline` and the shared `TimelineChart` build
  and lay out a chart that grows to 2,000 visible rows, about 40 times.
- **Before any of this, the server render loads saved history the page doesn't use.**
  `lib/run-load.ts` reads one record to confirm the run, then loads up to 100 saved runs
  (`loadExperiments`). On a live run's page `RunDetailPage` uses that data only for saved
  runs: the source label and the warnings.

`useRunFeed` and `useLiveRun` also feed `/live`, so a change here affects that page too,
including the Attribution tab next to the live tabs.

How the 15 s splits between these costs hasn't been measured. Rebuilding everything on each
read and redrawing the visible chart are the leading suspects, because the visible Timeline is
the main difference between this page and `/live`.

## Before numbers and profile (development machine, 2026-11-29)

### Before

These were taken with `pnpm test:budgets` before any code change, on branch commit `d4d3cb4`,
whose app code is `main`'s (`f3a5d89`). The machine is an Apple M4 with 10 logical CPUs,
running Node 25.8.0. There were 3 runs, one after another, and every run is listed.

| Page | Measurement | Budget (ms) | Runs (ms) | Median (ms) |
| --- | --- | --- | --- | --- |
| `/runs` | first tab visible | 5,000 | 329, 321, 344 | 329 |
| `/runs` | switch to Compare selection tab | 1,000 | 46, 53, 55 | 53 |
| `/live` | first tab visible (all records read) | 5,000 | 2,206, 2,817, 2,273 | 2,273 |
| `/live` | switch to Timeline | 1,000 | 420, 487, 423 | 423 |
| `/live` | switch to Resources | 1,000 | 580, 521, 507 | 521 |
| `/live` | switch to Evidence | 1,000 | 285, 272, 280 | 280 |
| `/live` | switch to Status | 1,000 | 260, 213, 202 | 213 |
| `/live` | longest task over 3 polls (Status, Timeline) | 500 | 0 in every run | 0 |
| `/runs/{live}` | first tab visible (Timeline, all records read) | 5,000 | 4,464, 4,356, 4,417 | 4,417 |
| `/runs/{live}` | switch to Resources | 1,000 | 702, 638, 655 | 655 |
| `/runs/{live}` | switch to Live status | 1,000 | 336, 320, 324 | 324 |
| `/runs/{live}` | switch to Timeline | 1,000 | 462, 391, 398 | 398 |
| `/runs/{live}` | longest task over 3 polls (Timeline shown, hidden) | 500 | 0 in every run | 0 |
| `/runs/{saved}` | first tab visible (Diagnosis) | 5,000 | 247, 250, 247 | 247 |
| `/runs/{saved}` | switch to Timeline | 1,000 | 333, 342, 324 | 333 |
| `/runs/{saved}` | switch to Agent | 1,000 | 286, 279, 269 | 279 |
| `/runs/{saved}` | switch to Resources | 1,000 | 89, 83, 78 | 83 |
| `/runs/{saved}` | switch to Evidence | 1,000 | 267, 247, 250 | 250 |

The measurements without a budget were also recorded and are kept with the runs:
- `/runs` next list page: 83, 95 and 105 ms;
- `/runs` load older saved runs: 82, 84 and 85 ms;
- `/live` longest task while loading: 170, 196 and 137 ms;
- `/runs/{live}` longest task while loading: 239, 224 and 235 ms.

### Profile of the `/runs/{live}` first tab

**How it was taken:**
- The budget fixture's run, opened on `/runs/{id}?tab=timeline`.
- 3 runs each at 1× and 4× CPU throttling (Chrome DevTools Protocol throttling, which slows
  the page only, not the server).
- A Chromium trace split the main thread's time by kind of work.
- A temporary build (not committed) added `performance.measure` around:
  - reading and parsing each response body;
  - the browser's schema validation;
  - `applySnapshot` and `liveFeedRun`;
  - `wallTimeline`;
  - a count of Timeline renders.

**Medians of 3 runs, in ms:**

| | 1× | 4× |
| --- | --- | --- |
| First tab visible (in this script; see "Measurement finding") | 2,171 | 8,576 |
| Server render of the document (request to first byte) | 91 | 93 |
| Main thread busy | 1,995 | 8,517 |
| Main thread idle (waiting for the network) | 177 | 107 |
| Style + layout + paint | 911 (292 + 365 + 254) | 3,852 (1,264 + 1,461 + 1,127) |
| Task time not attributed to a traced event | 292 | 1,725 |
| Reading and parsing response bodies (`response.json()`) | 230 | 1,190 |
| Other JavaScript: React render and commit, Next.js, hydration | ≈272 | ≈891 |
| `liveFeedRun` (the rebuild from every record), 38–40 calls | 122 | 410 |
| Browser-side schema validation, 37–39 reads | 70 | 251 |
| Garbage collection | 72 | 160 |
| `applySnapshot` and `wallTimeline` | ≤ 5 | ≤ 25 |
| Timeline renders before the first tab was complete | 38–40 | 36–37 |

**Notes on the figures:**
- The main thread is busy for almost the whole time: at 4×, idle is about 1%. The page is
  limited by work in the browser, not by the network or the server.
- The Timeline renders once per read, about 40 times. Style, layout and paint of that growing
  chart are the largest share, about 45% of the busy time at both rates. React's own render
  and commit is part of "other JavaScript", which is a remainder: script time minus the
  measured parts.
- The rebuild from every record (`liveFeedRun`) is about 5–6% of the busy time. Validation is
  3–4%.
- "Reading and parsing response bodies" includes waiting for the body to arrive. It scales
  with throttling, so it's mostly parsing.
- The server render is under 0.1 s, so skipping `loadExperiments` can save at most part of
  that on this fixture, which has no saved history.
- The route costs about 300 ms per full read of the run on the server: 40 pages in 182–206 ms
  directly from the fixture API, against 485–492 ms through `/api/live/runs/{id}`. Most of
  that overlaps the browser's work.

**What this means for the fix:** the main cost is redrawing the visible Timeline on each of
about 40 reads. So deferring the Timeline (plan step 4) is the change most likely to matter.
Incremental derivation (plan step 3) can save at most the ~5–6% `liveFeedRun` share, and
skipping `loadExperiments` (plan step 2) at most part of the 0.1 s server render. All three
are still done and measured, as planned.

### Measurement finding: the budget test's waiting adds to what it measures

The profiling script measured the first tab at about 2.2 s unthrottled, where
`pnpm test:budgets` measured about 4.4 s for the same flow. The cause was checked on
2026-11-29 with the same temporary instrumented build, 3 runs per variant (ms). Its timing
marks cost far less than the differences shown.

| How the script waits for the Timeline | First tab |
| --- | --- |
| `locator.waitFor()` | 2,366, 2,158, 2,175 |
| plus the budget test's long-task observer | 2,153, 2,196, 2,183 |
| plus Playwright's "Desktop Chrome" device settings | 2,204, 2,213, 2,188 |
| `expect(locator).toBeVisible()`, as the budget flow does | 4,150, 3,056, 3,067 |
| all three of the above | 2,990, 3,042, 3,132 |
| the budget test itself, with Playwright's trace off (2 runs) | 4,292, 4,235 |
| the budget test itself, as configured (trace kept on failure; 1 run) | 4,386 |

- `expect(...).toBeVisible()` re-queries the page's text while the 2,000-row page loads, on
  the same main thread. That adds roughly 0.9–2 s.
- The Playwright test runner adds about another second that hasn't been isolated.
- Playwright's trace doesn't change the first tab much, but it adds about 300 ms to the
  `/runs/{live}` switch to Resources (680 ms with the trace, about 360 ms without).
- The budget spec and its flows are declared inputs and aren't changed here, so before and
  after are measured the same way. Reported as a finding: the absolute numbers include this
  overhead on every machine, including CI.

During one of these checks, a single run of the budget test stopped reading records partway,
at 1,094 of 2,000 steps, and hit its 180 s timeout. The command took over 300 s, so the
runner's own timers were late as well. That matches the intermittent host stalls recorded
in #112, but it isn't proven. The rerun passed.

## Changes and results (development machine)

### The changes, in the order they were made

1. **Skip `loadExperiments` on a live run's page** (`efd95c5`, plan step 2).
   - `lib/run-load.ts` returns `data: null` for a live run, and `RunDetailPage` uses that data
     only for a saved run's source and warnings.
   - Test: `e2e/live-run-page.spec.ts`, "a live run's page doesn't load saved history; a saved
     run's page does". It fails on the previous code.
2. **Defer the Timeline's input** (`30ec578`, plan step 4).
   - `LiveTimelineView` passes `useDeferredValue(run)` to a memoized chart.
3. **Show the feed at most every 250 ms while the backlog drains** (`e30fd52`, plan step 4's
   throttle).
   - `shouldShowFeed` and `DRAIN_SHOW_INTERVAL_MS` are in `lib/live-poll.ts`, and the hook in
     `components/use-live-feed.ts` calls them.
   - The first feed, the last page of a drain, a failed or recovered read, and a late-evidence
     check are shown at once.
   - It only changes when the feed is shown, never when it is read.
   - Tests in `tests/live-poll.test.ts` pass the time in, so none sleeps.
4. **Parse each record's step event and sample once** (`e1b1615`, plan step 3).
   - A `WeakMap` per schema in `lib/live-feed-data.ts`, keyed by the payload object.
   - Only the parse is cached. The steps and series are still folded from every applied
     record in sequence order, so a disposition that changes later can't leave them stale.
   - Tests: `tests/live-feed-incremental.test.ts`, with the four cases under "Tests". Three of
     the four fail when the cache is deliberately broken.

The order differs from the plan's numbering (step 4 before step 3). That was the order asked
for on 2026-11-29, and each change was measured on its own.

**Why the throttle was needed on top of deferral:**
- Unthrottled, deferral skipped no redraws: 41 renders and 41 commits for about 40 reads, in a
  temporary counting build (2 runs).
- At 4× it did skip some: 25–26 commits.
- Each background render finished before the next read arrived, so there was nothing to
  skip.

**Not changed:** the 18 budget input files (budgets, budget spec, fixtures, the judge) and
`components/widgets/timeline-chart.tsx`. There is no diff against the merge base `714bd7b`.

### `/runs/{live}` first tab after each change (`pnpm test:budgets`, 3 runs each, ms)

| After | Runs | Median |
| --- | --- | --- |
| nothing (before, `d4d3cb4`) | 4,464, 4,356, 4,417 | 4,417 |
| skipping `loadExperiments` | 4,428, 4,227, 4,416 | 4,416 |
| plus deferral | 5,310, 4,155, 4,130 | 4,155 |
| plus the 250 ms throttle | 3,217, 3,302, 3,178 | 3,217 |
| plus parsing once | 3,275, 3,265, 3,183 | 3,265 |

- With deferral, run 1 missed the 5,000 ms budget. The other runs above were within it.
- The other budgeted measurements were "not worse" by the declared rule after every change.
- These step runs were taken on the branch before `main` was merged in on 2026-11-30.

### After, on the merged branch (`1b463c5`), 3 runs, every run listed

Taken on 2026-11-30 with `pnpm test:budgets`, on the same machine as "Before".

| Page | Measurement | Budget (ms) | Before runs (ms) | Before median | After runs (ms) | After median | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `/runs` | first tab visible | 5,000 | 329, 321, 344 | 329 | 439, 284, 279 | 284 | not worse |
| `/runs` | switch to Compare selection tab | 1,000 | 46, 53, 55 | 53 | 53, 35, 39 | 39 | not worse |
| `/live` | first tab visible (all records read) | 5,000 | 2,206, 2,817, 2,273 | 2,273 | 2,233, 1,675, 1,670 | 1,675 | not worse |
| `/live` | switch to Timeline | 1,000 | 420, 487, 423 | 423 | 426, 413, 461 | 426 | not worse |
| `/live` | switch to Resources | 1,000 | 580, 521, 507 | 521 | 518, 496, 498 | 498 | not worse |
| `/live` | switch to Evidence | 1,000 | 285, 272, 280 | 280 | 253, 261, 247 | 253 | not worse |
| `/live` | switch to Status | 1,000 | 260, 213, 202 | 213 | 253, 231, 221 | 231 | not worse |
| `/live` | longest task over 3 polls (Status, Timeline) | 500 | 0 in every run | 0 | 0 in every run | 0 | not worse |
| `/runs/{live}` | first tab visible (Timeline, all records read) | 5,000 | 4,464, 4,356, 4,417 | 4,417 | none, 3,219, 3,254 | — | incomplete |
| `/runs/{live}` | switch to Resources | 1,000 | 702, 638, 655 | 655 | none, 606, 600 | — | incomplete |
| `/runs/{live}` | switch to Live status | 1,000 | 336, 320, 324 | 324 | none, 295, 296 | — | incomplete |
| `/runs/{live}` | switch to Timeline | 1,000 | 462, 391, 398 | 398 | none, 391, 397 | — | incomplete |
| `/runs/{live}` | longest task over 3 polls (Timeline shown, hidden) | 500 | 0 in every run | 0 | none, 0, 0 | — | incomplete |
| `/runs/{saved}` | first tab visible (Diagnosis) | 5,000 | 247, 250, 247 | 247 | 282, 240, 242 | 242 | not worse |
| `/runs/{saved}` | switch to Timeline | 1,000 | 333, 342, 324 | 333 | 363, 319, 311 | 319 | not worse |
| `/runs/{saved}` | switch to Agent | 1,000 | 286, 279, 269 | 279 | 301, 257, 269 | 269 | not worse |
| `/runs/{saved}` | switch to Resources | 1,000 | 89, 83, 78 | 83 | 90, 93, 92 | 92 | not worse |
| `/runs/{saved}` | switch to Evidence | 1,000 | 267, 247, 250 | 250 | 244, 249, 252 | 249 | not worse |

Measurements without a budget, after (before values are under "Before"):
- `/runs` next list page: 92, 62 and 69 ms;
- `/runs` load older saved runs: 75, 77 and 71 ms;
- `/live` longest task while loading: 206, 173 and 142 ms;
- `/runs/{live}` longest task while loading: none, 199 and 204 ms.

**Run 1 has no `/runs/{live}` measurements: a test failure on a timed-out wait.**
- After the page had loaded, the step that measures polling with the Timeline hidden waits
  for 3 more snapshot reads. It received 2 in 60 s, where about 30 were expected. The test
  failed there, and because it records only at the end, it recorded nothing. It took 2.3 min.
- Its trace was overwritten by runs 2 and 3, so it can't be examined.
- **The same symptom has been seen before on unchanged code:**
  - during the "before" profiling on 2026-11-29, a run stopped reading at 1,094 of 2,000 steps;
  - in #112, `/live` polling stalled for over 60 s.
- Nothing in these changes decides when the page reads: the throttle only decides when the
  feed is shown.
- **The cause is not proven,** and a regression is not ruled out.
- The run is kept as it happened. Under the declared rule, the `/runs/{live}` "after" evidence
  is therefore incomplete on this machine.
- A comparison of repeated runs on this branch and the merge base was started to settle it,
  then stopped after 4 of 16 runs, because dev-machine numbers don't decide acceptance (see
  "Decisions", 2026-12-01). It gives no conclusion. All 4 passed:
  - branch: 3,439 and 3,364 ms;
  - merge base: 4,549 and 4,387 ms.

### Profile after the changes (`e1b1615` build, the same script as the "before" profile)

Medians of 3 runs:

| | 1× before | 1× after | 4× before | 4× after |
| --- | --- | --- | --- | --- |
| First tab visible (in this script) | 2,171 | 1,636 | 8,576 | 5,229 |
| Main thread busy | 1,995 | 851 | 8,517 | 5,101 |
| Main thread idle | 177 | 821 | 107 | 198 |
| Style + layout + paint | 911 | 225 | 3,852 | 1,834 |

The runs behind those medians:
- first tab at 1×: 1,724, 1,615 and 1,636 ms;
- first tab at 4×: 5,215, 5,229 and 5,868 ms.

**What the after profile shows:**
- At full speed the main thread now waits on the reads about half the time.
- At 4× it is still busy almost throughout, and even this lighter script measured 5.2 s.
- The 250 ms interval is in wall-clock time, so a slower CPU still draws about 20
  intermediate states.
- The CI job, which decides acceptance, ran on 2026-12-01 and missed criterion 1 (see "CI
  results").

### Verification (2026-11-30, on the merged branch `1b463c5`)

- `pnpm lint`, `pnpm typecheck` and `pnpm build` (clean `.next`): pass.
- `pnpm test`: 332 passed, 0 failed.
- `pnpm test:e2e`: 133 passed, exit 0. That includes the declared `test.fail()` for the
  shell's focus order, reported as an expected failure.
- `pnpm test:budgets`: 3 runs. Run 1 failed as described above; runs 2 and 3 passed.

## Decisions (2026-12-01, Benoy's review of #116 at `c0945a7`)

1. **`e1b1615` (parsing each record once) stays,** whatever the results show. It made no
   measurable difference on the development machine.
2. **A CI budget job may be rerun only if a run is incomplete,** that is, if the judge reports
   its evidence as incomplete.
   - There are at most 2 reruns.
   - Every run, incomplete ones included, is reported with its link.
   - A run that completes isn't rerun, whatever its verdict.
3. **The same-machine dev comparison was stopped at 4 of 16 runs,** because dev-machine numbers
   don't decide acceptance. Only the CI job decides it.
4. **The next CI before/after run uses 7 runs per side instead of 5.** Declared 2026-12-01,
   before any further CI run, on Benoy's follow-up to #116.
   - Why: the A/A run (https://github.com/all3n2601/AgentWatch/actions/runs/46721907044)
     showed a 119 ms difference between identical code, against a 100 ms allowance.
   - The 10% or 100 ms allowance is unchanged.
   - A "worse" verdict counts as worse. It isn't discounted when the results are read, for the
     noise floor or any other reason.
   - This deliberately changes the number of runs that "CI measurement" said the A/A run
     wouldn't change. It only adds runs and loosens nothing.

## CI results (2026-12-01, `.github/workflows/budgets.yaml`, see #117)

Both runs completed with complete evidence: 5 runs per commit in ABBA order, and the judge
reported no problems. Under decision 2, neither may be rerun.
- In every run, at least one large-run budget was missed. A missed budget fails that run of
  `pnpm test:budgets`, so the job's own status is "failure", but every measurement was
  recorded.
- No run lost its measurements, unlike after run 1 on the development machine.

### A/A run: the noise floor

- Run: https://github.com/all3n2601/AgentWatch/actions/runs/46721907044
- It compared `main` at `8267eb8` with itself, on an AMD EPYC 7763 runner with 4 logical CPUs.
- **Criterion 1: missed.** The `/runs/{live}` first tab took 16,797, 16,070, 16,601, 16,943 and
  16,727 ms on one side (median 16,727) and 16,662, 17,050, 17,795, 16,515 and 18,110 ms on the
  other (median 17,050). `main` misses the budget, as expected.
- **Criterion 2: "worse", with identical code on both sides.** The `/runs/{live}` switch to Live
  status took 950, 904, 987, 1,159 and 959 ms against 1,015, 973, 1,078, 1,288 and 1,374 ms.
  That's a median of 959 against 1,078: +119 ms, over the 100 ms allowance.
  - Run-to-run variation on CI alone can exceed the declared allowance for that measurement.
  - Every other budgeted measurement was "not worse".
  - The rule is unchanged, and a "worse" verdict still counts as worse (decision 4). The A/A
    result is why the next before/after run uses 7 runs per side instead of 5.
- The A/A runner's CPU model differs from the before/after runner's, so this noise floor comes
  from different hardware.

### Before/after run

- Run: https://github.com/all3n2601/AgentWatch/actions/runs/46722756130
- It compared the merge base `8267eb8` with this branch at `c0945a7`, on an AMD EPYC 9V74
  runner with 4 logical CPUs.
- **Criterion 1: missed.** The `/runs/{live}` first tab took 18,848, 18,136, 18,999, 17,336
  and 20,699 ms before (median 18,848) and 16,605, 17,436, 16,507, 14,878 and 16,088 ms after
  (median 16,507). That's 2,341 ms (12%) faster, but still 11.5 s over the 5,000 ms budget.
- **Criterion 2: not worse.** No other budgeted measurement's median rose by more than
  max(10%, 100 ms).

Selected medians (before → after, ms); the job summary lists every run:

| Page | Measurement | Budget | Before | After |
| --- | --- | --- | --- | --- |
| `/live` | first tab visible (all records read) | 5,000 | 6,956 | 5,477 |
| `/live` | longest task over 3 polls (Status tab) | 500 | 112 | 0 |
| `/live` | longest task over 3 polls (Timeline tab) | 500 | 103 | 0 |
| `/runs/{live}` | switch to Resources | 1,000 | 2,665 | 2,084 |
| `/runs/{live}` | switch to Live status | 1,000 | 1,330 | 1,375 |
| `/runs/{live}` | switch to Timeline | 1,000 | 1,350 | 1,308 |
| `/runs/{live}` | longest task over 3 polls (Timeline shown) | 500 | 90 | 0 |
| `/runs/{live}` | longest task over 3 polls (Timeline hidden) | 500 | 92 | 0 |
| `/runs/{live}` | longest task while loading (no budget) | — | 690 | 608 |

**What this means for the PR:**
- The changes help on CI, but nowhere near enough: the page is still more than three times its
  budget there.
- The development machine (about 3.2 s after) doesn't predict CI (about 16.5 s after). The
  4× CPU stand-in (5.2 s) underestimated CI too.
- Several other CI budgets miss before and after this branch. For example, `/live` switch to
  Resources was 1,931 ms before and 1,988 ms after. Those misses are not this PR's acceptance
  criterion.
- What to do next is not decided here.

## Acceptance criterion

Declared 2026-11-29, before any "after" measurement. It is not changed once measuring starts.

1. **On CI,** the `/runs/{live}` first tab is visible within 5,000 ms, measured by the
   manually triggered budget job (see "CI measurement"). This is decided by the median of at
   least 3 runs of that job, and every run is reported (declared 2026-11-29).
2. **No other `pnpm test:budgets` measurement is worse than before.** That covers `/runs`,
   `/live`, `/runs/{live}` and `/runs/{saved}`: first tabs, tab switches, and the longest task
   while polling.

**How "worse" is judged** (declared 2026-11-29):
- Before and after are measured on the same machine, with the same number of runs each (at
  least 3), and every run is reported.
- For each measurement, the after-median is compared with the before-median.
- A measurement counts as worse only if its after-median is more than 10% or 100 ms above its
  before-median, whichever is larger. For example, the threshold is 100 ms for a 0 ms
  longest task or a 300 ms tab switch, and 441 ms for a 4,414 ms first tab.
- The tolerance applies only to this comparison (criterion 2). It doesn't loosen any budget,
  including the 5,000 ms in criterion 1.

The development machine and 4× CPU throttling are reported as well, but they don't decide
acceptance.

## CI measurement

- **A new CI job runs `pnpm test:budgets` when triggered by hand.** It's a separate
  `workflow_dispatch` workflow under `.github/workflows/`, not part of the required checks.
  - It's a shared CI interface and needs the owner's review.
  - Written on 2026-11-29 as `.github/workflows/budgets.yaml`, in its own PR (see #117), so
    it is on `main`, and can be triggered for this branch, before the "before" run. Its logic
    (the budget inputs, reading each run's report, the run order and the rule below) is in
    `apps/web/e2e/budget-report.ts`, tested by `apps/web/tests/budget-report.test.ts`.
- **Before and after are measured in the same workflow run, on the same runner** (declared
  2026-11-29):
  - The job builds two commits: the base commit and this branch's commit.
  - It runs `pnpm test:budgets` in ABBA order (base, branch, branch, base, …), 3 to 10 runs
    each, with the same number of runs for both. Changed on 2026-11-29, before any
    measurement: the order was base, branch, base, branch, which always ran base first in a
    pair, so a steady drift during the job would have favoured one side.
  - The budget spec, the fixtures and the judge are the same for both. The judge is the
    workflow, `e2e/budget-ci.ts` and `e2e/budget-report.ts`, which hold the rule, the run order
    and the run limits. The job checks that all of them are identical and fails if they
    aren't. It also runs the merge base's copy of the judge, so this branch can't change the
    rule it is judged by. Changed on 2026-11-29, before any measurement: the judge was not
    checked before.
- **"Before" is the base commit** (declared 2026-11-29): this branch's merge base with `main`
  at the time of the final measurement, not just "`main` after #112 merges". That keeps other
  merges out of the difference.
- **"After" is this branch's final commit.**
- **Artifacts:**
  - the HTML report and every measurement of every run, labelled base or branch and by run
    order;
  - the two commit SHAs;
  - the runner's CPU model and core count (declared 2026-11-29).
- The 15,078 ms above came from the required check at `6b80a42` and stays as the original
  evidence. It isn't the "before".
- **The noise floor: an A/A run** (added 2026-11-29, before any measurement; run on
  2026-12-01, see "CI results").
  - Once the job is on `main`, dispatch it on `main` itself, at least 3 runs each, before this
    branch's before/after run. Base and branch are then the same commit, so every difference
    is CI's run-to-run variation. On the development machine, the `/runs/{live}` first tab
    varied by about 1 s between identical builds.
  - Report all of its measurements with the before/after results, and link the run on #116.
  - It informs how the before/after result is read. It doesn't change the acceptance
    criterion or the allowance, which were declared before it.
  - On 2026-12-01 it did change the number of runs: the next before/after run uses 7 runs per
    side (decision 4). A "worse" verdict is never discounted against it.

## Plan

1. **Profile first, on the PR #112 fixtures.**
   - Record a Chromium performance trace of the budget flow, with and without 4× CPU
     throttling.
   - Split the time into: server render, network and route, validation, `liveFeedRun` and
     the records' upkeep, React render, and layout.
   - Write the split down in the PR before choosing a fix.
2. **Early quick check: skip `loadExperiments` on a live run's page.**
   - Measure it on its own, before the other changes. The page doesn't use the data, so it
     may be a free win.
   - The budget fixture has no saved history, so it may show little gain there. Note that
     alongside the result.
3. **Make the derived data incremental, in `lib/`.** Parse each new page's step events and
   samples once, and fold them into the existing steps and series instead of rebuilding from
   every record.
   - A record whose disposition changes after it arrived (`reconcileDispositions`) must update
     the derived data too.
   - The tests listed below prove the incremental result equals a full rebuild.
4. **Defer the Timeline while records are read.** First try React's own scheduling:
   `useDeferredValue`, or `startTransition`, on the Timeline's input.
   - That keeps rendering interruptible without a custom timer.
   - It defers rendering only, not the data rebuild, so step 3 still matters.
   - Only if a time-based throttle is still needed (publishing at most every ~250 ms while
     draining, and once draining ends): it takes an injected clock, so its unit tests don't
     sleep.
   - Either way, show the count of records received so far, so the page isn't blank while it
     reads.
5. **Only if the profile shows the chart itself dominates:** render fewer timeline rows at
   first, for example the first rows with a control to show the rest.
   - This changes the shared `components/widgets/timeline-chart.tsx` (Allen's), so it would be
     agreed with Allen first, or done through a prop he accepts.
6. **Avoid the second validation** only if the profile shows it matters. The browser-side check
   guards the route's output, so removing it needs a reason.

## Tests

- **Incremental equals full rebuild** (unit tests in `apps/web/tests/`, no browser, no
  sleeps). Feeding records page by page must give the same steps, series and dispositions as
  `liveFeedRun` over all records at once, including:
  - a disposition that changes after the first page;
  - a duplicate record across a page boundary: counted once;
  - a step whose `queued` and `running` events land on different pages. Queue time stays
    separate from work, as in `live-feed-data.ts`, where a step's window starts at its first
    event and resets at `running`;
  - unavailable samples staying unavailable, never zero.
- **Publishing while draining:** if a throttle is used, its unit tests drive the injected
  clock. No record is dropped, and the last page is always published.
- **E2E:** after draining, the records count and the Timeline are complete. Existing tests for
  `/live` and the live run page keep passing, including the shared poll, the hidden-tab pause
  and offline-stale.

## Not changing

- **The budgets, the measurement point, and the fixtures.** The measurement still waits for
  all records. Showing partial data earlier is good for viewers, but it doesn't change what is
  measured, and the measurement isn't redefined after the fact.
- **The 256-record page limit,** which is part of the live contract (`api/openapi/live.json`).
- **What is shown.** Every record is still read and shown, unavailable samples stay labelled as
  unavailable rather than zero, and queue time stays distinct from work.

## Shared interfaces

- **The new manually triggered CI workflow for `pnpm test:budgets`,** in its own PR (see #117).
  Non-required. It builds the merge base and this branch, and runs the budgets in ABBA order
  on one runner (see "CI measurement").
- **`components/widgets/timeline-chart.tsx`,** only if plan step 5 is needed, agreed with Allen.

## Dependencies and verification

- **`pnpm test:budgets`, `e2e/large-runs.budget.ts` and the large-run fixtures came with
  #112 (merged).** This branch measures with those files unchanged.
- **The CI budget job came with #117 (merged).** `main` was merged into this branch on
  2026-11-30, before the dev "after" runs.
- **Every `test:budgets` measurement is reported before and after,** not only the
  `/runs/{live}` first tab:
  - `/runs`: first tab and the switch to Compare;
  - `/live`: first tab, each tab switch, and the longest task while polling;
  - `/runs/{live}`: first tab, each tab switch, and the longest task while polling, with the
    Timeline shown and hidden;
  - `/runs/{saved}`: first tab and each tab switch.

  On CI that's the new job: base and branch in ABBA order on one runner, plus the A/A run on
  `main`.
  - The A/A run and the first before/after run (2026-12-01) used 5 runs per side.
  - The next before/after run uses 7 (decision 4).
  On the development machine it's at least 3 runs each. Every run is reported.
- **Required checks:** lint, typecheck, unit, build, and the full required Playwright suite.
