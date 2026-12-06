import type { DiagnosisStep } from "./unified-runs";

// The run page's step charts, from the steps the diagnosis already holds. A step with no
// measured queue or execution time is left out of the chart and counted in `untimed`, never
// drawn as zero; a step with only one of the two is drawn with the other at zero and named in
// `partial`, because a zero there would otherwise read as "measured as none".

export const STEP_CHART_LIMIT = 12;

export type StepStack = {
  /** Step ids in run order (the order the run recorded them). */
  labels: string[];
  queue: number[];
  execution: number[];
  /** Steps with no queue or execution time measured: not drawn. */
  untimed: number;
  /** Steps drawn that have only one of the two timings. */
  partial: number;
  /** Timed steps beyond the first `STEP_CHART_LIMIT`, not drawn. */
  omitted: number;
};

export function stepStack(steps: readonly DiagnosisStep[]): StepStack {
  const timed = steps.filter(
    (step) => step.queueSeconds !== null || step.executionSeconds !== null,
  );
  const shown = timed.slice(0, STEP_CHART_LIMIT);
  return {
    labels: shown.map((step) => step.stepId),
    queue: shown.map((step) => step.queueSeconds ?? 0),
    execution: shown.map((step) => step.executionSeconds ?? 0),
    untimed: steps.length - timed.length,
    partial: shown.filter(
      (step) => step.queueSeconds === null || step.executionSeconds === null,
    ).length,
    omitted: timed.length - shown.length,
  };
}

const TYPE_LABEL: Record<string, string> = {
  model_call: "Model call",
  tool: "Tool",
  retrieval: "Retrieval",
  other: "Other",
};

/** Steps per type, most first; a type name the worker adds later is shown as it was recorded. */
export function stepTypeShares(
  steps: readonly DiagnosisStep[],
): { label: string; value: number }[] {
  const counts = new Map<string, number>();
  for (const step of steps)
    counts.set(step.type, (counts.get(step.type) ?? 0) + 1);
  return [...counts]
    .map(([type, value]) => ({ label: TYPE_LABEL[type] ?? type, value }))
    .sort((a, b) => b.value - a.value || a.label.localeCompare(b.label));
}
