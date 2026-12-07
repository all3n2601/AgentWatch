import assert from "node:assert/strict";
import test from "node:test";
import { modelRail } from "../lib/model-overview-rail";
import type { ModelOverview } from "../lib/model-overview";

// Synthetic overviews for tests only; they are not recorded-run evidence.
const base = (patch: Partial<ModelOverview> = {}): ModelOverview => ({
  release: "steps-v1.3+abc",
  releaseName: "steps-v1.3",
  model: { id: "m:1b", name: "M 1B", runs: 100 },
  models: [],
  runs: 100,
  steps: 1000,
  outcomes: { passed: 90, failed: 10, unrecorded: 0 },
  telemetryPresent: 950,
  callTypes: [{ id: "model_call", label: "Model calls", value: 600 }],
  resourceLabels: [{ id: "cpu", label: "CPU sandbox", value: 40 }],
  largestSlowdown: {
    condition: "mixed",
    label: "Mixed",
    ratio: 8.64,
    experiments: 46,
  },
  stages: {
    gateway: { calls: 0, excessSteps: 0 },
    model: { calls: 0, excessSteps: 0 },
    retrieval: { calls: 0, excessSteps: 0 },
    cpuTool: { calls: 0, excessSteps: 0 },
    complete: { calls: 0, excessSteps: 0 },
  } as ModelOverview["stages"],
  failedRuns: [],
  runsWithoutModel: 0,
  ...patch,
});

const kpi = (overview: ModelOverview, id: string) => {
  const found = modelRail(overview).kpis.find((item) => item.id === id);
  assert.ok(found, id);
  return found;
};

test("the figures are counts and shares of counts the overview holds", () => {
  const rail = modelRail(base());
  assert.deepEqual(
    rail.kpis.map((item) => [item.id, item.value]),
    [
      ["runs", 100],
      ["steps", 1000],
      ["passed", 90],
      ["failed", 10],
      ["slowdown", 8.64],
      ["telemetry", 95],
    ],
  );
  assert.equal(kpi(base(), "telemetry").tone, "success");
  assert.equal(kpi(base(), "failed").tone, "danger");
});

test("low host telemetry is a warning and a share is to one decimal", () => {
  const low = kpi(base({ telemetryPresent: 427, steps: 5603 }), "telemetry");
  assert.equal(low.value, 7.6);
  assert.equal(low.tone, "warning");
  assert.match(low.hint, /427 of 5,603 steps have host samples/);
});

test("a figure that cannot be computed is not measured, never zero", () => {
  const none = base({ steps: 0, telemetryPresent: 0, largestSlowdown: null });
  assert.equal(kpi(none, "telemetry").value, null);
  assert.equal(kpi(none, "telemetry").unit, undefined);
  assert.equal(kpi(none, "slowdown").value, null);
  assert.match(kpi(none, "slowdown").hint, /no clean baseline/);
  assert.equal(kpi(none, "slowdown").tone, "neutral");
});

test("runs with no recorded outcome get their own slice and no failure tone when none failed", () => {
  const rail = modelRail(
    base({ outcomes: { passed: 5, failed: 0, unrecorded: 3 } }),
  );
  assert.deepEqual(
    rail.outcomes.map((slice) => [slice.label, slice.value]),
    [
      ["Passed", 5],
      ["Failed", 0],
      ["Not recorded", 3],
    ],
  );
  assert.equal(
    kpi(base({ outcomes: { passed: 5, failed: 0, unrecorded: 3 } }), "failed")
      .tone,
    "success",
  );
  assert.match(
    kpi(base({ outcomes: { passed: 5, failed: 0, unrecorded: 3 } }), "failed")
      .hint,
    /3 not recorded/,
  );
});

test("call types and resource labels keep their counts", () => {
  const rail = modelRail(base());
  assert.deepEqual(rail.callTypes, [{ label: "Model calls", value: 600 }]);
  assert.deepEqual(rail.resourceLabels, [{ label: "CPU sandbox", value: 40 }]);
});
