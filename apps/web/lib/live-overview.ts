import {
  attributionRow,
  modelStateDisplay,
  rulesCoverageNote,
} from "./attribution-view";
import type { AttributionPageData, ModelState } from "./attribution-schema";
import type { LiveRunPage } from "./live-api-schema";
import { runOutcome, stepTotals } from "./live-status";
import { stepStates, type LiveRunView, type StepState } from "./live-view";

// The enterprise Home's view-model: the newest page of an enterprise's live runs, grouped by
// the `model` label the SDK sends (shown exactly as recorded), with figures for one group. Pure and I/O-free so that the
// loader (live-overview-load-core.ts) only fetches and this module only decides what the
// fetched evidence supports.
//
// Honesty rules the types enforce:
//  - every figure a live run cannot supply is `Unavailable` with a reason, never 0;
//  - step-level figures cover a bounded, named sample of runs and say how many it covered;
//  - a snapshot or attribution page that did not load narrows coverage, it never reads as 0;
//  - run state is shown as recorded (in progress / completed / failed / cancelled); a live run
//    has no task result, so "completed" is never relabelled as "passed".

/** One item of the live run list (`GET /v1/live/runs`), as validated by lib/live-api-schema.ts. */
export type LiveRunListItem = LiveRunPage["runs"][number];

export type Unavailable = { available: false; reason: string };
export type Measured<T> = { available: true; value: T };
type Reading<T> = Measured<T> | Unavailable;

/** How many of the group's newest runs get snapshot and attribution reads. */
export const LIVE_STEP_RUN_LIMIT = 20;

/** The group of runs recorded without a model label; never merged into a labelled group. */
export const NO_MODEL_LABEL = "No model recorded";

const UNLABELLED_KEY = "unlabelled";
/** Prefix keeps a label such as "unlabelled" distinct from the unlabelled group's key. */
const LABELLED_KEY_PREFIX = "model:";

export type LiveModelGroup = {
  /** Stable within one overview; for the switcher and `selectedKey` only, never user input. */
  key: string;
  /** The raw label as recorded; null is the unlabelled group. */
  label: string | null;
  /**
   * The label exactly as the SDK sent it (never prettified: "qwen3:1.7b" and "Qwen3:1.7B" are
   * two models), or `NO_MODEL_LABEL`; quoted and numbered only where two would read alike.
   */
  displayName: string;
  runs: number;
};

type Count = { id: string; label: string; value: number };

export type LiveOverview = {
  scope: {
    runsListed: number;
    listLimit: number;
    /** Runs of the selected group whose snapshot loaded and was counted in `steps`. */
    stepRunsCovered: number;
    /** Runs of the selected group chosen for step reads (at most `stepRunLimit`). */
    stepRunsSampled: number;
    stepRunLimit: number;
    /** Newest `created_at` over every listed run (not only the selected group). */
    newestRecordedAt: string | null;
    /** Oldest `created_at` over every listed run: with `newestRecordedAt`, the page's window. */
    oldestRecordedAt: string | null;
  };
  groups: LiveModelGroup[];
  selected: LiveModelGroup;
  /** Over the selected group's listed runs; sums to `selected.runs`. */
  states: {
    inProgress: number;
    completed: number;
    failed: number;
    cancelled: number;
  };
  steps: Reading<{
    total: number;
    byType: Count[];
    byState: Count[];
    /** Null when no terminal step had this timing measured; 0 only when 0 was measured. */
    queueSeconds: number | null;
    executionSeconds: number | null;
    queueMeasuredSteps: number;
    executionMeasuredSteps: number;
    /** False while any covered run has a reason its totals may change or are partial. */
    timingFinal: boolean;
    /** Why the totals are not final, by number of covered runs; all zero when they are. */
    timingCaveats: {
      /** Runs still queued or running (or whose state was not reported). */
      openRuns: number;
      /** Closed runs with no reported step and no missing revision. */
      runsWithoutSteps: number;
      /** Closed runs with a step still queued or running, or a missing revision. */
      runsWithUnfinishedSteps: number;
      /** Runs with a finished step that reported no queue or execution timing. */
      runsWithUntimedSteps: number;
    };
    /** Steps waiting for a missing revision: not in `total`, so the total is a lower bound. */
    stepsWithGaps: number;
  }>;
  /** Over rows of the current serving key; says how much of the sample it could read. */
  attributionCoverage: {
    runsSampled: number;
    runsRead: number;
    runsFailed: number;
    /** Pages with more rows than were read; their counts are lower bounds. */
    runsTruncated: number;
    malformedRows: number;
    otherServingKeyRows: number;
  };
  /** Denominator is attribution rows (finished steps scored so far), not all steps. */
  telemetry: Reading<{ present: number; of: number }>;
  ruleBaseline: Reading<{
    cpuSandbox: number;
    none: number;
    /** Verdicts that are neither; rules-v1 never produces one. */
    other: number;
    of: number;
    version: string;
    note: string;
  }>;
  learnedModel: Reading<{
    state: ModelState;
    predicted: number;
    abstained: number;
    unscored: number;
    of: number;
  }>;
  slowdown: Unavailable;
  outcomes: Unavailable;
};

const SLOWDOWN_REASON =
  "A slowdown needs a clean-replay baseline of the same workload to compare against; live runs are recorded once, so no baseline exists and none can be computed.";
const OUTCOMES_REASON =
  "Live runs record whether they finished (completed, failed or cancelled), not whether the task passed or failed, so no pass or fail result exists.";

// ---------------------------------------------------------------------------------------
// Grouping and selection

const labelOf = (run: LiveRunListItem): string | null => {
  const { model } = run.registration;
  return typeof model === "string" && model.trim() !== "" ? model : null;
};

const keyOf = (label: string | null) =>
  label === null ? UNLABELLED_KEY : `${LABELLED_KEY_PREFIX}${label}`;

const createdMs = (run: LiveRunListItem) => {
  const ms = Date.parse(run.created_at);
  return Number.isFinite(ms) ? ms : 0;
};

/** Newest first; sequence and id only break ties so the order is total and stable. */
const newestFirst = (a: LiveRunListItem, b: LiveRunListItem) =>
  createdMs(b) - createdMs(a) ||
  b.sequence - a.sequence ||
  (a.run_id < b.run_id ? -1 : a.run_id > b.run_id ? 1 : 0);

type DraftGroup = { label: string | null; runs: LiveRunListItem[] };

function draftGroups(
  runs: readonly LiveRunListItem[],
): Map<string, DraftGroup> {
  const groups = new Map<string, DraftGroup>();
  for (const run of runs) {
    const label = labelOf(run);
    const key = keyOf(label);
    const group = groups.get(key) ?? { label, runs: [] };
    group.runs.push(run);
    groups.set(key, group);
  }
  return groups;
}

/** Label order for ties: code-unit order, locale-independent; unlabelled sorts last. */
function compareLabels(a: string | null, b: string | null) {
  if (a === b) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return a < b ? -1 : 1;
}

function displayNames(groups: DraftGroup[]): string[] {
  // The label is shown as recorded. The research dataset's friendly names (modelDisplayName)
  // are not applied: they would merge labels that differ only in case or spelling.
  const base = groups.map((group) => group.label ?? NO_MODEL_LABEL);
  const counts = new Map<string, number>();
  for (const name of base) counts.set(name, (counts.get(name) ?? 0) + 1);
  // A label spelled like "No model recorded" would make the switcher ambiguous: that labelled
  // group shows the quoted raw label.
  const quoted = groups.map((group, index) =>
    group.label !== null && (counts.get(base[index]) ?? 0) > 1
      ? `“${group.label}”`
      : base[index],
  );
  const seen = new Map<string, number>();
  return quoted.map((name) => {
    const occurrence = (seen.get(name) ?? 0) + 1;
    seen.set(name, occurrence);
    return occurrence === 1 ? name : `${name} (${occurrence})`;
  });
}

/** Most runs first, then the newest run, then the label. */
function sortedGroups(
  runs: readonly LiveRunListItem[],
): { key: string; draft: DraftGroup }[] {
  const entries = [...draftGroups(runs)].map(([key, draft]) => ({
    key,
    draft,
    newest: Math.max(...draft.runs.map((run) => createdMs(run))),
  }));
  return entries
    .sort(
      (a, b) =>
        b.draft.runs.length - a.draft.runs.length ||
        b.newest - a.newest ||
        compareLabels(a.draft.label, b.draft.label),
    )
    .map(({ key, draft }) => ({ key, draft }));
}

function buildGroups(runs: readonly LiveRunListItem[]): LiveModelGroup[] {
  const sorted = sortedGroups(runs);
  const names = displayNames(sorted.map(({ draft }) => draft));
  return sorted.map(({ key, draft }, index) => ({
    key,
    label: draft.label,
    displayName: names[index],
    runs: draft.runs.length,
  }));
}

/** The group key a request names, or undefined when it names none. */
export function requestedGroupKey(requested: {
  model?: string;
  unlabelled?: boolean;
}): string | undefined {
  if (requested.unlabelled) return UNLABELLED_KEY;
  return requested.model === undefined ? undefined : keyOf(requested.model);
}

/**
 * The key a request resolves to among `groupKeys` (largest group first): the one it names,
 * else the first. A forged or stale `model` therefore resolves to the same group as no model
 * at all, which is what lets callers key work by the resolved group instead of the raw text.
 */
export function resolveGroupKey(
  groupKeys: readonly string[],
  requested: { model?: string; unlabelled?: boolean },
): string | null {
  if (groupKeys.length === 0) return null;
  const requestedKey = requestedGroupKey(requested);
  return groupKeys.find((key) => key === requestedKey) ?? groupKeys[0];
}

/**
 * Picks the requested group, else the largest (ties: the group with the newest run). A request
 * naming a group that does not exist (or a forged parameter) falls back to the largest rather
 * than failing. `unlabelled` is its own flag so no label value is reserved: "none" and "No
 * model recorded" are ordinary labels.
 */
export function selectLiveGroup(
  runs: readonly LiveRunListItem[],
  requested: { model?: string; unlabelled?: boolean },
): { groups: LiveModelGroup[]; selected: LiveModelGroup } | null {
  if (runs.length === 0) return null;
  const groups = buildGroups(runs);
  const selectedKey = resolveGroupKey(
    groups.map((group) => group.key),
    requested,
  );
  const selected = groups.find((group) => group.key === selectedKey);
  return selected === undefined ? null : { groups, selected };
}

/**
 * The runs whose steps and attributions the overview reads: the selected group's newest
 * `limit`, newest first. The loader fetches exactly these, and `buildLiveOverview` counts
 * only these, so the sample is one definition.
 */
export function stepSampleRunIds(
  runs: readonly LiveRunListItem[],
  selectedKey: string,
  limit = LIVE_STEP_RUN_LIMIT,
): string[] {
  const group = draftGroups(runs).get(selectedKey);
  if (!group || limit <= 0) return [];
  return [...group.runs]
    .sort(newestFirst)
    .slice(0, limit)
    .map((run) => run.run_id);
}

// ---------------------------------------------------------------------------------------
// Figures

const STEP_TYPE_LABELS: Record<string, string> = {
  model_call: "Model calls",
  tool: "Tool calls",
  retrieval: "Retrieval calls",
  other: "Other",
};
const STEP_STATE_LABELS: Record<StepState, string> = {
  queued: "Queued",
  running: "Running",
  completed: "Completed",
  failed: "Failed",
  cancelled: "Cancelled",
};

const plural = (count: number, noun: string) =>
  `${count} ${noun}${count === 1 ? "" : "s"}`;

function stateCounts(runs: readonly LiveRunListItem[]) {
  const states = { inProgress: 0, completed: 0, failed: 0, cancelled: 0 };
  for (const run of runs) {
    const outcome = runOutcome({ state: run.state, reason: null });
    if (outcome === "active") states.inProgress += 1;
    else if (outcome === "completed") states.completed += 1;
    else if (outcome === "failed") states.failed += 1;
    else if (outcome === "cancelled") states.cancelled += 1;
  }
  return states;
}

type Snapshots = Map<string, LiveRunView | "failed">;

function stepFigures(
  sample: readonly LiveRunListItem[],
  snapshots: Snapshots,
): { covered: number; steps: LiveOverview["steps"] } {
  const byType = new Map<string, number>(
    Object.keys(STEP_TYPE_LABELS).map((id) => [id, 0]),
  );
  const byState = new Map<StepState, number>(
    stepStates.map((state) => [state, 0]),
  );
  let covered = 0;
  let total = 0;
  let gaps = 0;
  let queue = { seconds: 0, measured: 0 };
  let execution = { seconds: 0, measured: 0 };
  const caveats = {
    openRuns: 0,
    runsWithoutSteps: 0,
    runsWithUnfinishedSteps: 0,
    runsWithUntimedSteps: 0,
  };
  for (const run of sample) {
    const snapshot = snapshots.get(run.run_id);
    // A snapshot of another run is never substituted for this one.
    if (snapshot === undefined || snapshot === "failed") continue;
    if (snapshot.runId !== run.run_id) continue;
    covered += 1;
    total += snapshot.steps.length;
    gaps += snapshot.gaps.length;
    for (const step of snapshot.steps) {
      byType.set(step.stepType, (byType.get(step.stepType) ?? 0) + 1);
      byState.set(step.state, (byState.get(step.state) ?? 0) + 1);
    }
    const totals = stepTotals(snapshot, { state: run.state, reason: null });
    queue = {
      seconds: queue.seconds + totals.queue.seconds,
      measured: queue.measured + totals.queue.measuredSteps,
    };
    execution = {
      seconds: execution.seconds + totals.execution.seconds,
      measured: execution.measured + totals.execution.measuredSteps,
    };
    const outcome = runOutcome({ state: run.state, reason: null });
    if (outcome === "active" || outcome === "unknown") caveats.openRuns += 1;
    else if (snapshot.steps.length === 0 && snapshot.gaps.length === 0)
      caveats.runsWithoutSteps += 1;
    else if (!totals.final) caveats.runsWithUnfinishedSteps += 1;
    if (
      totals.queue.unmeasuredSteps > 0 ||
      totals.execution.unmeasuredSteps > 0
    )
      caveats.runsWithUntimedSteps += 1;
  }
  if (covered === 0)
    return {
      covered,
      steps: {
        available: false,
        reason: `Step details could not be read for any of the ${plural(sample.length, "sampled run")}.`,
      },
    };
  return {
    covered,
    steps: {
      available: true,
      value: {
        total,
        byType: [...byType].map(([id, value]) => ({
          id,
          label: STEP_TYPE_LABELS[id] ?? id,
          value,
        })),
        byState: [...byState].map(([id, value]) => ({
          id,
          label: STEP_STATE_LABELS[id],
          value,
        })),
        queueSeconds: queue.measured > 0 ? queue.seconds : null,
        executionSeconds: execution.measured > 0 ? execution.seconds : null,
        queueMeasuredSteps: queue.measured,
        executionMeasuredSteps: execution.measured,
        timingFinal: Object.values(caveats).every((runs) => runs === 0),
        timingCaveats: caveats,
        stepsWithGaps: gaps,
      },
    },
  };
}

type Attributions = Map<string, AttributionPageData | "failed">;
type CurrentRow = ReturnType<typeof validCurrentRows>[number];

/** Valid rows of the page's current serving key, one per step. */
function validCurrentRows(
  runId: string,
  page: AttributionPageData,
  coverage: LiveOverview["attributionCoverage"],
) {
  const rows: Extract<ReturnType<typeof attributionRow>, { kind: "valid" }>[] =
    [];
  const steps = new Set<string>();
  for (const item of page.attributions) {
    const row = attributionRow(item, runId, page.model.serving_key);
    if (!row.current) coverage.otherServingKeyRows += 1;
    else if (row.kind === "malformed") coverage.malformedRows += 1;
    else if (!steps.has(row.stepId)) {
      steps.add(row.stepId);
      rows.push(row);
    }
  }
  return rows;
}

/**
 * Why no current row could be counted although attribution pages were read. Each case reads
 * differently: nothing recorded yet, rows recorded under an earlier served configuration,
 * rows that could not be parsed, or a first page that was all of those with more behind it.
 */
function noRowsReason(
  sampledRuns: number,
  coverage: LiveOverview["attributionCoverage"],
  rowsRead: number,
): string {
  const malformed =
    coverage.malformedRows > 0
      ? ` ${plural(coverage.malformedRows, "malformed row")} could not be used.`
      : "";
  if (coverage.runsTruncated > 0)
    return `None of the first ${plural(rowsRead, "attribution row")} read were usable for the current configuration, and more rows exist that were not read.${
      coverage.otherServingKeyRows > 0
        ? ` ${plural(coverage.otherServingKeyRows, "row")} were recorded under an earlier served model configuration.`
        : ""
    }${malformed}`;
  if (coverage.otherServingKeyRows > 0)
    return `${plural(coverage.otherServingKeyRows, "attribution row")} for the ${plural(sampledRuns, "sampled run")} ${coverage.otherServingKeyRows === 1 ? "was" : "were"} recorded under an earlier served model configuration and ${coverage.otherServingKeyRows === 1 ? "is" : "are"} waiting to be re-scored; none exist yet for the current one.${malformed}`;
  if (coverage.malformedRows > 0)
    return `No usable step attributions exist for the ${plural(sampledRuns, "sampled run")}.${malformed}`;
  return `No step attributions have been recorded yet for the ${plural(sampledRuns, "sampled run")}; they are written after steps finish.`;
}

function attributionFigures(
  sample: readonly LiveRunListItem[],
  attributions: Attributions,
): Pick<
  LiveOverview,
  "attributionCoverage" | "telemetry" | "ruleBaseline" | "learnedModel"
> {
  const coverage: LiveOverview["attributionCoverage"] = {
    runsSampled: sample.length,
    runsRead: 0,
    runsFailed: 0,
    runsTruncated: 0,
    malformedRows: 0,
    otherServingKeyRows: 0,
  };
  let rowsRead = 0;
  const rows: CurrentRow[] = [];
  const promotedRows: CurrentRow[] = [];
  const modelStates = new Set<ModelState>();
  for (const run of sample) {
    const page = attributions.get(run.run_id);
    if (page === undefined) continue;
    if (page === "failed" || page.run_id !== run.run_id) {
      coverage.runsFailed += 1;
      continue;
    }
    coverage.runsRead += 1;
    rowsRead += page.attributions.length;
    if (page.next_cursor !== null) coverage.runsTruncated += 1;
    modelStates.add(page.model.state);
    const pageRows = validCurrentRows(run.run_id, page, coverage);
    rows.push(...pageRows);
    if (page.model.state === "ready_promoted")
      promotedRows.push(
        ...pageRows.filter((row) => row.model.state === "ready_promoted"),
      );
  }

  const noPages = `Attributions could not be read for any of the ${plural(sample.length, "sampled run")}.`;
  const noRows = noRowsReason(sample.length, coverage, rowsRead);
  const unavailable = (reason: string): Unavailable => ({
    available: false,
    reason,
  });
  const none =
    coverage.runsRead === 0 ? noPages : rows.length === 0 ? noRows : null;
  if (none !== null)
    return {
      attributionCoverage: coverage,
      telemetry: unavailable(none),
      ruleBaseline: unavailable(none),
      learnedModel: unavailable(none),
    };

  const versions = [...new Set(rows.map((row) => row.rules.version))].sort();
  const notes = [
    ...new Set(
      versions.map(
        (version) =>
          rulesCoverageNote(version) ??
          `No coverage note is available for rule version ${version}.`,
      ),
    ),
  ];
  const cpuSandbox = rows.filter((row) => row.rules.verdict === "cpu_sandbox");
  const noneVerdict = rows.filter((row) => row.rules.verdict === "none");

  return {
    attributionCoverage: coverage,
    telemetry: {
      available: true,
      value: {
        present: rows.filter((row) => row.telemetryStatus === "present").length,
        of: rows.length,
      },
    },
    ruleBaseline: {
      available: true,
      value: {
        cpuSandbox: cpuSandbox.length,
        none: noneVerdict.length,
        other: rows.length - cpuSandbox.length - noneVerdict.length,
        of: rows.length,
        version: versions.join(", "),
        note: notes.join(" "),
      },
    },
    learnedModel: learnedModelReading(promotedRows, modelStates, rows.length),
  };
}

/**
 * The model's reading is shown only for a promoted model with scored rows. Anything else
 * (not configured, refused, not promoted, failed to load) is unavailable, naming the state.
 */
function learnedModelReading(
  promotedRows: readonly CurrentRow[],
  pageStates: ReadonlySet<ModelState>,
  rowCount: number,
): LiveOverview["learnedModel"] {
  if (!pageStates.has("ready_promoted")) {
    const states = [...pageStates].map(
      (state) => modelStateDisplay(state).label,
    );
    return {
      available: false,
      reason: `The served model reports "${states.join('", "')}"; its readings are shown only for a promoted model.`,
    };
  }
  const predicted = promotedRows.filter(
    (row) => row.model.outcome === "predicted",
  ).length;
  const abstained = promotedRows.filter(
    (row) => row.model.outcome === "abstained",
  ).length;
  if (predicted + abstained === 0)
    return {
      available: false,
      reason: `The model is promoted but has not scored any of the ${plural(rowCount, "recorded step")}.`,
    };
  return {
    available: true,
    value: {
      state: "ready_promoted",
      predicted,
      abstained,
      unscored: promotedRows.length - predicted - abstained,
      of: promotedRows.length,
    },
  };
}

export type LiveOverviewInput = {
  runs: readonly LiveRunListItem[];
  listLimit: number;
  /** A `LiveModelGroup.key`; an unknown or missing key selects the largest group. */
  selectedKey?: string;
  snapshots: Snapshots;
  attributions: Attributions;
  stepRunLimit?: number;
};

/** The overview for one model group, or null when there are no runs to summarise. */
export function buildLiveOverview(
  input: LiveOverviewInput,
): LiveOverview | null {
  const { runs, listLimit, snapshots, attributions } = input;
  const stepRunLimit = input.stepRunLimit ?? LIVE_STEP_RUN_LIMIT;
  const groups = buildGroups(runs);
  if (groups.length === 0) return null;
  const selected =
    groups.find((group) => group.key === input.selectedKey) ?? groups[0];
  const groupRuns = draftGroups(runs).get(selected.key)?.runs ?? [];
  const byId = new Map(groupRuns.map((run) => [run.run_id, run]));
  const sample = stepSampleRunIds(runs, selected.key, stepRunLimit).flatMap(
    (id) => byId.get(id) ?? [],
  );
  const { covered, steps } = stepFigures(sample, snapshots);
  const newest = runs.reduce<string | null>(
    (latest, run) =>
      latest === null || Date.parse(run.created_at) > Date.parse(latest)
        ? run.created_at
        : latest,
    null,
  );
  const oldest = runs.reduce<string | null>(
    (earliest, run) =>
      earliest === null || Date.parse(run.created_at) < Date.parse(earliest)
        ? run.created_at
        : earliest,
    null,
  );
  return {
    scope: {
      runsListed: runs.length,
      listLimit,
      stepRunsCovered: covered,
      stepRunsSampled: sample.length,
      stepRunLimit,
      newestRecordedAt: newest,
      oldestRecordedAt: oldest,
    },
    groups,
    selected,
    states: stateCounts(groupRuns),
    steps,
    ...attributionFigures(sample, attributions),
    slowdown: { available: false, reason: SLOWDOWN_REASON },
    outcomes: { available: false, reason: OUTCOMES_REASON },
  };
}
