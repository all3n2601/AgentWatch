import assert from "node:assert/strict";
import test from "node:test";
import {
  attributionLowerBound,
  coverageNotes,
  liveScopeLine,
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
  ...patch,
});

test("the scope line states newest-N sampling and never claims all runs", () => {
  const line = liveScopeLine({
    scopeName: "Acme",
    scope: scope(),
    modelLabel: "Qwen3 1.7B",
    listTruncated: true,
  });
  assert.equal(
    line,
    "Newest 50 recorded runs in Acme (older runs are not counted); step figures cover the newest 20 runs of Qwen3 1.7B.",
  );
  assert.doesNotMatch(line, /all runs/i);
});

test("the scope line is singular-safe, names the unlabelled group plainly and omits the older-runs clause when the list is complete", () => {
  const line = liveScopeLine({
    scopeName: "Acme",
    scope: scope({ runsListed: 1, stepRunsSampled: 1 }),
    modelLabel: null,
    listTruncated: false,
  });
  assert.equal(
    line,
    "Newest 1 recorded run in Acme; step figures cover the newest run with no model recorded.",
  );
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

test("the scope line says M of the newest N runs when fewer step snapshots loaded than were sampled", () => {
  const partial = liveScopeLine({
    scopeName: "Acme",
    scope: scope({ stepRunsSampled: 20, stepRunsCovered: 14 }),
    modelLabel: "Qwen3 1.7B",
    listTruncated: false,
  });
  assert.equal(
    partial,
    "Newest 50 recorded runs in Acme; step figures cover 14 of the newest 20 runs of Qwen3 1.7B.",
  );
  const none = liveScopeLine({
    scopeName: "Acme",
    scope: scope({ stepRunsSampled: 1, stepRunsCovered: 0, runsListed: 3 }),
    modelLabel: null,
    listTruncated: false,
  });
  assert.equal(
    none,
    "Newest 3 recorded runs in Acme; step figures cover 0 of the 1 newest run with no model recorded.",
  );
  const full = liveScopeLine({
    scopeName: "Acme",
    scope: scope({ stepRunsSampled: 20, stepRunsCovered: 20 }),
    modelLabel: "x",
    listTruncated: false,
  });
  assert.doesNotMatch(full, / of the newest 20/);
});

test("the unassigned scope says who records unassigned runs, not 'in Unassigned runs'", () => {
  const line = liveScopeLine({
    scopeName: "Unassigned runs",
    unassigned: true,
    scope: scope({ runsListed: 4, stepRunsSampled: 4, stepRunsCovered: 4 }),
    modelLabel: "alpha",
    listTruncated: false,
  });
  assert.equal(
    line,
    "Newest 4 runs, unassigned (recorded by platform principals or before accounts); step figures cover the newest 4 runs of alpha.",
  );
  assert.doesNotMatch(line, /in Unassigned runs/);
});

test("step coverage names how many sampled runs were read, singular-safe, and matches the scope line", () => {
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
  const line = liveScopeLine({
    scopeName: "Acme",
    scope: scope({ stepRunsCovered: 5, stepRunsSampled: 20 }),
    modelLabel: "Llama3 8B",
    listTruncated: false,
  });
  assert.ok(line.endsWith(`step figures cover ${cover(5, 20, "Llama3 8B")}.`));
});
