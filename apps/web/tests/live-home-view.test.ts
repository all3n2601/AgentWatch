import assert from "node:assert/strict";
import test from "node:test";
import {
  attributionLowerBound,
  coverageNotes,
  liveScopeLine,
  stepsLowerBound,
  stepTimingNote,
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
  stepsWithGaps: 0,
  ...patch,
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

test("timing wording separates 'no steps' from 'not final'", () => {
  assert.equal(stepTimingNote(steps()), null);
  assert.match(
    stepTimingNote(
      steps({
        total: 0,
        queueSeconds: null,
        executionSeconds: null,
        timingFinal: false,
      }),
    ) ?? "",
    /no steps have been reported/i,
  );
  const partial = stepTimingNote(steps({ timingFinal: false })) ?? "";
  assert.match(partial, /may still change/i);
  assert.doesNotMatch(partial, /incomplete/i);
  // Gaps are not "no steps" even when no step is counted.
  assert.match(
    stepTimingNote(steps({ total: 0, stepsWithGaps: 1, timingFinal: false })) ??
      "",
    /may still change/i,
  );
});

test("unavailable text always carries its reason and the em-dash prefix", () => {
  assert.equal(UNAVAILABLE_PREFIX, "Unavailable — ");
  assert.equal(
    unavailableText({ available: false, reason: "No baseline exists." }),
    "Unavailable — No baseline exists.",
  );
});
