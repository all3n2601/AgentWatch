import type { LiveOverview, Unavailable } from "./live-overview";
import { formatQuantity } from "./measurement-format";

// Wording and flags the enterprise Home derives from a `LiveOverview`: what the figures cover,
// which are lower bounds, and how an unavailable figure reads. Kept out of the JSX so the
// claims the page makes are tested, and so a lower bound is decided in one place.

type Steps = Extract<LiveOverview["steps"], { available: true }>["value"];

export const UNAVAILABLE_PREFIX = "Unavailable — ";

export const unavailableText = (reading: Unavailable) =>
  `${UNAVAILABLE_PREFIX}${reading.reason}`;

const count = (value: number) => formatQuantity(value, "count");
const plural = (count: number, noun: string, suffix = "s") =>
  `${count} ${noun}${count === 1 ? "" : suffix}`;

/**
 * Which runs the step figures come from: the newest runs of the selected model that were
 * sampled, and how many of them had their steps read ("3 of the newest 20 runs of Qwen3").
 * Shared by the scope line and the campus cards so both say the same thing.
 */
export function stepCoverageText(
  scope: Pick<LiveOverview["scope"], "stepRunsSampled" | "stepRunsCovered">,
  /** The selected model's display name; null is the group with no model recorded. */
  modelLabel: string | null,
): string {
  // Fewer step readings than sampled runs: say how many, never the full sample.
  const sampled =
    scope.stepRunsCovered < scope.stepRunsSampled
      ? `${count(scope.stepRunsCovered)} of the ${
          scope.stepRunsSampled === 1
            ? "1 newest run"
            : `newest ${count(scope.stepRunsSampled)} runs`
        }`
      : scope.stepRunsSampled === 1
        ? "the newest run"
        : `the newest ${count(scope.stepRunsSampled)} runs`;
  return modelLabel === null
    ? `${sampled} with no model recorded`
    : `${sampled} of ${modelLabel}`;
}

/**
 * What the page's figures cover. The run counts come from the newest listed runs and the
 * step figures from the selected model's newest runs; the sentence says so and never claims
 * to cover every run.
 */
export function liveScopeLine({
  scopeName,
  unassigned = false,
  scope,
  modelLabel,
  listTruncated,
}: {
  scopeName: string;
  /** The admin scope of unassigned runs (platform principals or before accounts); it has no enterprise name to put after "in". */
  unassigned?: boolean;
  scope: Pick<
    LiveOverview["scope"],
    "runsListed" | "stepRunsSampled" | "stepRunsCovered"
  >;
  /** The selected model's display name; null is the group with no model recorded. */
  modelLabel: string | null;
  listTruncated: boolean;
}): string {
  const listed = unassigned
    ? `Newest ${plural(scope.runsListed, "run")}, unassigned (recorded by platform principals or before accounts)`
    : `Newest ${plural(scope.runsListed, "recorded run")} in ${scopeName}`;
  const older = listTruncated ? " (older runs are not counted)" : "";
  const target = stepCoverageText(scope, modelLabel);
  return `${listed}${older}; step figures cover ${target}.`;
}

/** Step totals are lower bounds while steps wait for a revision that has not arrived. */
export const stepsLowerBound = (steps: Pick<Steps, "stepsWithGaps">) =>
  steps.stepsWithGaps > 0;

/** Attribution counts are lower bounds when a run's page held more rows than were read. */
export const attributionLowerBound = (
  coverage: Pick<LiveOverview["attributionCoverage"], "runsTruncated">,
) => coverage.runsTruncated > 0;

/**
 * The host-telemetry ratio. On a truncated page the denominator is only the rows read, so the
 * ratio is stated as a share of those rows rather than as a lower bound of the whole.
 */
export function telemetryRatioText(
  present: number,
  of: number,
  truncated: boolean,
): string {
  const noun = of === 1 ? "step" : "steps";
  return truncated
    ? `${count(present)} of the first ${count(of)} attributed ${noun} read (more exist)`
    : `${count(present)} of ${count(of)} attributed ${noun}`;
}

/** Visible reasons a figure is partial; each says whether the count is a lower bound. */
export function coverageNotes(
  overview: Pick<LiveOverview, "steps" | "attributionCoverage">,
): string[] {
  const { steps, attributionCoverage: coverage } = overview;
  const notes: string[] = [];
  if (steps.available && stepsLowerBound(steps.value))
    notes.push(
      `${plural(steps.value.stepsWithGaps, "step")} ${steps.value.stepsWithGaps === 1 ? "is" : "are"} waiting for a missing revision and not counted, so step totals are at least the figures shown.`,
    );
  if (attributionLowerBound(coverage))
    notes.push(
      `${plural(coverage.runsTruncated, "attribution page")} hold${coverage.runsTruncated === 1 ? "s" : ""} more rows than were read, so attribution counts are at least the figures shown.`,
    );
  if (coverage.malformedRows > 0)
    notes.push(
      `${plural(coverage.malformedRows, "attribution row")} could not be used and ${coverage.malformedRows === 1 ? "is" : "are"} not counted.`,
    );
  if (coverage.otherServingKeyRows > 0)
    notes.push(
      `${plural(coverage.otherServingKeyRows, "row")} from another served model version ${coverage.otherServingKeyRows === 1 ? "is" : "are"} not counted.`,
    );
  return notes;
}

/**
 * Caveat for the queue and execution totals, or null when they are final. It names each
 * cause that applies and only that cause: "may still change" is said only of runs that are
 * open or have unfinished steps, a closed run with a step that reported no timing is a
 * partial sum, not a moving one, and a run with no steps simply has none.
 */
export function stepTimingNote(
  steps: Pick<
    Steps,
    "total" | "stepsWithGaps" | "timingFinal" | "timingCaveats"
  >,
): string | null {
  if (steps.timingFinal) return null;
  const caveats = steps.timingCaveats;
  const parts: string[] = [];
  const have = (runs: number) => (runs === 1 ? "has" : "have");
  if (caveats.openRuns > 0)
    parts.push(
      `${plural(caveats.openRuns, "run")} ${caveats.openRuns === 1 ? "is" : "are"} still open, so these totals may still change.`,
    );
  if (caveats.runsWithUnfinishedSteps > 0)
    parts.push(
      `${plural(caveats.runsWithUnfinishedSteps, "run")} ${have(caveats.runsWithUnfinishedSteps)} steps that are unfinished or missing a revision, so these totals may still change.`,
    );
  if (caveats.runsWithoutSteps > 0)
    parts.push(
      steps.total === 0 && steps.stepsWithGaps === 0
        ? "No steps have been reported for these runs, so there is no time to total."
        : `${plural(caveats.runsWithoutSteps, "run")} reported no steps.`,
    );
  if (caveats.runsWithUntimedSteps > 0)
    parts.push(
      `${plural(caveats.runsWithUntimedSteps, "run")} ${have(caveats.runsWithUntimedSteps)} finished steps that reported no timing, so the sums cover only the steps that did.`,
    );
  return parts.join(" ");
}
