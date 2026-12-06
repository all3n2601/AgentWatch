import type { LiveOverview } from "./live-overview";

// What the enterprise Home's health rail draws, from the overview alone. It adds no reading: each
// figure is a count or a share of counts the overview already holds, and one the overview could
// not measure stays unmeasured ("Not measured"), never a zero. A live run records whether it
// ended, not whether the task passed, so "failed" means the run ended in failure and nothing
// here says "passed".

export type RailTone = "success" | "danger" | "warning" | "info" | "neutral";

export type RailKpi = {
  id:
    | "runs"
    | "completed"
    | "failed"
    | "active"
    | "failure-share"
    | "queue-share";
  label: string;
  /** The figure to count up to; null when it is not measured. */
  value: number | null;
  /** Unit written after the figure: "%" for shares. */
  unit?: string;
  /** A short line under the figure, or the reason it is not measured. */
  hint: string;
  tone: RailTone;
};

export type RailSlice = {
  label: string;
  value: number;
  tone: "danger" | "warning" | "success" | "neutral" | "info";
};

export type HomeRail = {
  kpis: RailKpi[];
  outcomes: RailSlice[];
  models: { label: string; value: number }[];
  stepTypes: { label: string; value: number }[];
  /** Seconds the sampled steps waited and ran; null when no step had that timing measured. */
  time: { queueSeconds: number | null; executionSeconds: number | null };
};

/** A share of `part` in `whole`, in percent to one decimal; null when there is nothing to share. */
const percent = (part: number, whole: number): number | null =>
  whole <= 0 ? null : Math.round((part / whole) * 1000) / 10;

export function homeRail(overview: LiveOverview): HomeRail {
  const { states, steps, groups } = overview;
  const total =
    states.inProgress + states.completed + states.failed + states.cancelled;
  const finished = states.completed + states.failed;
  const failureShare = percent(states.failed, finished);

  const queue = steps.available ? steps.value.queueSeconds : null;
  const execution = steps.available ? steps.value.executionSeconds : null;
  const queueShare =
    queue !== null && execution !== null
      ? percent(queue, queue + execution)
      : null;

  return {
    kpis: [
      {
        id: "runs",
        label: "Runs",
        value: total,
        hint: "in this selection",
        tone: "info",
      },
      {
        id: "completed",
        label: "Completed",
        value: states.completed,
        hint: "ended without failing",
        tone: "success",
      },
      {
        id: "failed",
        label: "Failed",
        value: states.failed,
        hint:
          states.failed === 0 ? "none ended in failure" : "ended in failure",
        tone: states.failed > 0 ? "danger" : "neutral",
      },
      {
        id: "active",
        label: "In progress",
        value: states.inProgress,
        hint: "still queued or running",
        tone: states.inProgress > 0 ? "warning" : "neutral",
      },
      {
        id: "failure-share",
        label: "Failure share",
        value: failureShare,
        unit: "%",
        hint:
          failureShare === null
            ? "no run has finished yet"
            : `${states.failed} of ${finished} finished runs`,
        tone: failureShare !== null && failureShare > 0 ? "danger" : "neutral",
      },
      {
        id: "queue-share",
        label: "Queue share",
        value: queueShare,
        unit: "%",
        hint:
          queueShare !== null
            ? "of measured step time spent waiting"
            : steps.available
              ? "no step had its timing measured"
              : steps.reason,
        tone: "info",
      },
    ],
    outcomes: [
      { label: "Completed", value: states.completed, tone: "success" },
      { label: "Failed", value: states.failed, tone: "danger" },
      { label: "Cancelled", value: states.cancelled, tone: "neutral" },
      { label: "In progress", value: states.inProgress, tone: "info" },
    ],
    models: groups
      .map((group) => ({ label: group.displayName, value: group.runs }))
      .sort((a, b) => b.value - a.value || a.label.localeCompare(b.label))
      .slice(0, 6),
    stepTypes: steps.available
      ? steps.value.byType
          .filter((type) => type.value > 0)
          .map((type) => ({ label: type.label, value: type.value }))
      : [],
    time: { queueSeconds: queue, executionSeconds: execution },
  };
}
