import assert from "node:assert/strict";
import test from "node:test";
import { runSnapshotSchema } from "../lib/live-api-schema";
import { liveFeedRun, type LiveFeedRun } from "../lib/live-feed-data";
import { applySnapshot, initialRunFeed, type RunFeed } from "../lib/live-poll";
import {
  RUN_ID,
  resourceSample,
  runSnapshot,
  savedRecord,
  stepEvent,
  stepView,
} from "./live-fixtures";

// A live run's view is rebuilt on each page read, and each record's payload is parsed only
// once (lib/live-feed-data.ts). Reading a run page by page must give exactly the view a full
// rebuild from fresh copies of the same records gives. Synthetic fixture records only.

type StepEvent = ReturnType<typeof stepEvent>;
type Record = ReturnType<typeof savedRecord>;

/** One record page of RUN_ID, with `current` as the service's latest step state. */
const page = (
  records: Record[],
  current: StepEvent[],
  nextCursor: number | null,
) =>
  runSnapshotSchema.parse(
    runSnapshot({
      steps: current.map(stepView),
      records,
      next_cursor: nextCursor,
    }),
  );

/**
 * Applies `pages` in order, building the view after each one as the page does (so each
 * record's parse is cached on the way), and returns the final feed and view.
 */
function readPageByPage(pages: ReturnType<typeof page>[]) {
  let feed: RunFeed = initialRunFeed(RUN_ID);
  let view: LiveFeedRun | null = null;
  pages.forEach((snapshot, i) => {
    feed = applySnapshot(feed, snapshot, i * 100);
    view = liveFeedRun(feed.snapshot!, feed.records, null);
  });
  return { feed, view: view! };
}

/** The view rebuilt at once from deep copies, so no cached parse can be reused. */
const fullRebuild = (feed: RunFeed) =>
  liveFeedRun(
    structuredClone(feed.snapshot!),
    structuredClone(feed.records),
    null,
  );

test("a disposition that changes after the first page gives the full rebuild's view", () => {
  const queued = stepEvent("tool-1", 0, "queued", { second: 0 });
  const running = stepEvent("tool-1", 1, "running", { started: 1, second: 1 });
  const completed = stepEvent("tool-1", 2, "completed", {
    started: 1,
    finished: 3,
    second: 3,
  });
  // The completion arrives first and waits as pending; the next page applies it.
  const { feed, view } = readPageByPage([
    page(
      [savedRecord(queued, 1), savedRecord(completed, 2, "pending")],
      [queued],
      2,
    ),
    page([savedRecord(running, 3)], [completed], null),
  ]);
  assert.deepEqual(
    feed.records.map((r) => r.disposition),
    ["applied", "applied", "applied"],
  );
  assert.deepEqual(view, fullRebuild(feed));
  const [step] = view.wallSteps;
  assert.equal(step.state, "completed");
  assert.equal(step.endMs, Date.parse(completed.observed_at));
});

test("a record repeated across a page boundary is counted once", () => {
  const queued = stepEvent("tool-1", 0, "queued", { second: 0 });
  const running = stepEvent("tool-1", 1, "running", { started: 1, second: 1 });
  const sample = resourceSample("sample-1", { second: 1, value: 40 });
  const repeated = savedRecord(sample, 2);
  const { feed, view } = readPageByPage([
    page([savedRecord(queued, 1), repeated], [queued], 2),
    // A retried page starts at the record already received.
    page([repeated, savedRecord(running, 3)], [running], null),
  ]);
  assert.deepEqual(
    feed.records.map((r) => r.sequence),
    [1, 2, 3],
  );
  assert.deepEqual(view, fullRebuild(feed));
  assert.equal(view.recordCount, 3);
  assert.equal(view.liveSeries[0].points.length, 1);
});

test("queued and running events on different pages keep queue time out of the work window", () => {
  const queued = stepEvent("tool-1", 0, "queued", { second: 0 });
  const running = stepEvent("tool-1", 1, "running", { started: 5, second: 5 });
  const completed = stepEvent("tool-1", 2, "completed", {
    started: 5,
    finished: 8,
    second: 8,
  });
  const { feed, view } = readPageByPage([
    page([savedRecord(queued, 1)], [queued], 1),
    page([savedRecord(running, 2)], [running], 2),
    page([savedRecord(completed, 3)], [completed], null),
  ]);
  assert.deepEqual(view, fullRebuild(feed));
  // The work window starts at running (second 5), not at queued (second 0).
  const [step] = view.wallSteps;
  assert.equal(step.startMs, Date.parse(running.observed_at));
  assert.equal(step.endMs, Date.parse(completed.observed_at));
  assert.notEqual(step.startMs, Date.parse(queued.observed_at));
});

test("unavailable samples stay unavailable, never zero, page by page", () => {
  const queued = stepEvent("tool-1", 0, "queued", { second: 0 });
  const measured = resourceSample("sample-1", { second: 1, value: 40 });
  const unavailable = resourceSample("sample-2", {
    second: 2,
    value: null,
    availability: "unavailable",
  });
  const unsupported = resourceSample("sample-3", {
    second: 3,
    value: null,
    availability: "unsupported",
  });
  const { feed, view } = readPageByPage([
    page([savedRecord(queued, 1), savedRecord(measured, 2)], [queued], 2),
    page([savedRecord(unavailable, 3)], [queued], 3),
    page([savedRecord(unsupported, 4)], [queued], null),
  ]);
  assert.deepEqual(view, fullRebuild(feed));
  const [series] = view.liveSeries;
  assert.deepEqual(
    series.points.map((p) => p.value),
    [40, null, null],
  );
  assert.equal(series.unavailable, 2);
  assert.deepEqual(Object.keys(series.notMeasured ?? {}).sort(), [
    "unavailable",
    "unsupported",
  ]);
});
