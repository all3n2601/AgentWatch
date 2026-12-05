import assert from "node:assert/strict";
import test from "node:test";
import { attributionPageSchema } from "../lib/attribution-schema";
import { RULES_V1_NOTE } from "../lib/attribution-view";
import { runPageSchema, runSnapshotSchema } from "../lib/live-api-schema";
import {
  buildLiveOverview,
  LIVE_STEP_RUN_LIMIT,
  NO_MODEL_LABEL,
  resolveGroupKey,
  selectLiveGroup,
  stepSampleRunIds,
  type LiveOverview,
  type LiveRunListItem,
} from "../lib/live-overview";
import { readRunSnapshot } from "../lib/live-snapshot";
import type { LiveRunView } from "../lib/live-view";
import {
  attributionItem,
  attributionPage,
  attributionRecord,
  CONFIDENT_CPU,
  CONFIDENT_INFERENCE,
  CONFIDENT_NONE,
  EARLIER_KEY,
  featureRow,
  modelStatus,
  scored,
  unscored,
} from "./attribution-fixtures";
import {
  at,
  finishedStepView,
  runIdFor,
  runSnapshot,
  runSummary,
  stepEvent,
  stepView,
} from "./live-fixtures";

// Synthetic fixtures only: these tests exercise the view-model, not recorded evidence.

type RunOptions = {
  model?: string | null;
  state?: string;
  createdSecond?: number;
};

/** A run list item as the live API schema parses it, so fixtures cannot drift from the wire. */
function runs(
  specs: RunOptions[],
  firstNumber = 1,
): { runs: LiveRunListItem[]; ids: string[] } {
  const summaries = specs.map((spec, index) =>
    runSummary(
      runIdFor(firstNumber + index),
      firstNumber + index,
      spec.state ?? "completed",
      { model: spec.model, createdAt: at(spec.createdSecond ?? index) },
    ),
  );
  const page = runPageSchema.parse({ runs: summaries, next_cursor: null });
  return { runs: page.runs, ids: page.runs.map((run) => run.run_id) };
}

type StepSpec = {
  type?: "model_call" | "tool" | "retrieval" | "other";
  state?: "completed" | "failed" | "cancelled";
  queue?: number;
  execution?: number;
};

/** A loaded run view built through the real snapshot reader. */
function view(runId: string, steps: StepSpec[]): LiveRunView {
  const snapshot = runSnapshotSchema.parse(
    runSnapshot(
      {
        state: "completed",
        steps: steps.map((spec, index) =>
          finishedStepView(`step-${index}`, { runId, ...spec }),
        ),
      },
      runId,
    ),
  );
  return readRunSnapshot(snapshot, []);
}

const NO_ATTRIBUTIONS = new Map<string, never>();

function overviewOf(
  runList: LiveRunListItem[],
  {
    snapshots = new Map(),
    attributions = new Map(),
    selectedKey,
    listLimit = 50,
  }: Partial<Parameters<typeof buildLiveOverview>[0]> = {},
): LiveOverview {
  const overview = buildLiveOverview({
    runs: runList,
    listLimit,
    selectedKey,
    snapshots,
    attributions,
  });
  assert.notEqual(overview, null);
  return overview!;
}

function assertFinite(value: unknown, path = "overview") {
  if (typeof value === "number")
    assert.ok(Number.isFinite(value), `${path} is ${value}`);
  else if (Array.isArray(value))
    value.forEach((item, index) => assertFinite(item, `${path}[${index}]`));
  else if (value !== null && typeof value === "object")
    for (const [key, item] of Object.entries(value))
      assertFinite(item, `${path}.${key}`);
}

test("groups runs by registration.model with an unlabelled group that is never merged", () => {
  const { runs: list } = runs([
    { model: "alpha" },
    { model: "alpha" },
    { model: "beta" },
    {},
    { model: null },
    { model: "   " },
  ]);
  const selection = selectLiveGroup(list, {})!;
  const byLabel = new Map(selection.groups.map((g) => [g.label, g]));
  assert.equal(byLabel.get("alpha")?.runs, 2);
  assert.equal(byLabel.get("beta")?.runs, 1);
  // Absent, null and blank labels are one "no model recorded" group, not merged into a model.
  assert.equal(byLabel.get(null)?.runs, 3);
  assert.equal(byLabel.get(null)?.displayName, NO_MODEL_LABEL);
  assert.equal(selection.groups.length, 3);
  assert.equal(
    selection.groups.reduce((total, group) => total + group.runs, 0),
    list.length,
  );
  assert.equal(new Set(selection.groups.map((g) => g.key)).size, 3);
});

test('a label equal to "none" or containing spaces or unicode is its own group and selectable', () => {
  const labels = [
    "none",
    "unlabelled",
    NO_MODEL_LABEL,
    "my model  v2",
    "модель-日本語 🧪",
    " padded ",
  ];
  const { runs: list } = runs([...labels.map((model) => ({ model })), {}]);
  const selection = selectLiveGroup(list, {})!;
  assert.equal(selection.groups.length, labels.length + 1);
  for (const label of labels) {
    const picked = selectLiveGroup(list, { model: label })!;
    assert.equal(picked.selected.label, label);
    assert.equal(picked.selected.runs, 1);
  }
  const unlabelled = selectLiveGroup(list, { unlabelled: true })!;
  assert.equal(unlabelled.selected.label, null);
  // A label spelled like the unlabelled group's name is not the unlabelled group.
  const lookalike = selectLiveGroup(list, { model: NO_MODEL_LABEL })!;
  assert.equal(lookalike.selected.label, NO_MODEL_LABEL);
  assert.notEqual(lookalike.selected.key, unlabelled.selected.key);
  const names = selection.groups.map((group) => group.displayName);
  assert.equal(new Set(names).size, names.length, "display names are unique");
});

test("display names that would collide fall back to the quoted raw label", () => {
  const { runs: list } = runs([
    { model: "qwen3:1.7b" },
    { model: "Qwen3:1.7b" },
    { model: NO_MODEL_LABEL },
    {},
  ]);
  const { groups } = selectLiveGroup(list, {})!;
  const names = groups.map((group) => group.displayName);
  assert.equal(new Set(names).size, groups.length);
  assert.ok(names.includes(NO_MODEL_LABEL));
  assert.ok(names.some((name) => name.includes("qwen3:1.7b")));
  assert.ok(names.some((name) => name.includes("Qwen3:1.7b")));
});

test("the model label is shown exactly as the SDK recorded it, never prettified", () => {
  // Regression: the Home used the research dataset's friendly names, so "review-model:1b"
  // read as "Review-model 1B" and "qwen3:1.7b" and "Qwen3:1.7B" were both "Qwen3 1.7B".
  const labels = ["review-model:1b", "qwen3:1.7b", "Qwen3:1.7B", "gpt-4o"];
  const { runs: list } = runs(labels.map((model) => ({ model })));
  const { groups } = selectLiveGroup(list, {})!;
  for (const label of labels)
    assert.equal(
      groups.find((group) => group.label === label)?.displayName,
      label,
    );
  const overview = overviewOf(list);
  assert.equal(overview.selected.displayName, overview.selected.label);
});

test("selection falls back to the largest group and ignores an unknown requested label", () => {
  const { runs: list } = runs([
    { model: "alpha", createdSecond: 1 },
    { model: "beta", createdSecond: 2 },
    { model: "beta", createdSecond: 3 },
  ]);
  assert.equal(selectLiveGroup(list, {})!.selected.label, "beta");
  assert.equal(
    selectLiveGroup(list, { model: "does-not-exist" })!.selected.label,
    "beta",
  );
  assert.equal(
    selectLiveGroup(list, { model: "alpha" })!.selected.label,
    "alpha",
  );
  // An unlabelled request with no unlabelled runs is unknown too.
  assert.equal(
    selectLiveGroup(list, { unlabelled: true })!.selected.label,
    "beta",
  );
  // A request that names both is ambiguous; the unlabelled flag is the explicit one.
  const mixed = runs([{ model: "alpha" }, {}, {}]).runs;
  assert.equal(
    selectLiveGroup(mixed, { model: "alpha", unlabelled: true })!.selected
      .label,
    null,
  );
  assert.equal(selectLiveGroup([], {}), null);
});

test("ties for the largest group go to the newest run, then to the label", () => {
  const newest = runs([
    { model: "alpha", createdSecond: 1 },
    { model: "beta", createdSecond: 5 },
  ]).runs;
  assert.equal(selectLiveGroup(newest, {})!.selected.label, "beta");
  const sameTime = runs([
    { model: "beta", createdSecond: 3 },
    { model: "alpha", createdSecond: 3 },
    {},
  ]).runs;
  const { groups, selected } = selectLiveGroup(sameTime, {})!;
  assert.equal(selected.label, "alpha");
  assert.deepEqual(
    groups.map((group) => group.label),
    ["alpha", "beta", null],
  );
});

test("an unknown selectedKey falls back to the largest group instead of failing", () => {
  const { runs: list } = runs([{ model: "alpha" }, { model: "alpha" }, {}]);
  const overview = overviewOf(list, { selectedKey: "model:ghost" });
  assert.equal(overview.selected.label, "alpha");
  const picked = selectLiveGroup(list, { unlabelled: true })!;
  assert.equal(
    overviewOf(list, { selectedKey: picked.selected.key }).selected.label,
    null,
  );
});

test("state counts add up to the selected group's runs and in-progress is counted separately from completed", () => {
  const { runs: list } = runs([
    { model: "alpha", state: "queued" },
    { model: "alpha", state: "running" },
    { model: "alpha", state: "completed" },
    { model: "alpha", state: "completed" },
    { model: "alpha", state: "failed" },
    { model: "alpha", state: "cancelled" },
    { model: "beta", state: "failed" },
  ]);
  const overview = overviewOf(list, { selectedKey: "model:alpha" });
  assert.deepEqual(overview.states, {
    inProgress: 2,
    completed: 2,
    failed: 1,
    cancelled: 1,
  });
  const total = Object.values(overview.states).reduce((a, b) => a + b, 0);
  assert.equal(total, overview.selected.runs);
  assert.equal(overview.scope.runsListed, 7);
  assert.equal(overview.scope.listLimit, 50);
});

test("scope reports the newest recorded time over the whole list", () => {
  const { runs: list } = runs([
    { model: "a", createdSecond: 10 },
    { model: "b", createdSecond: 30 },
    { model: "a", createdSecond: 20 },
  ]);
  assert.equal(overviewOf(list).scope.newestRecordedAt, at(30));
  assert.equal(overviewOf(list).scope.oldestRecordedAt, at(10));
});

test("empty list returns null", () => {
  assert.equal(
    buildLiveOverview({
      runs: [],
      listLimit: 50,
      snapshots: new Map(),
      attributions: new Map(),
    }),
    null,
  );
});

test("the step sample is the newest runs of the selected group only", () => {
  const specs: RunOptions[] = [];
  for (let n = 0; n < 30; n += 1)
    specs.push({ model: "alpha", createdSecond: n });
  for (let n = 0; n < 5; n += 1)
    specs.push({ model: "beta", createdSecond: 100 + n });
  const { runs: list, ids } = runs(specs);
  const sample = stepSampleRunIds(list, "model:alpha");
  assert.equal(sample.length, LIVE_STEP_RUN_LIMIT);
  // Newest first, and only alpha runs: the newest alpha run is created at second 29.
  assert.equal(sample[0], ids[29]);
  assert.ok(sample.every((id) => ids.slice(0, 30).includes(id)));
  assert.equal(stepSampleRunIds(list, "model:alpha", 3).length, 3);
  assert.deepEqual(stepSampleRunIds(list, "model:ghost"), []);
});

test("steps are summed only over the snapshots that loaded and stepRunsCovered says how many", () => {
  const { runs: list, ids } = runs([
    { model: "alpha", createdSecond: 3 },
    { model: "alpha", createdSecond: 2 },
    { model: "alpha", createdSecond: 1 },
    { model: "beta", createdSecond: 9 },
  ]);
  const snapshots = new Map<string, LiveRunView | "failed">([
    [
      ids[0],
      view(ids[0], [
        { type: "model_call", queue: 1, execution: 2 },
        { type: "tool", queue: 0.5, execution: 1 },
      ]),
    ],
    [
      ids[1],
      view(ids[1], [{ type: "retrieval", queue: 0.25, execution: 0.5 }]),
    ],
    [ids[2], "failed"],
    // A snapshot of another model's run is outside the sample and never counted.
    [ids[3], view(ids[3], [{}, {}, {}, {}])],
  ]);
  const overview = overviewOf(list, { snapshots, selectedKey: "model:alpha" });
  assert.equal(overview.scope.stepRunsCovered, 2);
  assert.equal(overview.scope.stepRunsSampled, 3);
  assert.equal(overview.scope.stepRunLimit, LIVE_STEP_RUN_LIMIT);
  assert.ok(overview.steps.available);
  const steps = overview.steps.value;
  assert.equal(steps.total, 3);
  assert.deepEqual(
    Object.fromEntries(steps.byType.map((entry) => [entry.id, entry.value])),
    { model_call: 1, tool: 1, retrieval: 1, other: 0 },
  );
  assert.deepEqual(
    Object.fromEntries(steps.byState.map((entry) => [entry.id, entry.value])),
    { queued: 0, running: 0, completed: 3, failed: 0, cancelled: 0 },
  );
  assert.equal(steps.queueSeconds, 1.75);
  assert.equal(steps.executionSeconds, 3.5);
  assert.equal(steps.queueMeasuredSteps, 3);
  assert.equal(steps.executionMeasuredSteps, 3);
  assert.equal(steps.timingFinal, true);
  assert.ok(steps.byType.every((entry) => entry.label.length > 0));
});

test("a failed snapshot degrades to an honest count, not zero steps", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }, { model: "alpha" }]);
  const allFailed = overviewOf(list, {
    snapshots: new Map([
      [ids[0], "failed"],
      [ids[1], "failed"],
    ]),
  });
  assert.equal(allFailed.steps.available, false);
  assert.ok(
    !allFailed.steps.available &&
      /could not be read/i.test(allFailed.steps.reason),
  );
  assert.equal(allFailed.scope.stepRunsCovered, 0);
  assert.equal(allFailed.scope.stepRunsSampled, 2);
  // Never fetched is the same as unread: not zero steps either.
  const notFetched = overviewOf(list);
  assert.equal(notFetched.steps.available, false);
  assert.equal(notFetched.scope.stepRunsCovered, 0);
});

test("a snapshot for the wrong run is not counted for this run", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const overview = overviewOf(list, {
    snapshots: new Map([[ids[0], view(runIdFor(999), [{}, {}])]]),
  });
  assert.equal(overview.scope.stepRunsCovered, 0);
  assert.equal(overview.steps.available, false);
});

test("a run with zero steps contributes zero steps without NaN", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const overview = overviewOf(list, {
    snapshots: new Map([[ids[0], view(ids[0], [])]]),
  });
  assert.equal(overview.scope.stepRunsCovered, 1);
  assert.ok(overview.steps.available);
  assert.equal(overview.steps.value.total, 0);
  // Nothing was timed, so the timing is unmeasured rather than a zero.
  assert.equal(overview.steps.value.queueSeconds, null);
  assert.equal(overview.steps.value.executionSeconds, null);
  assertFinite(overview);
});

test("unmeasured step timing stays null rather than zero, and partial totals are flagged", () => {
  const { runs: list, ids } = runs([{ model: "alpha", state: "running" }]);
  const overview = overviewOf(list, {
    snapshots: new Map([[ids[0], view(ids[0], [{ queue: 0, execution: 0 }])]]),
  });
  assert.ok(overview.steps.available);
  // A measured zero is a zero.
  assert.equal(overview.steps.value.queueSeconds, 0);
  assert.equal(overview.steps.value.executionSeconds, 0);
  // The run is still running, so the totals are not final.
  assert.equal(overview.steps.value.timingFinal, false);
});

test("any model value that names no group resolves to the same group as no model", () => {
  const { runs: list } = runs([
    { model: "alpha", createdSecond: 1 },
    { model: "alpha", createdSecond: 2 },
    { model: "beta", createdSecond: 3 },
  ]);
  const keys = selectLiveGroup(list, {})!.groups.map((group) => group.key);
  assert.deepEqual(keys, ["model:alpha", "model:beta"]);
  for (const junk of ["a1", "a2", "", "model:alpha ", "unlabelled", "BETA"])
    assert.equal(resolveGroupKey(keys, { model: junk }), "model:alpha", junk);
  assert.equal(resolveGroupKey(keys, { model: "beta" }), "model:beta");
  // `unlabelled` without such a group also falls back to the largest.
  assert.equal(resolveGroupKey(keys, { unlabelled: true }), "model:alpha");
  assert.equal(resolveGroupKey([], { model: "beta" }), null);
});

test("timing caveats name why totals are not final: open run, no steps, or steps without a timing", () => {
  const caveatsOf = (
    state: string,
    snapshot: (runId: string) => LiveRunView,
  ) => {
    const { runs: list, ids } = runs([{ model: "alpha", state }]);
    const overview = overviewOf(list, {
      snapshots: new Map([[ids[0], snapshot(ids[0])]]),
    });
    assert.ok(overview.steps.available);
    return overview.steps.value;
  };
  const closedWithSteps = caveatsOf("completed", (id) =>
    view(id, [{ queue: 1, execution: 2 }]),
  );
  assert.equal(closedWithSteps.timingFinal, true);
  assert.deepEqual(closedWithSteps.timingCaveats, {
    openRuns: 0,
    runsWithoutSteps: 0,
    runsWithUnfinishedSteps: 0,
    runsWithUntimedSteps: 0,
  });
  const open = caveatsOf("running", (id) => view(id, [{}]));
  assert.equal(open.timingCaveats.openRuns, 1);
  // A closed run with no steps is "no steps", not "still open".
  const empty = caveatsOf("completed", (id) => view(id, []));
  assert.equal(empty.timingFinal, false);
  assert.deepEqual(empty.timingCaveats, {
    openRuns: 0,
    runsWithoutSteps: 1,
    runsWithUnfinishedSteps: 0,
    runsWithUntimedSteps: 0,
  });
  // A finished step that never reported when it started has no queue time to sum.
  const untimed = caveatsOf("completed", (id) =>
    readRunSnapshot(
      runSnapshotSchema.parse(
        runSnapshot(
          {
            state: "completed",
            steps: [
              stepView(
                stepEvent("step-0", 2, "completed", {
                  runId: id,
                  submitted: 0,
                  finished: 1,
                }),
              ),
            ],
          },
          id,
        ),
      ),
      [],
    ),
  );
  assert.equal(untimed.timingCaveats.openRuns, 0);
  assert.equal(untimed.timingCaveats.runsWithUntimedSteps, 1);
  assert.equal(untimed.timingFinal, false);
});

test("slowdown and outcomes are always Unavailable with a reason", () => {
  const { runs: list } = runs([{ model: "alpha", state: "completed" }]);
  const overview = overviewOf(list);
  for (const reading of [overview.slowdown, overview.outcomes]) {
    assert.equal(reading.available, false);
    assert.ok(reading.reason.length > 20);
  }
  assert.match(overview.slowdown.reason, /baseline/i);
  assert.match(overview.outcomes.reason, /pass|fail/i);
  assert.doesNotMatch(overview.outcomes.reason, /\bpassed\b.*\bcompleted\b/i);
});

function pageFor(
  runId: string,
  items: ReturnType<typeof attributionItem>[],
  options: Parameters<typeof attributionPage>[2] = {},
) {
  return attributionPageSchema.parse(attributionPage(runId, items, options));
}

const row = (
  runId: string,
  stepId: string,
  sequence: number,
  {
    verdict = "none",
    status = "present",
    model = scored(CONFIDENT_NONE),
    servingKey,
    rulesVersion,
  }: {
    verdict?: string;
    status?: string;
    model?: ReturnType<typeof scored>;
    servingKey?: string;
    rulesVersion?: string;
  } = {},
) => {
  const feature =
    status === "present"
      ? featureRow(runId, stepId)
      : featureRow(runId, stepId, {
          status,
          sampleCount: 0,
          coverage: null,
          pressure: null,
          throttledUsec: null,
        });
  return attributionItem(
    sequence,
    attributionRecord(runId, stepId, { verdict, feature, model, rulesVersion }),
    servingKey === undefined ? {} : { servingKey },
  );
};

test("telemetry is unavailable until at least one attribution row exists, and its denominator is the rows, not the steps", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const snapshots = new Map([[ids[0], view(ids[0], [{}, {}, {}, {}, {}])]]);
  const pending = overviewOf(list, {
    snapshots,
    attributions: new Map([[ids[0], pageFor(ids[0], [])]]),
  });
  assert.equal(pending.telemetry.available, false);
  assert.match(
    !pending.telemetry.available ? pending.telemetry.reason : "",
    /no step attributions/i,
  );
  assert.equal(pending.ruleBaseline.available, false);
  assert.equal(pending.learnedModel.available, false);

  const withRows = overviewOf(list, {
    snapshots,
    attributions: new Map([
      [
        ids[0],
        pageFor(ids[0], [
          row(ids[0], "step-0", 1),
          row(ids[0], "step-1", 2, { status: "missing" }),
          row(ids[0], "step-2", 3, { status: "no_overlap" }),
        ]),
      ],
    ]),
  });
  assert.ok(withRows.telemetry.available);
  // Three rows exist for five steps: the denominator is the three rows.
  assert.deepEqual(
    {
      present: withRows.telemetry.value.present,
      of: withRows.telemetry.value.of,
    },
    { present: 1, of: 3 },
  );
  assert.equal(withRows.attributionCoverage.runsRead, 1);
});

test("a failed or never-fetched attribution page is unavailable with its own reason", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const failed = overviewOf(list, {
    attributions: new Map([[ids[0], "failed"]]),
  });
  assert.equal(failed.telemetry.available, false);
  assert.match(
    !failed.telemetry.available ? failed.telemetry.reason : "",
    /could not be read/i,
  );
  assert.equal(failed.attributionCoverage.runsFailed, 1);
  assert.equal(failed.attributionCoverage.runsRead, 0);
  const none = overviewOf(list, { attributions: NO_ATTRIBUTIONS });
  assert.equal(none.telemetry.available, false);
});

test("rows written under another serving key, malformed rows and a truncated page are not counted as current", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const attributions = new Map([
    [
      ids[0],
      pageFor(
        ids[0],
        [
          row(ids[0], "step-0", 1),
          row(ids[0], "step-1", 2, { servingKey: EARLIER_KEY }),
          // Not a valid record: only its sequence is certain.
          {
            sequence: 3,
            serving_key: "c".repeat(64),
            record: { step_id: "x" },
          },
        ],
        { nextCursor: 3 },
      ),
    ],
  ]);
  const overview = overviewOf(list, { attributions });
  assert.ok(overview.telemetry.available);
  assert.equal(overview.telemetry.value.of, 1);
  assert.equal(overview.attributionCoverage.otherServingKeyRows, 1);
  assert.equal(overview.attributionCoverage.malformedRows, 1);
  assert.equal(overview.attributionCoverage.runsTruncated, 1);
});

test("the reason no attribution counts says whether none were recorded, are waiting, or more exist", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const reasonFor = (items: ReturnType<typeof row>[], nextCursor?: number) => {
    const overview = overviewOf(list, {
      attributions: new Map([
        [
          ids[0],
          pageFor(
            ids[0],
            items,
            nextCursor === undefined ? {} : { nextCursor },
          ),
        ],
      ]),
    });
    assert.equal(overview.telemetry.available, false);
    return overview.telemetry.available ? "" : overview.telemetry.reason;
  };
  // Nothing at all: the one case that says none have been recorded.
  assert.match(reasonFor([]), /No step attributions have been recorded yet/);
  // Only rows from an earlier served configuration: recorded, waiting to be re-scored.
  const earlier = reasonFor([
    row(ids[0], "step-0", 1, { servingKey: EARLIER_KEY }),
    row(ids[0], "step-1", 2, { servingKey: EARLIER_KEY }),
  ]);
  assert.match(earlier, /2 attribution rows .* were recorded under an earlier/);
  assert.match(earlier, /waiting to be re-scored/);
  assert.doesNotMatch(earlier, /No step attributions have been recorded/);
  // A truncated first page of other-configuration rows must not claim none exist.
  const truncated = reasonFor(
    [
      row(ids[0], "step-0", 1, { servingKey: EARLIER_KEY }),
      row(ids[0], "step-1", 2, { servingKey: EARLIER_KEY }),
    ],
    2,
  );
  assert.match(
    truncated,
    /None of the first 2 attribution rows read were usable for the current configuration, and more rows exist/,
  );
  assert.doesNotMatch(truncated, /No step attributions have been recorded/);
  // Malformed rows only.
  const malformed = reasonFor([
    {
      sequence: 1,
      serving_key: "c".repeat(64),
      record: { step_id: "x" },
    } as unknown as ReturnType<typeof row>,
  ]);
  assert.match(malformed, /1 malformed row could not be used/);
  assert.doesNotMatch(malformed, /No step attributions have been recorded/);
});

test("rule baseline reports version and cpu_sandbox vs none and carries the rules coverage note", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const overview = overviewOf(list, {
    attributions: new Map([
      [
        ids[0],
        pageFor(ids[0], [
          row(ids[0], "step-0", 1, { verdict: "cpu_sandbox" }),
          row(ids[0], "step-1", 2, { verdict: "cpu_sandbox" }),
          row(ids[0], "step-2", 3, { verdict: "none" }),
        ]),
      ],
    ]),
  });
  assert.ok(overview.ruleBaseline.available);
  const baseline = overview.ruleBaseline.value;
  assert.equal(baseline.cpuSandbox, 2);
  assert.equal(baseline.none, 1);
  assert.equal(baseline.other, 0);
  assert.equal(baseline.of, 3);
  assert.match(baseline.version, /^rules-v1/);
  assert.equal(baseline.note, RULES_V1_NOTE);
});

test("a rules version without a coverage note says so instead of borrowing rules-v1's", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const overview = overviewOf(list, {
    attributions: new Map([
      [
        ids[0],
        pageFor(ids[0], [
          row(ids[0], "step-0", 1, {
            verdict: "inference",
            rulesVersion: "rules-v9",
          }),
        ]),
      ],
    ]),
  });
  assert.ok(overview.ruleBaseline.available);
  assert.equal(overview.ruleBaseline.value.other, 1);
  assert.equal(overview.ruleBaseline.value.version, "rules-v9");
  assert.doesNotMatch(
    overview.ruleBaseline.value.note,
    /CPU sandbox contention/,
  );
  assert.match(overview.ruleBaseline.value.note, /rules-v9/);
});

test("learned model is unavailable unless the attribution page reports it promoted", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const items = (id: string) => [
    row(id, "step-0", 1, { model: scored(CONFIDENT_INFERENCE) }),
  ];
  for (const state of [
    "not_configured",
    "not_promoted_refused",
    "ready_not_promoted",
    "load_failed",
  ] as const) {
    const overview = overviewOf(list, {
      attributions: new Map([
        [ids[0], pageFor(ids[0], items(ids[0]), { model: modelStatus(state) })],
      ]),
    });
    assert.equal(overview.learnedModel.available, false, state);
    assert.ok(
      !overview.learnedModel.available &&
        overview.learnedModel.reason.length > 20,
    );
  }
  assert.equal(
    overviewOf(list, { attributions: new Map([[ids[0], "failed"]]) })
      .learnedModel.available,
    false,
  );
});

test("a promoted model with scored rows is reported, labelled by its state, with abstentions apart", () => {
  const { runs: list, ids } = runs([{ model: "alpha" }]);
  const rows = [
    row(ids[0], "step-0", 1, {
      verdict: "cpu_sandbox",
      model: scored(CONFIDENT_CPU, { state: "ready_promoted" }),
    }),
    row(ids[0], "step-1", 2, {
      model: scored(
        { none: 0.3, cpu_sandbox: 0.58, inference: 0.07, retrieval: 0.05 },
        { state: "ready_promoted" },
      ),
    }),
    row(ids[0], "step-2", 3, {
      model: unscored("unavailable", {
        state: "ready_promoted",
        reason: "prediction_failed",
      }),
    }),
  ];
  const overview = overviewOf(list, {
    attributions: new Map([
      [ids[0], pageFor(ids[0], rows, { model: modelStatus("ready_promoted") })],
    ]),
  });
  assert.ok(overview.learnedModel.available);
  assert.deepEqual(overview.learnedModel.value, {
    state: "ready_promoted",
    predicted: 1,
    abstained: 1,
    unscored: 1,
    of: 3,
  });
  // A promoted model with nothing scored has no reading.
  const none = overviewOf(list, {
    attributions: new Map([
      [
        ids[0],
        pageFor(
          ids[0],
          [
            row(ids[0], "step-0", 1, {
              model: unscored("unavailable", {
                state: "ready_promoted",
                reason: "prediction_failed",
              }),
            }),
          ],
          { model: modelStatus("ready_promoted") },
        ),
      ],
    ]),
  });
  assert.equal(none.learnedModel.available, false);
});

test("no value is ever NaN or Infinity", () => {
  const states = ["queued", "running", "completed", "failed", "cancelled"];
  const labels: (string | null | undefined)[] = [undefined, null, "a", "none"];
  let cases = 0;
  for (const count of [1, 2, 4])
    for (const stepCount of [0, 1, 3])
      for (const failed of [false, true])
        for (const withAttributions of [false, true]) {
          const { runs: list, ids } = runs(
            Array.from({ length: count }, (_, index) => ({
              model: labels[index % labels.length],
              state: states[index % states.length],
            })),
          );
          const snapshots = new Map<string, LiveRunView | "failed">();
          const attributions = new Map<
            string,
            ReturnType<typeof pageFor> | "failed"
          >();
          ids.forEach((id, index) => {
            snapshots.set(
              id,
              failed && index === 0
                ? "failed"
                : view(
                    id,
                    Array.from({ length: stepCount }, () => ({
                      queue: 0,
                      execution: 0,
                    })),
                  ),
            );
            if (withAttributions)
              attributions.set(
                id,
                index === 0 && failed
                  ? "failed"
                  : pageFor(
                      id,
                      Array.from({ length: stepCount }, (_, step) =>
                        row(id, `step-${step}`, step + 1),
                      ),
                    ),
              );
          });
          // Every group, selected in turn.
          for (const group of selectLiveGroup(list, {})!.groups) {
            const overview = overviewOf(list, {
              snapshots,
              attributions,
              selectedKey: group.key,
            });
            assertFinite(overview);
            cases += 1;
          }
        }
  assert.ok(cases > 50);
});

test("the live registration schema accepts runs with and without a model label", () => {
  const page = runPageSchema.parse({
    runs: [
      runSummary(runIdFor(1), 1, "running", { model: "m" }),
      runSummary(runIdFor(2), 2, "running", { model: null }),
      runSummary(runIdFor(3), 3, "running"),
    ],
    next_cursor: null,
  });
  assert.deepEqual(
    page.runs.map((run) => run.registration.model),
    ["m", null, undefined],
  );
  assert.equal(
    runPageSchema.safeParse({
      runs: [runSummary(runIdFor(4), 4, "running", { model: 5 as never })],
      next_cursor: null,
    }).success,
    false,
  );
});
