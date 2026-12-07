import { formatCount } from "./analysis-format";
import type { RailSlice, RailTone } from "./live-home-rail";
import type { ModelOverview } from "./model-overview";

// What the dataset Home's rail draws, from the model overview alone. It adds no reading: each
// figure is a count, or a share of counts, the overview already holds. A figure that cannot be
// computed (no steps, no clean baseline) is null and shows as not measured, never as zero.

/** Host telemetry at or above this share of steps reads as healthy; display emphasis, not a gate. */
export const TELEMETRY_HEALTHY_SHARE = 0.9;

export type ModelRailKpi = {
  id: "runs" | "steps" | "passed" | "failed" | "slowdown" | "telemetry";
  label: string;
  /** The figure to count up to; null when it cannot be computed. */
  value: number | null;
  unit?: string;
  decimals: number;
  hint: string;
  tone: RailTone;
};

export type ModelRail = {
  kpis: ModelRailKpi[];
  outcomes: RailSlice[];
  callTypes: { label: string; value: number }[];
  resourceLabels: { label: string; value: number }[];
};

/** A share of `part` in `whole`, in percent to one decimal; null when there is nothing to share. */
const percent = (part: number, whole: number): number | null =>
  whole <= 0 ? null : Math.round((part / whole) * 1000) / 10;

export function modelRail(overview: ModelOverview): ModelRail {
  const { outcomes, largestSlowdown } = overview;
  const telemetry = percent(overview.telemetryPresent, overview.steps);
  const slice = (item: { label: string; value: number }) => ({
    label: item.label,
    value: item.value,
  });
  return {
    kpis: [
      {
        id: "runs",
        label: "Runs",
        value: overview.runs,
        decimals: 0,
        hint: `recorded in ${overview.releaseName}, not live`,
        tone: "info",
      },
      {
        id: "steps",
        label: "Measured steps",
        value: overview.steps,
        decimals: 0,
        hint: "steps with measured timings",
        tone: "info",
      },
      {
        id: "passed",
        label: "Passed",
        value: outcomes.passed,
        decimals: 0,
        hint: "runs whose task passed",
        tone: "success",
      },
      {
        id: "failed",
        label: "Failed",
        value: outcomes.failed,
        decimals: 0,
        hint:
          outcomes.unrecorded > 0
            ? `runs whose task failed; ${formatCount(outcomes.unrecorded)} not recorded`
            : "runs whose task failed",
        tone: outcomes.failed > 0 ? "danger" : "success",
      },
      {
        id: "slowdown",
        label: "Largest slowdown",
        value: largestSlowdown ? largestSlowdown.ratio : null,
        unit: largestSlowdown ? "×" : undefined,
        decimals: 1,
        hint: largestSlowdown
          ? `${largestSlowdown.label} vs clean, median of ${formatCount(largestSlowdown.experiments)} experiments; observed, not causal`
          : "no clean baseline to compare with",
        tone: largestSlowdown ? "warning" : "neutral",
      },
      {
        id: "telemetry",
        label: "Host telemetry",
        value: telemetry,
        unit: telemetry === null ? undefined : "%",
        decimals: 1,
        hint:
          telemetry === null
            ? "no measured steps"
            : `${formatCount(overview.telemetryPresent)} of ${formatCount(overview.steps)} steps have host samples`,
        tone:
          telemetry === null
            ? "neutral"
            : telemetry >= TELEMETRY_HEALTHY_SHARE * 100
              ? "success"
              : "warning",
      },
    ],
    outcomes: [
      { label: "Passed", value: outcomes.passed, tone: "success" },
      { label: "Failed", value: outcomes.failed, tone: "danger" },
      ...(outcomes.unrecorded > 0
        ? [
            {
              label: "Not recorded",
              value: outcomes.unrecorded,
              tone: "neutral" as const,
            },
          ]
        : []),
    ],
    callTypes: overview.callTypes.map(slice),
    resourceLabels: overview.resourceLabels.map(slice),
  };
}
