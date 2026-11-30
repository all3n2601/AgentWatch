# Live run page first render: plan

Status: plan, written 2026-11-29 on branch `fix/live-run-page-first-render`. Not implemented.
Follow-up from F04 phase 2 (PR #112).

## Problem

A live run's page (`/runs/{id}?tab=timeline`) with a large run takes too long to show its first
tab. The run is synthetic: 2,000 steps, 10,000 records and 5,000 samples. The budget was declared
before the first measurement and is not loosened. It counts from navigation start until the
Timeline shows all 2,000 steps, so every record has been read.

| Where | First tab visible | Budget |
| --- | --- | --- |
| CI (`javascript` check at `6b80a42`) | 15,078 ms | 5,000 ms |
| Development machine (`pnpm test:budgets`, 2026-11-26) | 4,414 ms (3.4–4.5 s across runs) | 5,000 ms |

`/live` reads the same run and was 5,329 ms on CI and 2,291 ms on the development machine.
On a live run's page the Timeline tab is open while the records arrive; on `/live` it is not.

## What the code does now (read on `main` at `5680817`)

- **About 40 reads, one after another.** The live API returns at most 256 records per read
  (`LIVE_RECORD_PAGE_LIMIT` in `lib/live-api.ts`, from the live contract). While more pages
  remain, `nextPollDelayMs` returns 0, so `useRunFeed` reads again at once.
- **Each read is validated twice.** The browser asks `/api/live/runs/{id}`, which validates the
  live API's response; the browser then validates the route's response with the same schema.
- **Each read rebuilds everything from all records so far.** `applySnapshot` appends the page,
  and `reconcileDispositions` maps every record. `useLiveRun` then runs `liveFeedRun` over every
  record: `wallSteps` parses every step event again with zod, and `liveSampleSeries` rebuilds
  every series. Across 40 reads that is about 200,000 record visits and 100,000 step-event
  parses, against 10,000 if each record were handled once.
- **The open Timeline redraws each time.** `wallTimeline` and the shared `TimelineChart` build
  and lay out a chart that grows to 2,000 visible rows, about 40 times.
- **Before any of this,** the server render (`lib/run-load.ts`) reads one record to confirm the
  run, then loads saved history (`loadExperiments`), which a live run's page doesn't show.

The split of the 15 s between these costs hasn't been measured. Rebuilding everything on each
read and redrawing the visible chart are the leading suspects, because the visible Timeline is
the main difference between this page and `/live`.

## Plan

1. **Profile first, on the PR #112 fixtures.**
   - Record a Chromium performance trace of the budget flow, with and without 4× CPU
     throttling as a stand-in for CI.
   - Split the time into: network and route, validation, `liveFeedRun` and the records'
     upkeep, React render, and layout.
   - Write the split down in the PR before choosing a fix.
2. **Likely fix, in `components/use-live-feed.ts` and `lib/`:** stop rebuilding and redrawing
   on every page while records are still being read.
   - While the feed is draining, keep reading pages without publishing each one to React.
     Publish at most every ~250 ms, and once draining ends. Show the count of records received
     so far, so the page isn't blank while it reads.
   - Make the derived data incremental: parse each new page's step events and samples once,
     and fold them into the existing steps and series instead of rebuilding from every record.
   - Both are testable in `lib/` without the browser.
3. **Only if the profile shows the chart itself dominates:** render fewer timeline rows at
   first, for example the first rows with a control to show the rest.
   - This changes the shared `components/widgets/timeline-chart.tsx` (Allen's), so it would be
     agreed with Allen first, or done through a prop he accepts.
4. **Smaller, if measurable:**
   - Skip `loadExperiments` on a live run's page if nothing there uses it. Check the header,
     the assistant rail and the Summary tab first.
   - Avoid the second validation only if the profile shows it matters. The browser-side check
     guards the route's output, so removing it needs a reason.

## Not changing

- **The budgets, the measurement point, and the fixtures.** The measurement still waits for
  all records. Showing partial data earlier is good for viewers, but it doesn't change what is
  measured, and the measurement isn't redefined after the fact.
- **The 256-record page limit,** which is part of the live contract (`api/openapi/live.json`).
- **What is shown.** Every record is still read and shown, unavailable samples stay labelled as
  unavailable rather than zero, and queue time stays distinct from work.

## Dependencies and verification

- **`pnpm test:budgets`, `e2e/large-runs.budget.ts` and the large-run fixtures arrive with
  PR #112, which is not on `main` yet.** Merge order: #112 first; this branch then merges
  `main` and measures with those files unchanged.
- **Timings, with the same declared budgets:**
  - before and after the fix, at least 3 runs each on the development machine, every run
    reported;
  - the CI result for this branch.
- **Required checks:** lint, typecheck, unit, build, and the full required Playwright suite.
- **New tests:**
  - unit tests for incremental steps and series matching a full rebuild on the same records,
    for no record dropped or duplicated across pages, and for publishing during draining;
  - an e2e check that the records count and the Timeline are complete after draining.
