import assert from "node:assert/strict";
import test from "node:test";
import {
  attributionLowerBound,
  coverageNotes,
  allTimeText,
  groupWindowText,
  listedWindowText,
  liveScopeDescription,
  learnedModelPlacement,
  notMeasuredForLiveRuns,
  recordedRangeText,
  stepCoverageText,
  stepsLowerBound,
  stepTimingNote,
  telemetryRatioText,
  UNAVAILABLE_PREFIX,
  unavailableText,
} from "../lib/live-home-view";
import type { LiveOverview } from "../lib/live-overview";

type Steps = Extract<LiveOverview["steps"], { available: true }>["value"];

const steps = (patch: Partial<Steps> = {}): Steps => ({
  total: 10,
  byType: [],
  byState: [],
  queueSeconds: 1,
  executionSeconds: 2,
  queueMeasuredSteps: 10,
  executionMeasuredSteps: 10,
  timingFinal: true,
  timingCaveats: {
    openRuns: 0,
    runsWithoutSteps: 0,
    runsWithUnfinishedSteps: 0,
    runsWithUntimedSteps: 0,
  },
  stepsWithGaps: 0,
  ...patch,
});

const caveated = (
  patch: Partial<Steps["timingCaveats"]>,
  rest: Partial<Steps> = {},
) =>
  steps({
    timingFinal: false,
    timingCaveats: {
      openRuns: 0,
      runsWithoutSteps: 0,
      runsWithUnfinishedSteps: 0,
      runsWithUntimedSteps: 0,
      ...patch,
    },
    ...rest,
  });

const coverage = (
  patch: Partial<LiveOverview["attributionCoverage"]> = {},
): LiveOverview["attributionCoverage"] => ({
  runsSampled: 3,
  runsRead: 3,
  runsFailed: 0,
  runsTruncated: 0,
  malformedRows: 0,
  otherServingKeyRows: 0,
  ...patch,
});

const scope = (patch: Partial<LiveOverview["scope"]> = {}) => ({
  runsListed: 50,
  listLimit: 50,
  stepRunsCovered: 20,
  stepRunsSampled: 20,
  stepRunLimit: 20,
  newestRecordedAt: null,
  oldestRecordedAt: null,
  ...patch,
});

test("lower-bound flags follow gaps and truncated attribution pages only", () => {
  assert.equal(stepsLowerBound(steps()), false);
  assert.equal(stepsLowerBound(steps({ stepsWithGaps: 2 })), true);
  assert.equal(attributionLowerBound(coverage()), false);
  assert.equal(attributionLowerBound(coverage({ runsTruncated: 1 })), true);
});

test("coverage notes name each reason a figure is partial", () => {
  assert.deepEqual(
    coverageNotes({
      steps: { available: true, value: steps() },
      attributionCoverage: coverage(),
    }),
    [],
  );
  const notes = coverageNotes({
    steps: { available: true, value: steps({ stepsWithGaps: 3 }) },
    attributionCoverage: coverage({
      runsTruncated: 2,
      malformedRows: 1,
      otherServingKeyRows: 4,
    }),
  }).join(" ");
  assert.match(notes, /3 steps are waiting for a missing revision.*at least/s);
  assert.match(
    notes,
    /2 attribution pages hold more rows than were read.*at least/s,
  );
  assert.match(notes, /1 attribution row could not be used/);
  assert.match(notes, /4 rows from another served model version/);
});

test("timing wording names only the cause that applies", () => {
  assert.equal(stepTimingNote(steps()), null);
  // Every closed run reported no steps: nothing to total, and nothing "still open".
  const none = stepTimingNote(
    caveated(
      { runsWithoutSteps: 2 },
      { total: 0, queueSeconds: null, executionSeconds: null },
    ),
  );
  assert.match(none ?? "", /no steps have been reported/i);
  assert.doesNotMatch(none ?? "", /still open|may still change/i);
  // Some runs without steps among runs with steps.
  assert.equal(
    stepTimingNote(caveated({ runsWithoutSteps: 1 })),
    "1 run reported no steps.",
  );
  // Open runs are the only cause that says the totals are still moving.
  const open = stepTimingNote(caveated({ openRuns: 2 })) ?? "";
  assert.match(open, /2 runs are still open, so these totals may still change/);
  assert.doesNotMatch(open, /incomplete/i);
  assert.match(
    stepTimingNote(caveated({ runsWithUnfinishedSteps: 1 })) ?? "",
    /1 run has steps that are unfinished or missing a revision.*may still change/,
  );
  // A closed run with an untimed step is a partial sum, not a moving one.
  const untimed = stepTimingNote(caveated({ runsWithUntimedSteps: 3 })) ?? "";
  assert.match(untimed, /3 runs have finished steps that reported no timing/);
  assert.doesNotMatch(untimed, /still open|may still change/i);
  // Causes combine without repeating one another.
  const both =
    stepTimingNote(caveated({ openRuns: 1, runsWithUntimedSteps: 1 })) ?? "";
  assert.match(both, /still open/);
  assert.match(both, /reported no timing/);
});

test("the telemetry ratio is a share of the rows read on a truncated page, never a lower bound", () => {
  assert.equal(telemetryRatioText(3, 10, false), "3 of 10 attributed steps");
  assert.equal(telemetryRatioText(1, 1, false), "1 of 1 attributed step");
  const truncated = telemetryRatioText(3, 10, true);
  assert.equal(
    truncated,
    "3 of the first 10 attributed steps read (more exist)",
  );
  assert.doesNotMatch(truncated, /at least/i);
});

test("unavailable text always carries its reason and the em-dash prefix", () => {
  assert.equal(UNAVAILABLE_PREFIX, "Unavailable — ");
  assert.equal(
    unavailableText({ available: false, reason: "No baseline exists." }),
    "Unavailable — No baseline exists.",
  );
});

test("step coverage names how many sampled runs were read, singular-safe", () => {
  const cover = (covered: number, sampled: number, label: string | null) =>
    stepCoverageText(
      { stepRunsCovered: covered, stepRunsSampled: sampled },
      label,
    );
  assert.equal(
    cover(5, 20, "Llama3 8B"),
    "5 of the newest 20 runs of Llama3 8B",
  );
  assert.equal(cover(20, 20, "Llama3 8B"), "the newest 20 runs of Llama3 8B");
  assert.equal(cover(1, 1, "Llama3 8B"), "the newest run of Llama3 8B");
  assert.equal(
    cover(0, 1, null),
    "0 of the 1 newest run with no model recorded",
  );
});

test("recorded ranges are UTC and as short as the range allows", () => {
  assert.equal(
    recordedRangeText("2026-11-26T22:38:05Z", "2026-11-26T22:48:59Z"),
    "Nov 26, 2026, 22:38–22:48 UTC",
  );
  assert.equal(
    recordedRangeText("2026-11-20T08:00:00Z", "2026-11-26T22:48:00Z"),
    "Nov 20, 2026, 08:00 – Nov 26, 2026, 22:48 UTC",
  );
  assert.equal(
    recordedRangeText("2026-11-26T22:38:01Z", "2026-11-26T22:38:59Z"),
    "Nov 26, 2026, 22:38 UTC",
  );
  // An offset is converted, not dropped: 23:30 at -02:00 is the next day in UTC.
  assert.equal(
    recordedRangeText("2026-11-26T23:30:00-02:00", "2026-11-27T02:00:00Z"),
    "Nov 27, 2026, 01:30–02:00 UTC",
  );
  assert.equal(recordedRangeText(null, "2026-11-26T22:38:00Z"), null);
  assert.equal(recordedRangeText("garbage", "2026-11-26T22:38:00Z"), null);
});

const window = scope({
  oldestRecordedAt: "2026-11-26T22:38:00Z",
  newestRecordedAt: "2026-11-26T22:48:00Z",
});

test("the listed window names the newest-N page and its dates, never all runs when truncated", () => {
  const truncated = listedWindowText(window, true);
  assert.equal(truncated, "Newest 50 runs · Nov 26, 2026, 22:38–22:48 UTC");
  assert.doesNotMatch(truncated, /all/i);
  assert.equal(
    listedWindowText({ ...window, runsListed: 7 }, false),
    "All 7 runs · Nov 26, 2026, 22:38–22:48 UTC",
  );
  assert.equal(
    listedWindowText({ ...window, runsListed: 1 }, false),
    "The only run · Nov 26, 2026, 22:38–22:48 UTC",
  );
  assert.equal(listedWindowText(scope(), true), "Newest 50 runs");
});

test("the group's run-state window says how many of the listed runs it counts", () => {
  assert.equal(
    groupWindowText(window, 50, true),
    "Newest 50 runs · Nov 26, 2026, 22:38–22:48 UTC",
  );
  assert.equal(
    groupWindowText(window, 23, true),
    "23 of the newest 50 runs · Nov 26, 2026, 22:38–22:48 UTC",
  );
  assert.equal(
    groupWindowText({ ...window, runsListed: 7 }, 1, false),
    "1 of all 7 runs · Nov 26, 2026, 22:38–22:48 UTC",
  );
});

test("all-time totals come from the worker's count, with in progress only when any", () => {
  const counts = {
    total: 5928,
    queued: 0,
    running: 0,
    completed: 5750,
    failed: 177,
    cancelled: 1,
    first_created_at: "2026-10-03T08:00:00Z",
    last_created_at: "2026-11-26T22:48:10Z",
  };
  assert.deepEqual(allTimeText({ available: true, value: counts }), {
    available: true,
    text: "5,928 runs · 5,750 completed · 177 failed · 1 cancelled · Oct 3, 2026 – Nov 26, 2026",
  });
  assert.equal(
    allTimeText({
      available: true,
      value: {
        ...counts,
        total: 3,
        queued: 1,
        running: 1,
        completed: 1,
        failed: 0,
        cancelled: 0,
        first_created_at: "2026-11-26T01:00:00Z",
        last_created_at: "2026-11-26T22:00:00Z",
      },
    }).text,
    "3 runs · 1 completed · 0 failed · 0 cancelled · 2 in progress · Nov 26, 2026",
  );
});

test("unreadable all-time totals keep their reason and never read as zero", () => {
  const reading = allTimeText({
    available: false,
    reason:
      "All-time totals could not be read: The live API responded with HTTP 503.",
  });
  assert.equal(reading.available, false);
  assert.match(reading.text, /could not be read/);
  assert.doesNotMatch(reading.text, /0/);
});

test("the scope description names whose runs these are; unassigned says what that means", () => {
  assert.equal(liveScopeDescription("Acme", false), "Acme");
  assert.equal(
    liveScopeDescription("Unassigned runs", true),
    "Unassigned runs, recorded before accounts or by the platform",
  );
});

test("one not-measured line names the slowdown, the task result and an unavailable model", () => {
  const unavailable = (reason: string) => ({
    available: false as const,
    reason,
  });
  const read = {
    available: true as const,
    value: { present: 1, of: 1 },
  };
  const items = notMeasuredForLiveRuns({
    slowdown: unavailable("No clean-replay baseline."),
    outcomes: unavailable("No pass or fail result."),
    learnedModel: unavailable(
      'The served model reports "No model configured".',
    ),
    telemetry: read,
  });
  assert.deepEqual(
    items.map((item) => item.label),
    [
      "Largest observed slowdown",
      "Task pass or fail",
      "Learned model readings",
    ],
  );
  assert.ok(items.every((item) => item.reason.length > 0));
  // A promoted model's readings are shown in their own section, not listed as missing.
  const promoted = notMeasuredForLiveRuns({
    slowdown: unavailable("No clean-replay baseline."),
    outcomes: unavailable("No pass or fail result."),
    telemetry: read,
    learnedModel: {
      available: true,
      value: {
        state: "ready_promoted",
        predicted: 1,
        abstained: 0,
        unscored: 0,
        of: 1,
      },
    },
  });
  assert.equal(promoted.length, 2);
});

test("unread attributions leave the learned model unavailable, not in the not-measured line", () => {
  const unread = {
    available: false as const,
    reason: "Attributions could not be read for any of the 2 sampled runs.",
  };
  const overview = {
    slowdown: { available: false as const, reason: "No baseline." },
    outcomes: { available: false as const, reason: "No result." },
    // live-overview.ts gives telemetry and the learned model one reason when no row was read.
    telemetry: unread,
    learnedModel: unread,
  };
  assert.equal(learnedModelPlacement(overview), "unavailable");
  assert.deepEqual(
    notMeasuredForLiveRuns(overview).map((item) => item.label),
    ["Largest observed slowdown", "Task pass or fail"],
  );
  // Rows were read, but the served model is not promoted: a figure live runs do not have.
  assert.equal(
    learnedModelPlacement({
      telemetry: { available: true, value: { present: 0, of: 3 } },
      learnedModel: {
        available: false,
        reason: 'The served model reports "Not promoted".',
      },
    }),
    "not-measured",
  );
});
