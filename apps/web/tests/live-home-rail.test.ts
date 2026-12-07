import assert from "node:assert/strict";
import test from "node:test";
import { homeRail } from "../lib/live-home-rail";
import type { LiveOverview } from "../lib/live-overview";

/** Only the fields the rail reads; the rest of an overview is not needed to test it. */
function overview(parts: {
  states?: Partial<LiveOverview["states"]>;
  steps?: LiveOverview["steps"];
  groups?: { displayName: string; runs: number }[];
}): LiveOverview {
  return {
    states: {
      inProgress: 0,
      completed: 0,
      failed: 0,
      cancelled: 0,
      ...parts.states,
    },
    steps: parts.steps ?? { available: false, reason: "No step was read." },
    groups: (parts.groups ?? []).map((group, index) => ({
      key: `k${index}`,
      label: group.displayName,
      ...group,
    })),
  } as unknown as LiveOverview;
}

const kpi = (rail: ReturnType<typeof homeRail>, id: string) =>
  rail.kpis.find((item) => item.id === id)!;

test("the failure share is failed over finished runs, not over every run", () => {
  const rail = homeRail(
    overview({
      states: { completed: 6, failed: 2, cancelled: 3, inProgress: 4 },
    }),
  );
  assert.equal(kpi(rail, "runs").value, 15);
  assert.equal(kpi(rail, "failure-share").value, 25);
  assert.equal(kpi(rail, "failure-share").hint, "2 of 8 finished runs");
  assert.equal(kpi(rail, "failed").tone, "danger");
});

test("with no finished run the failure share is not measured, never zero", () => {
  const rail = homeRail(overview({ states: { inProgress: 2, cancelled: 1 } }));
  assert.equal(kpi(rail, "failure-share").value, null);
  assert.match(kpi(rail, "failure-share").hint, /no run has finished/);
  assert.equal(kpi(rail, "failed").tone, "neutral");
  assert.equal(kpi(rail, "failed").value, 0);
});

test("the queue share needs both timings and says why when it has none", () => {
  const measured = homeRail(
    overview({
      steps: {
        available: true,
        value: {
          total: 10,
          byType: [],
          byState: [],
          queueSeconds: 30,
          executionSeconds: 90,
        },
      } as unknown as LiveOverview["steps"],
    }),
  );
  assert.equal(kpi(measured, "queue-share").value, 25);
  assert.deepEqual(measured.time, { queueSeconds: 30, executionSeconds: 90 });
  const none = homeRail(overview({}));
  assert.equal(kpi(none, "queue-share").value, null);
  assert.equal(kpi(none, "queue-share").hint, "No step was read.");
  const untimed = homeRail(
    overview({
      steps: {
        available: true,
        value: {
          total: 4,
          byType: [],
          byState: [],
          queueSeconds: null,
          executionSeconds: null,
        },
      } as unknown as LiveOverview["steps"],
    }),
  );
  assert.equal(kpi(untimed, "queue-share").value, null);
  assert.equal(
    kpi(untimed, "queue-share").hint,
    "no step had its timing measured",
  );
});

test("models are most runs first, capped at six, and step types with no steps are left out", () => {
  const groups = Array.from({ length: 8 }, (_, index) => ({
    displayName: `model-${index}`,
    runs: index + 1,
  }));
  const rail = homeRail(
    overview({
      groups,
      steps: {
        available: true,
        value: {
          total: 5,
          byType: [
            { id: "tool", label: "Tool", value: 4 },
            { id: "model_call", label: "Model call", value: 1 },
            { id: "other", label: "Other", value: 0 },
          ],
          byState: [],
          queueSeconds: null,
          executionSeconds: null,
        },
      } as unknown as LiveOverview["steps"],
    }),
  );
  assert.deepEqual(
    rail.models.map((model) => model.label),
    ["model-7", "model-6", "model-5", "model-4", "model-3", "model-2"],
  );
  assert.deepEqual(rail.stepTypes, [
    { label: "Tool", value: 4 },
    { label: "Model call", value: 1 },
  ]);
});

test("the outcome slices carry every state in a fixed order and tone", () => {
  const rail = homeRail(
    overview({
      states: { completed: 5, failed: 1, cancelled: 2, inProgress: 3 },
    }),
  );
  assert.deepEqual(
    rail.outcomes.map((slice) => [slice.label, slice.value, slice.tone]),
    [
      ["Completed", 5, "success"],
      ["Failed", 1, "danger"],
      ["Cancelled", 2, "neutral"],
      ["In progress", 3, "info"],
    ],
  );
});
