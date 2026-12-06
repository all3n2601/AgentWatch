import assert from "node:assert/strict";
import test from "node:test";
import {
  STEP_CHART_LIMIT,
  stepStack,
  stepTypeShares,
} from "../lib/run-step-charts";
import type { DiagnosisStep } from "../lib/unified-runs";

const step = (
  stepId: string,
  queueSeconds: number | null,
  executionSeconds: number | null,
  type = "tool",
): DiagnosisStep => ({
  stepId,
  type,
  state: "completed",
  durationSeconds: null,
  queueSeconds,
  executionSeconds,
  waitingShare: null,
  resource: null,
  basis: "none",
});

test("steps with no timing are counted and not drawn, and a half-timed step is flagged", () => {
  const stack = stepStack([
    step("a", 1, 2),
    step("b", null, null),
    step("c", 0.5, null),
  ]);
  assert.deepEqual(stack.labels, ["a", "c"]);
  assert.deepEqual(stack.queue, [1, 0.5]);
  assert.deepEqual(stack.execution, [2, 0]);
  assert.equal(stack.untimed, 1);
  assert.equal(stack.partial, 1);
  assert.equal(stack.omitted, 0);
});

test("only the first twelve timed steps are drawn and the rest are counted", () => {
  const steps = Array.from({ length: STEP_CHART_LIMIT + 3 }, (_, i) =>
    step(`s${i}`, 1, 1),
  );
  const stack = stepStack(steps);
  assert.equal(stack.labels.length, STEP_CHART_LIMIT);
  assert.equal(stack.omitted, 3);
});

test("step types are counted most first, with a readable name and an unknown type as recorded", () => {
  const shares = stepTypeShares([
    step("a", 1, 1, "tool"),
    step("b", 1, 1, "model_call"),
    step("c", 1, 1, "tool"),
    step("d", 1, 1, "gpu_kernel"),
  ]);
  assert.deepEqual(shares, [
    { label: "Tool", value: 2 },
    { label: "gpu_kernel", value: 1 },
    { label: "Model call", value: 1 },
  ]);
});
