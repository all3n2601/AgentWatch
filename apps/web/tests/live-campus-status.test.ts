import assert from "node:assert/strict";
import test from "node:test";
import { campusStages, campusTraffic } from "../lib/campus-status";
import {
  LIVE_CAMPUS_CAPTION,
  LIVE_CAMPUS_INTERACTIVE_CAPTION,
  LIVE_LEGEND_ITEMS,
  liveCampusLabels,
  liveCampusStages,
  liveCampusTraffic,
} from "../lib/live-campus-status";
import type { LiveOverview } from "../lib/live-overview";
import type { ModelOverview } from "../lib/model-overview";

// Synthetic overviews for tests only; they are not recorded-run evidence.

type Steps = Extract<LiveOverview["steps"], { available: true }>["value"];
type States = LiveOverview["states"];

const steps = (patch: Partial<Steps> = {}): Steps => ({
  total: 6,
  byType: [
    { id: "model_call", label: "Model calls", value: 2 },
    { id: "tool", label: "Tool calls", value: 3 },
    { id: "retrieval", label: "Retrieval calls", value: 1 },
    { id: "other", label: "Other", value: 0 },
  ],
  byState: [],
  queueSeconds: 1,
  executionSeconds: 2,
  queueMeasuredSteps: 6,
  executionMeasuredSteps: 6,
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

function overview(
  patch: {
    states?: Partial<States>;
    steps?: LiveOverview["steps"];
    runsListed?: number;
    scope?: Partial<LiveOverview["scope"]>;
    selected?: Partial<LiveOverview["selected"]>;
  } = {},
): LiveOverview {
  const states = {
    inProgress: 0,
    completed: 7,
    failed: 3,
    cancelled: 0,
    ...patch.states,
  };
  const runs =
    states.inProgress + states.completed + states.failed + states.cancelled;
  return {
    scope: {
      runsListed: patch.runsListed ?? 12,
      listLimit: 50,
      stepRunsCovered: 4,
      stepRunsSampled: 4,
      stepRunLimit: 20,
      newestRecordedAt: null,
      oldestRecordedAt: null,
      ...patch.scope,
    },
    groups: [],
    selected: {
      key: "model:qwen3:1.7b",
      label: "qwen3:1.7b",
      displayName: "Qwen3 1.7B",
      runs,
      ...patch.selected,
    },
    states,
    steps: patch.steps ?? { available: true, value: steps() },
    attributionCoverage: {
      runsSampled: 0,
      runsRead: 0,
      runsFailed: 0,
      runsTruncated: 0,
      malformedRows: 0,
      otherServingKeyRows: 0,
    },
    telemetry: { available: false, reason: "n/a" },
    ruleBaseline: { available: false, reason: "n/a" },
    learnedModel: { available: false, reason: "n/a" },
    slowdown: { available: false, reason: "n/a" },
    outcomes: { available: false, reason: "n/a" },
  };
}

const unavailableSteps: LiveOverview["steps"] = {
  available: false,
  reason: "Step details could not be read for any of the 2 sampled runs.",
};

const text = (stage: { summary: string; facts: { value: string }[] }) =>
  [stage.summary, ...stage.facts.map((fact) => fact.value)].join(" | ");
const fact = (
  stage: { facts: { label: string; value: string }[] },
  label: string,
) => stage.facts.find((item) => item.label === label)?.value;

test("the gateway counts listed runs as a newest-N sample, never all runs", () => {
  const { gateway } = liveCampusStages(overview({ runsListed: 12 }));
  assert.equal(gateway.tone, "info");
  assert.equal(gateway.summary, "12 runs listed");
  assert.equal(fact(gateway, "Runs listed"), "12");
  assert.equal(fact(gateway, "Runs in the selected group"), "10");
  assert.equal(fact(gateway, "Steps recorded"), "6");
  assert.equal(
    fact(gateway, "Step figures from"),
    "the newest 4 runs of Qwen3 1.7B",
  );
  assert.doesNotMatch(text(gateway), /Measured steps/);
  assert.doesNotMatch(text(gateway), /all runs/i);
  assert.equal(
    liveCampusStages(overview({ runsListed: 1 })).gateway.summary,
    "1 run listed",
  );
});

test("the gateway omits measured steps when step details are unavailable", () => {
  const { gateway } = liveCampusStages(overview({ steps: unavailableSteps }));
  assert.equal(fact(gateway, "Steps recorded"), undefined);
  assert.deepEqual(
    gateway.facts.map((item) => item.label),
    ["Runs listed", "Runs in the selected group"],
  );
});

test("model, retrieval and tool stages show recorded call counts and are never judged", () => {
  const stages = liveCampusStages(overview());
  const unjudged = "; excess wait is not measured for live runs";
  assert.equal(
    stages.model.summary,
    `2 model calls recorded across 4 sampled runs${unjudged}`,
  );
  assert.equal(
    stages.retrieval.summary,
    `1 retrieval call recorded across 4 sampled runs${unjudged}`,
  );
  assert.equal(
    stages.cpuTool.summary,
    `3 tool calls recorded across 4 sampled runs${unjudged}`,
  );
  for (const id of ["model", "retrieval", "cpuTool"] as const) {
    const stage = stages[id];
    // No clean-replay baseline exists for a live run, so no stage can be judged.
    assert.equal(stage.tone, null, id);
    assert.equal(stage.statusWord, "Not judged", id);
    assert.equal(fact(stage, "Excess wait"), "Unavailable", id);
    assert.match(stage.summary, /excess wait is not measured for live runs/i);
    assert.doesNotMatch(text(stage), /baseline|waited|passed/i, id);
  }
  assert.equal(fact(stages.model, "Model calls"), "2");
  assert.equal(fact(stages.retrieval, "Retrieval calls"), "1");
  assert.equal(fact(stages.cpuTool, "Tool calls"), "3");
});

test("a measured zero call count is stated as zero, not as unavailable", () => {
  const zero = steps({
    total: 0,
    byType: [
      { id: "model_call", label: "Model calls", value: 0 },
      { id: "tool", label: "Tool calls", value: 0 },
      { id: "retrieval", label: "Retrieval calls", value: 0 },
    ],
  });
  const stage = liveCampusStages(
    overview({ steps: { available: true, value: zero } }),
  ).model;
  assert.equal(fact(stage, "Model calls"), "0");
  assert.match(stage.summary, /^0 model calls recorded/);
});

test("call counts are lower bounds while steps wait for a missing revision", () => {
  const stages = liveCampusStages(
    overview({
      steps: { available: true, value: steps({ stepsWithGaps: 2 }) },
    }),
  );
  assert.equal(fact(stages.model, "Model calls"), "at least 2");
  assert.match(stages.model.summary, /^at least 2 model calls recorded/);
});

test("call counts name the runs they cover and are lower bounds when some sampled runs were not read", () => {
  // A group of 30 runs: 20 sampled, only 5 of whose snapshots loaded.
  const partial = liveCampusStages(
    overview({
      scope: { stepRunsCovered: 5, stepRunsSampled: 20 },
      selected: { displayName: "Llama3 8B", label: "llama3:8b", runs: 30 },
    }),
  );
  for (const id of ["model", "retrieval", "cpuTool"] as const) {
    const stage = partial[id];
    assert.match(
      stage.summary,
      /^at least \d+ .* recorded across 5 of 20 sampled runs;/,
      id,
    );
    assert.equal(
      fact(stage, "Step figures from"),
      "5 of the newest 20 runs of Llama3 8B",
      id,
    );
  }
  assert.equal(fact(partial.model, "Model calls"), "at least 2");
  assert.equal(fact(partial.gateway, "Steps recorded"), "at least 6");
  assert.equal(
    fact(partial.gateway, "Step figures from"),
    "5 of the newest 20 runs of Llama3 8B",
  );

  // Every sampled run read: exact, no "at least", and the sample is still named.
  const full = liveCampusStages(
    overview({ scope: { stepRunsCovered: 20, stepRunsSampled: 20 } }),
  );
  assert.equal(fact(full.model, "Model calls"), "2");
  assert.match(
    full.model.summary,
    /^2 model calls recorded across 20 sampled runs;/,
  );
  assert.equal(fact(full.gateway, "Steps recorded"), "6");
  assert.equal(
    fact(full.model, "Step figures from"),
    "the newest 20 runs of Qwen3 1.7B",
  );
  assert.doesNotMatch(text(full.model), /at least/);

  // A single sampled run is singular; the unlabelled group says so.
  const single = liveCampusStages(
    overview({
      scope: { stepRunsCovered: 1, stepRunsSampled: 1 },
      selected: { label: null, displayName: "No model recorded", runs: 1 },
    }),
  );
  assert.match(single.model.summary, /across 1 sampled run;/);
  assert.equal(
    fact(single.model, "Step figures from"),
    "the newest run with no model recorded",
  );
});

test("no run read at all leaves every step figure Unavailable, with no coverage claim", () => {
  const none = liveCampusStages(
    overview({
      steps: unavailableSteps,
      scope: { stepRunsCovered: 0, stepRunsSampled: 20 },
    }),
  );
  for (const id of ["model", "retrieval", "cpuTool"] as const) {
    assert.equal(fact(none[id], "Step figures from"), undefined, id);
    assert.doesNotMatch(none[id].summary, /sampled runs/, id);
  }
  assert.equal(fact(none.gateway, "Steps recorded"), undefined);
  assert.equal(fact(none.gateway, "Step figures from"), undefined);
});

test("the chip names carry the coverage, so a chip read alone is not mistaken for the group's runs", () => {
  const input = overview({
    scope: { stepRunsCovered: 5, stepRunsSampled: 20 },
    selected: { displayName: "Llama3 8B", label: "llama3:8b", runs: 30 },
  });
  const name = `${liveCampusLabels(input).model}: ${liveCampusStages(input).model.summary}`;
  assert.equal(
    name,
    "Llama3 8B · 30 runs: at least 2 model calls recorded across 5 of 20 sampled runs; excess wait is not measured for live runs",
  );
});

test("unavailable steps make every call-count stage say Unavailable, never zero", () => {
  const stages = liveCampusStages(overview({ steps: unavailableSteps }));
  for (const id of ["model", "retrieval", "cpuTool"] as const) {
    const stage = stages[id];
    assert.equal(stage.tone, null, id);
    assert.equal(stage.statusWord, "Unavailable", id);
    assert.match(stage.summary, /Unavailable/, id);
    assert.equal(stage.facts[0].value, "Unavailable", id);
    assert.equal(fact(stage, "Excess wait"), "Unavailable", id);
    assert.doesNotMatch(text(stage), /\b0\b/, id);
  }
});

test("the complete stage counts run states apart and never says passed", () => {
  const { complete } = liveCampusStages(
    overview({
      states: { inProgress: 1, completed: 6, failed: 2, cancelled: 4 },
    }),
  );
  assert.equal(fact(complete, "Completed"), "6");
  assert.equal(fact(complete, "Failed"), "2");
  assert.equal(fact(complete, "Cancelled"), "4");
  assert.equal(fact(complete, "In progress"), "1");
  // Share of the finished (completed or failed) runs: 2 of 8.
  assert.equal(complete.summary, "2 of 8 finished runs failed");
  assert.equal(fact(complete, "Failed share of finished runs"), "25.0%");
  assert.match(
    fact(complete, "Left out of that share") ?? "",
    /4 cancelled · 1 in progress/,
  );
  assert.equal(complete.tone, "danger");
  assert.doesNotMatch(text(complete), /pass/i);
});

test("the complete stage has no tone until a run has completed or failed", () => {
  for (const states of [
    { inProgress: 3, completed: 0, failed: 0, cancelled: 0 },
    { inProgress: 0, completed: 0, failed: 0, cancelled: 2 },
  ]) {
    const { complete } = liveCampusStages(overview({ states }));
    assert.equal(complete.tone, null);
    assert.match(complete.summary, /No run has completed or failed/);
    assert.equal(complete.statusWord, "Not judged");
  }
  const none = liveCampusStages(
    overview({
      states: { inProgress: 0, completed: 0, failed: 0, cancelled: 0 },
    }),
  ).complete;
  assert.equal(none.tone, null);
});

test("the failed share leaves in-progress and cancelled runs out", () => {
  const withNoise = liveCampusStages(
    overview({
      states: { inProgress: 50, completed: 9, failed: 1, cancelled: 50 },
    }),
  ).complete;
  const clean = liveCampusStages(
    overview({
      states: { inProgress: 0, completed: 9, failed: 1, cancelled: 0 },
    }),
  ).complete;
  assert.equal(withNoise.summary, "1 of 10 finished runs failed");
  assert.equal(withNoise.tone, clean.tone);
  assert.equal(
    fact(withNoise, "Failed share of finished runs"),
    fact(clean, "Failed share of finished runs"),
  );
});

test("a group with no failures is judged healthy only when runs have finished", () => {
  const { complete } = liveCampusStages(
    overview({
      states: { inProgress: 0, completed: 4, failed: 0, cancelled: 0 },
    }),
  );
  assert.equal(complete.tone, "success");
  assert.equal(complete.summary, "0 of 4 finished runs failed");
});

test("the middle roads carry no flagged beads because excess wait is not measured", () => {
  for (const patch of [
    {},
    { steps: unavailableSteps },
    { states: { failed: 9 } },
  ]) {
    const traffic = liveCampusTraffic(overview(patch));
    for (const road of ["ingress", "model", "retrieval", "tool"]) {
      assert.deepEqual(
        traffic[road],
        { base: "normal", flag: "normal", flagShare: 0 },
        road,
      );
    }
  }
});

test("the exit road flags failed runs in proportion to completed plus failed", () => {
  const { egress } = liveCampusTraffic(
    overview({
      states: { inProgress: 5, completed: 6, failed: 2, cancelled: 9 },
    }),
  );
  assert.equal(egress.base, "normal");
  assert.equal(egress.flag, "failed");
  assert.equal(egress.flagShare, 2 / 8);
  // No outcome is called "passed": a live run has no task result.
  assert.notEqual(egress.base, "passed");
  const none = liveCampusTraffic(
    overview({
      states: { inProgress: 3, completed: 0, failed: 0, cancelled: 1 },
    }),
  ).egress;
  assert.equal(none.flagShare, 0);
});

test("every road id the dataset campus draws also has live traffic", () => {
  const dataset = campusTraffic({
    runs: 1,
    steps: 1,
    outcomes: { passed: 1, failed: 0, unrecorded: 0 },
    stages: {
      model: { calls: 1, excessSteps: 0 },
      retrieval: { calls: 1, excessSteps: 0 },
      cpuTool: { calls: 1, excessSteps: 0 },
    },
  } as unknown as ModelOverview);
  assert.deepEqual(
    Object.keys(liveCampusTraffic(overview())).sort(),
    Object.keys(dataset).sort(),
  );
});

test("the legend and caption describe live traffic without pass or excess wait", () => {
  const labels = LIVE_LEGEND_ITEMS.map((item) => item.label).join(" | ");
  assert.doesNotMatch(labels, /pass|excess/i);
  assert.match(labels, /failed run/i);
  for (const caption of [
    LIVE_CAMPUS_CAPTION,
    LIVE_CAMPUS_INTERACTIVE_CAPTION,
  ]) {
    assert.match(caption, /excess wait not measured for live runs/i);
    assert.doesNotMatch(caption, /release|baseline/i);
    // One sentence: a single full stop at the end and no "·" joining a second clause.
    assert.match(caption, /^[^.·]+\.$/);
  }
  assert.match(LIVE_CAMPUS_INTERACTIVE_CAPTION, /select a building/);
});

test("stage labels name the model and cut a very long model name", () => {
  const labels = liveCampusLabels(overview({ selected: { runs: 10 } }));
  assert.equal(labels.model, "Qwen3 1.7B · 10 runs");
  assert.equal(labels.gateway, "Agent gateway");
  assert.equal(labels.complete, "Complete");
  const long = liveCampusLabels(
    overview({
      selected: { displayName: "ünbröken".repeat(16), runs: 1 },
    }),
  );
  assert.ok(Array.from(long.model).length <= 40, long.model);
  assert.match(long.model, /… · 1 run$/);
});

test("no stage, label or road holds NaN or Infinity across many run-state mixes", () => {
  let seed = 7;
  const next = (max: number) => {
    seed = (seed * 1103515245 + 12345) % 2147483648;
    return seed % (max + 1);
  };
  for (let i = 0; i < 300; i++) {
    const states = {
      inProgress: next(5) === 0 ? 0 : next(40),
      completed: next(3) === 0 ? 0 : next(200),
      failed: next(3) === 0 ? 0 : next(200),
      cancelled: next(3) === 0 ? 0 : next(40),
    };
    const input = overview({
      states,
      steps: next(4) === 0 ? unavailableSteps : undefined,
      runsListed: next(50),
    });
    const stages = liveCampusStages(input);
    const traffic = liveCampusTraffic(input);
    const rendered = JSON.stringify([stages, traffic, liveCampusLabels(input)]);
    assert.doesNotMatch(rendered, /NaN|Infinity|undefined/);
    for (const road of Object.values(traffic))
      assert.ok(road.flagShare >= 0 && road.flagShare <= 1);
  }
});

test("the dataset campus stages and traffic are unchanged by the live module", () => {
  const dataset = {
    release: "x",
    releaseName: "x",
    model: { id: "m", name: "M", runs: 10 },
    models: [],
    runs: 10,
    steps: 100,
    outcomes: { passed: 9, failed: 1, unrecorded: 0 },
    telemetryPresent: 0,
    callTypes: [],
    resourceLabels: [],
    stages: {
      model: { calls: 10, excessSteps: 5 },
      retrieval: { calls: 10, excessSteps: 0 },
      cpuTool: { calls: 10, excessSteps: 0 },
    },
    largestSlowdown: null,
    failedRuns: [],
    runsWithoutModel: 0,
  } satisfies ModelOverview;
  const stages = campusStages(dataset);
  assert.equal(stages.model.statusWord, undefined);
  assert.match(stages.model.summary, /waited beyond the clean baseline/);
  assert.equal(campusTraffic(dataset).egress.base, "passed");
});
