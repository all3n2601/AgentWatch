import {
  formatStoredAt,
  headline,
  interpretation,
  largestDifferences,
  stepLabel,
  timingDelta,
  withoutDifference,
  type AlignedStep,
  type Comparison,
  type ComparePageModel,
  type MetricDelta,
  type QualityRow,
  type RunOption,
  type RunSlot,
  type RunSummary,
  type StepTiming,
} from "./compare-page";
import type { LiveRunPage, LiveRunSnapshot } from "./live-api-schema";
import { checkValues, summarizeChecks } from "./run-compatibility";
import { STATE_PRESENTATION } from "./runs-page";

/**
 * Pure model for the Compare page of an enterprise member: two of the enterprise's own live
 * runs, built into the same `ComparePageModel` the saved-run page renders. A live run records
 * its task, optional model label, configuration digest and step timings, but no baseline
 * repeats or output checksum, so the compatibility check covers only what a live run records.
 * Every difference is candidate minus baseline and is observed, not causal. A timing a run did
 * not record is unavailable, never 0.
 */

const SHORT_ID_LENGTH = 8;
const DIGEST_EDGE_LENGTH = 6;

/** What reading one requested run's snapshot returned. */
export type LiveSnapshotRead =
  | { status: "ready"; snapshot: LiveRunSnapshot }
  | { status: "not-found" }
  | { status: "unavailable"; message: string };

export type LiveCompareInput = {
  /** The newest runs the viewer may read, or null when the list could not be read. */
  runs: LiveRunPage["runs"] | null;
  /** Why the list could not be read; shown as a notice and never as "no runs". */
  listError: string | null;
  requested: { run?: string; baseline?: string };
  /** Snapshots of the requested ids, keyed by id. */
  snapshots: ReadonlyMap<string, LiveSnapshotRead>;
};

type LiveRunHeader = LiveRunPage["runs"][number];

const shortId = (id: string) => id.slice(0, SHORT_ID_LENGTH);

const MODEL_NONE = "no model";

export function liveRunLabel(run: LiveRunHeader | LiveRunSnapshot): string {
  return `${run.registration.task_id} · ${run.registration.model ?? MODEL_NONE}`;
}

export function liveRunOptionLabel(
  run: LiveRunHeader | LiveRunSnapshot,
): string {
  return [
    liveRunLabel(run),
    shortId(run.run_id),
    formatStoredAt(run.created_at) ?? "time not recorded",
    STATE_PRESENTATION[run.state].label,
  ].join(" · ");
}

export function summarizeLiveRun(run: LiveRunSnapshot): RunSummary {
  return {
    id: run.run_id,
    kind: "live",
    label: liveRunLabel(run),
    storedAt: formatStoredAt(run.created_at),
    persisted: true,
    outcome: STATE_PRESENTATION[run.state],
    evidenceHref: null,
  };
}

/** A step with every timing the comparison needs; an unfinished step has none. */
function stepTiming(step: LiveRunSnapshot["steps"][number]): StepTiming | null {
  const { duration_seconds, queue_seconds, execution_seconds, queue_fraction } =
    step.timings;
  if (
    duration_seconds === null ||
    queue_seconds === null ||
    execution_seconds === null ||
    queue_fraction === null
  )
    return null;
  return {
    durationSeconds: duration_seconds,
    queueSeconds: queue_seconds,
    executionSeconds: execution_seconds,
    cpuSeconds: step.timings.cpu_seconds,
    queueFraction: queue_fraction,
  };
}

const timedSteps = (run: LiveRunSnapshot) =>
  new Map(
    run.steps.flatMap((step) => {
      const timing = stepTiming(step);
      return timing ? [[step.event.step_id, timing] as const] : [];
    }),
  );

/**
 * One total over every recorded step, or null when the run has no steps or any step lacks the
 * timing: a partial sum would read as the run's total.
 */
function totalOver(
  run: LiveRunSnapshot,
  pick: (timing: StepTiming) => number | null,
): number | null {
  if (run.steps.length === 0) return null;
  let total = 0;
  for (const step of run.steps) {
    const timing = stepTiming(step);
    const value = timing ? pick(timing) : null;
    if (value === null) return null;
    total += value;
  }
  return total;
}

function stepCount(baseline: LiveRunSnapshot, candidate: LiveRunSnapshot) {
  const a = baseline.steps.length;
  const b = candidate.steps.length;
  const plural = (count: number) =>
    `${count} ${count === 1 ? "step" : "steps"}`;
  return a === b ? plural(a) : `${a} vs ${plural(b)}`;
}

export function liveMetricDeltas(
  baseline: LiveRunSnapshot,
  candidate: LiveRunSnapshot,
): MetricDelta[] {
  const scope = stepCount(baseline, candidate);
  const metric = (
    id: string,
    label: string,
    pick: (timing: StepTiming) => number | null,
  ): MetricDelta => ({
    id,
    label,
    scope,
    ...timingDelta(totalOver(baseline, pick), totalOver(candidate, pick)),
  });
  return [
    metric("total", "Total step time", (t) => t.durationSeconds),
    metric("queue", "Worker queue delay", (t) => t.queueSeconds),
    metric("execution", "Execution wall time", (t) => t.executionSeconds),
    metric("cpu", "Process CPU time", (t) => t.cpuSeconds),
  ];
}

/**
 * Pairs steps by `step_id` in baseline order, then candidate-only steps. A step that is on one
 * side only, or unfinished, keeps a null there and is never compared as zero.
 */
export function alignLiveSteps(
  baseline: LiveRunSnapshot,
  candidate: LiveRunSnapshot,
): AlignedStep[] {
  const base = timedSteps(baseline);
  const cand = timedSteps(candidate);
  const ids = [
    ...new Set([
      ...baseline.steps.map((step) => step.event.step_id),
      ...candidate.steps.map((step) => step.event.step_id),
    ]),
  ];
  return ids.map((stepId) => ({
    stepId,
    label: stepLabel(stepId),
    baseline: base.get(stepId) ?? null,
    candidate: cand.get(stepId) ?? null,
    duration: timingDelta(
      base.get(stepId)?.durationSeconds ?? null,
      cand.get(stepId)?.durationSeconds ?? null,
    ),
  }));
}

const shortDigest = (digest: string) =>
  digest.length > DIGEST_EDGE_LENGTH * 2 + 1
    ? `${digest.slice(0, DIGEST_EDGE_LENGTH)}…${digest.slice(-DIGEST_EDGE_LENGTH)}`
    : digest;

const stepShape = (run: LiveRunSnapshot) => {
  const ids = [...new Set(run.steps.map((step) => step.event.step_id))].sort();
  return {
    value:
      ids.length === 0
        ? null
        : `${ids.length} ${ids.length === 1 ? "step" : "steps"}`,
    title: ids.join(", "),
  };
};

/**
 * The settings a live run records. The registered model label is optional, and two runs that
 * both omit it are not known to be the same model, so a missing label is unknown, not a match.
 * The concurrency policy a run ran under is not part of this check.
 */
export function compareLiveConfiguration(
  baseline: LiveRunSnapshot,
  candidate: LiveRunSnapshot,
) {
  const registration = (run: LiveRunSnapshot) => run.registration;
  const digest = (run: LiveRunSnapshot) => ({
    value: shortDigest(registration(run).configuration_digest),
    title: registration(run).configuration_digest,
  });
  return summarizeChecks([
    checkValues(
      "task",
      "Task",
      { value: registration(baseline).task_id },
      { value: registration(candidate).task_id },
    ),
    checkValues(
      "model",
      "Model label",
      { value: registration(baseline).model ?? null },
      { value: registration(candidate).model ?? null },
    ),
    checkValues(
      "digest",
      "Configuration digest",
      digest(baseline),
      digest(candidate),
    ),
    checkValues(
      "steps",
      "Steps recorded",
      stepShape(baseline),
      stepShape(candidate),
    ),
  ]);
}

const LIVE_LIMITATIONS = [
  "The concurrency policy each run ran under is not part of the compatibility check.",
  "Throughput and p95 task latency are not derived: each live run is compared as one run.",
  "A live run records whether it finished, not whether its task passed.",
];

const NESTED_STEPS_LIMITATION =
  "Some steps are nested under another step, so summed step times can overlap and exceed the run's wall time.";

const hasNestedSteps = (run: LiveRunSnapshot) =>
  run.steps.some((step) => step.event.parent_step_id !== null);

function liveQualityRows(
  baseline: LiveRunSnapshot,
  candidate: LiveRunSnapshot,
): QualityRow[] {
  const row = (
    id: string,
    label: string,
    text: (run: LiveRunSnapshot) => string,
  ): QualityRow => ({
    id,
    label,
    baseline: text(baseline),
    candidate: text(candidate),
  });
  return [
    row("throughput", "Throughput", () => "Not recorded"),
    row("p95", "p95 task latency", () => "Not recorded"),
    row("state", "Run state", (run) =>
      run.reason
        ? `${STATE_PRESENTATION[run.state].label}: ${run.reason}`
        : STATE_PRESENTATION[run.state].label,
    ),
    row("task-result", "Task result", () => "Not measured"),
    row("unfinished", "Unfinished steps", (run) =>
      String(run.unfinished_steps.length),
    ),
  ];
}

export function buildLiveComparison(
  baseline: LiveRunSnapshot,
  candidate: LiveRunSnapshot,
): Comparison {
  const compatibility = compareLiveConfiguration(baseline, candidate);
  // A recorded setting that differs makes any difference cross-configuration, so none is
  // calculated; each run's values stay visible.
  const differencesShown = compatibility.verdict !== "differs";
  const measured = liveMetricDeltas(baseline, candidate);
  const metrics = differencesShown ? measured : measured.map(withoutDifference);
  const aligned = alignLiveSteps(baseline, candidate);
  const steps = differencesShown
    ? aligned
    : aligned.map((step) => ({
        ...step,
        duration: withoutDifference(step.duration),
      }));
  const total = metrics.find((m) => m.id === "total");
  const nested = hasNestedSteps(baseline) || hasNestedSteps(candidate);
  return {
    candidate: summarizeLiveRun(candidate),
    baseline: summarizeLiveRun(baseline),
    compatibility,
    differencesShown,
    metrics,
    steps,
    largestStepDifferences: differencesShown ? largestDifferences(steps) : [],
    headline: differencesShown && total ? headline(total) : null,
    quality: liveQualityRows(baseline, candidate),
    interpretation: interpretation(compatibility, measured),
    limitations: nested
      ? [...LIVE_LIMITATIONS, NESTED_STEPS_LIMITATION]
      : LIVE_LIMITATIONS,
  };
}

const IN_PROGRESS = new Set(["queued", "running"]);

function resolveLiveSlot(
  requestedId: string | undefined,
  snapshots: ReadonlyMap<string, LiveSnapshotRead>,
): { slot: RunSlot; run?: LiveRunSnapshot; warning?: string } {
  const id = requestedId?.trim();
  if (!id) return { slot: { status: "unselected" } };
  const read = snapshots.get(id);
  // Only the exact requested id counts; another run is never substituted.
  if (read?.status === "ready")
    return {
      slot: { status: "selected", run: summarizeLiveRun(read.snapshot) },
      run: read.snapshot,
      ...(IN_PROGRESS.has(read.snapshot.state) && {
        warning: `Run ${shortId(id)} has not finished: its unfinished steps have no timings, so totals that need them are unavailable.`,
      }),
    };
  if (read?.status === "unavailable")
    return {
      slot: { status: "unselected" },
      warning: `Run ${shortId(id)} could not be read: ${read.message}`,
    };
  return { slot: { status: "not-found", requestedId: id } };
}

/**
 * The whole page model from the viewer's recent runs and the two requested ids. A requested
 * run beyond the loaded list still appears in its picker, so the selection stays visible.
 */
export function buildLiveComparePage(
  input: LiveCompareInput,
): ComparePageModel {
  const candidate = resolveLiveSlot(input.requested.run, input.snapshots);
  const baseline = resolveLiveSlot(input.requested.baseline, input.snapshots);
  const sameRun =
    candidate.run !== undefined &&
    baseline.run !== undefined &&
    candidate.run.run_id === baseline.run.run_id;
  const listed = input.runs ?? [];
  const listedIds = new Set(listed.map((run) => run.run_id));
  // The picker lists the other role's run nowhere, unless both name one run.
  const options = (
    selected: LiveRunSnapshot | undefined,
    excluded: LiveRunSnapshot | undefined,
  ): RunOption[] => {
    const rows = listed
      .filter((run) => run.run_id !== excluded?.run_id)
      .map((run) => ({ id: run.run_id, label: liveRunOptionLabel(run) }));
    // A selected run beyond the loaded list stays visible in its own picker.
    if (selected && !listedIds.has(selected.run_id))
      rows.unshift({
        id: selected.run_id,
        label: liveRunOptionLabel(selected),
      });
    return rows;
  };
  const warnings = [
    ...(input.listError
      ? [`Your recent runs could not be listed: ${input.listError}`]
      : []),
    ...[candidate.warning, baseline.warning].filter(
      (warning): warning is string => warning !== undefined,
    ),
  ];
  return {
    source: "live",
    warnings,
    loadedRuns: listed.length,
    runsUnavailable: input.runs === null,
    candidateOptions: options(
      candidate.run,
      sameRun ? undefined : baseline.run,
    ),
    baselineOptions: options(baseline.run, sameRun ? undefined : candidate.run),
    candidate: candidate.slot,
    baseline: baseline.slot,
    sameRun,
    comparison:
      candidate.run && baseline.run && !sameRun
        ? buildLiveComparison(baseline.run, candidate.run)
        : null,
  };
}
