import type { AllTimeCounts } from "./live-overview-load-core";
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
 * Whose runs the Home shows, under its title. The unassigned scope has no enterprise name, so
 * it says which runs those are: recorded before accounts, or posted by a platform principal.
 */
export function liveScopeDescription(
  scopeName: string,
  unassigned: boolean,
): string {
  return unassigned
    ? `${scopeName}, recorded before accounts or by the platform`
    : scopeName;
}

// Recorded times are shown in UTC so that every viewer (and the server render) reads one clock.
const DAY = new Intl.DateTimeFormat("en-US", {
  month: "short",
  day: "numeric",
  year: "numeric",
  timeZone: "UTC",
});
const TIME = new Intl.DateTimeFormat("en-US", {
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
  timeZone: "UTC",
});

/**
 * A recorded time range in UTC, said as briefly as it allows: "Nov 26, 2026, 22:38–22:48 UTC"
 * within one day, "Nov 20, 2026, 08:00 – Nov 26, 2026, 22:48 UTC" across days, and a single
 * time when both ends fall in the same minute. Null when either end is not a readable time.
 */
export function recordedRangeText(
  oldestIso: string | null,
  newestIso: string | null,
): string | null {
  if (oldestIso === null || newestIso === null) return null;
  const oldest = new Date(oldestIso);
  const newest = new Date(newestIso);
  if (!Number.isFinite(oldest.getTime()) || !Number.isFinite(newest.getTime()))
    return null;
  const [fromDay, toDay] = [DAY.format(oldest), DAY.format(newest)];
  const [fromTime, toTime] = [TIME.format(oldest), TIME.format(newest)];
  if (fromDay !== toDay)
    return `${fromDay}, ${fromTime} – ${toDay}, ${toTime} UTC`;
  return fromTime === toTime
    ? `${fromDay}, ${fromTime} UTC`
    : `${fromDay}, ${fromTime}–${toTime} UTC`;
}

/** A date range in UTC ("Oct 3, 2026 – Nov 26, 2026", or one date). */
function recordedDaysText(firstIso: string, lastIso: string): string {
  const [first, last] = [
    DAY.format(new Date(firstIso)),
    DAY.format(new Date(lastIso)),
  ];
  return first === last ? first : `${first} – ${last}`;
}

/**
 * Which runs the page's run figures come from: the listed page and when it was recorded
 * ("Newest 50 runs · Nov 26, 2026, 22:38–22:48 UTC"). A page that holds every run says so.
 */
export function listedWindowText(
  scope: Pick<
    LiveOverview["scope"],
    "runsListed" | "oldestRecordedAt" | "newestRecordedAt"
  >,
  listTruncated: boolean,
): string {
  const runs = listTruncated
    ? `Newest ${runCount(scope.runsListed)}`
    : scope.runsListed === 1
      ? "The only run"
      : `All ${runCount(scope.runsListed)}`;
  return withRange(runs, scope);
}

const runCount = (runs: number) =>
  `${count(runs)} ${runs === 1 ? "run" : "runs"}`;

function withRange(
  text: string,
  scope: Pick<LiveOverview["scope"], "oldestRecordedAt" | "newestRecordedAt">,
) {
  const range = recordedRangeText(
    scope.oldestRecordedAt,
    scope.newestRecordedAt,
  );
  return range === null ? text : `${text} · ${range}`;
}

/** How many of the listed runs the selected group's run states count. */
export function groupWindowText(
  scope: Pick<
    LiveOverview["scope"],
    "runsListed" | "oldestRecordedAt" | "newestRecordedAt"
  >,
  groupRuns: number,
  listTruncated: boolean,
): string {
  if (groupRuns === scope.runsListed)
    return listedWindowText(scope, listTruncated);
  const of = listTruncated
    ? `the newest ${runCount(scope.runsListed)}`
    : `all ${runCount(scope.runsListed)}`;
  return withRange(`${count(groupRuns)} of ${of}`, scope);
}

/**
 * Every run in the scope by state, from the worker's own count (not the listed page): total,
 * completed, failed, cancelled, in progress when any, and the first and last recorded day.
 */
export function allTimeText(allTime: AllTimeCounts): {
  available: boolean;
  text: string;
} {
  if (!allTime.available) return { available: false, text: allTime.reason };
  const counts = allTime.value;
  const inProgress = counts.queued + counts.running;
  const parts = [
    runCount(counts.total),
    `${count(counts.completed)} completed`,
    `${count(counts.failed)} failed`,
    `${count(counts.cancelled)} cancelled`,
    ...(inProgress > 0 ? [`${count(inProgress)} in progress`] : []),
    ...(counts.first_created_at !== null && counts.last_created_at !== null
      ? [recordedDaysText(counts.first_created_at, counts.last_created_at)]
      : []),
  ];
  return { available: true, text: parts.join(" · ") };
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

/**
 * Where the learned model's reading goes: its own section with the readings (`shown`), its own
 * section as an unavailable reading (`unavailable`) when no attribution row could be read or
 * used, or the "not measured" line (`not-measured`) when rows were read but the served model is
 * not promoted or has scored none. Host telemetry is unavailable exactly when no attribution
 * row could be read or used (`lib/live-overview.ts` gives all three readings that reason), so a
 * failed read is reported beside Host telemetry and Rule baseline, never as "not measured".
 */
export function learnedModelPlacement(
  overview: Pick<LiveOverview, "learnedModel" | "telemetry">,
): "shown" | "unavailable" | "not-measured" {
  if (overview.learnedModel.available) return "shown";
  return overview.telemetry.available ? "not-measured" : "unavailable";
}

/**
 * The figures live runs cannot supply, each with its reason, for one "not measured" line: the
 * slowdown and the task result always, and the learned model's readings while the served model
 * has none for rows that were read (see `learnedModelPlacement`).
 */
export function notMeasuredForLiveRuns(
  overview: Pick<
    LiveOverview,
    "slowdown" | "outcomes" | "learnedModel" | "telemetry"
  >,
): { label: string; reason: string }[] {
  const { learnedModel } = overview;
  return [
    { label: "Largest observed slowdown", reason: overview.slowdown.reason },
    { label: "Task pass or fail", reason: overview.outcomes.reason },
    ...(!learnedModel.available &&
    learnedModelPlacement(overview) === "not-measured"
      ? [{ label: "Learned model readings", reason: learnedModel.reason }]
      : []),
  ];
}
