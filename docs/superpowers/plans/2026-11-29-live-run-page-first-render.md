# Live run page first render: plan

Status: plan, written 2026-11-29 on branch `fix/live-run-page-first-render` (draft PR #116).
Updated the same day for Benoy's review. Follow-up from F04 phase 2 (PR #112, merged).
Progress: the CI budget job (see "CI measurement") was written on 2026-11-29 in its own PR
(see #117), because GitHub can trigger a manual workflow only from the default branch. It
reaches this branch through `main`. On 2026-11-29, before any measurement, the measurement
design changed for Benoy's review of #117: ABBA run order, the judge checked as an identical
input and run from the merge base, at most 10 runs, and an A/A run for the noise floor.
Profiling (plan step 1) and the fix have not started.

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
- **The noise floor: an A/A run** (added 2026-11-29, before any measurement).
  - Once the job is on `main`, dispatch it on `main` itself, at least 3 runs each, before this
    branch's before/after run. Base and branch are then the same commit, so every difference
    is CI's run-to-run variation. On the development machine, the `/runs/{live}` first tab
    varied by about 1 s between identical builds.
  - Report all of its measurements with the before/after results, and link the run on #116.
  - It informs how the before/after result is read. It doesn't change the acceptance
    criterion, the allowance or the number of runs, which were declared before it.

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
- **The CI budget job comes with #117,** which merges before the A/A and "before" runs. This
  branch then merges `main`.
- **Every `test:budgets` measurement is reported before and after,** not only the
  `/runs/{live}` first tab:
  - `/runs`: first tab and the switch to Compare;
  - `/live`: first tab, each tab switch, and the longest task while polling;
  - `/runs/{live}`: first tab, each tab switch, and the longest task while polling, with the
    Timeline shown and hidden;
  - `/runs/{saved}`: first tab and each tab switch.

  On CI that's the new job: base and branch in ABBA order on one runner, at least 3 runs each,
  plus the A/A run on `main`.
  On the development machine it's at least 3 runs each. Every run is reported.
- **Required checks:** lint, typecheck, unit, build, and the full required Playwright suite.
