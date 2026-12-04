import type {
  ObservedPathData,
  PathComparisonData,
  PathReportData,
  PathStepData,
  SlowRunData,
  SlowRunReportData,
  TimePart,
} from "./run-analysis-schema";

// Plain-words views of the run analyses for the Analysis page: which runs were unusually
// slow and where their extra seconds went (M11), and the step paths of passed and failed runs
// side by side (M8). Pure, so every sentence and number is tested without rendering. Units
// are written out ("seconds"), measured parts stay apart from the vLLM queue estimate, and a
// path difference is described as observed, never as a cause.

const countFormat = new Intl.NumberFormat("en-US");
export const formatCount = (value: number) => countFormat.format(value);
export const plural = (value: number, noun: string, nouns = `${noun}s`) =>
  `${formatCount(value)} ${value === 1 ? noun : nouns}`;

/** A duration in words: "1 second", "0.25 seconds", "58.9 seconds", "3,337 seconds". */
export function secondsInWords(value: number): string {
  const magnitude = Math.abs(value);
  if (magnitude === 0) return "0 seconds";
  if (magnitude < 0.01) return "less than 0.01 seconds";
  const text =
    magnitude >= 100
      ? countFormat.format(Math.round(value))
      : magnitude >= 1
        ? value.toFixed(1)
        : value.toFixed(2);
  return text === "1.0" ? "1 second" : `${text} seconds`;
}

/** A share as a whole percentage; a share that rounds to zero is "less than 1%", not "0%". */
export function percentText(share: number): string {
  const rounded = Math.round(share * 100);
  return rounded === 0 && share > 0 ? "less than 1%" : `${rounded}%`;
}

// ------------------------------------------------------------------ unusually slow runs (M11)

export type PartFamily = "wait" | "work" | "other";

/** How each measured part is named and coloured: waiting is one family, working another. */
export const PART_WORDS: Record<
  TimePart,
  { label: string; reason: string; family: PartFamily }
> = {
  queue: {
    label: "Waiting for a runner slot",
    reason: "waiting for a runner slot",
    family: "wait",
  },
  model: {
    label: "Model working",
    reason: "the model working longer",
    family: "work",
  },
  tools: {
    label: "Tools",
    reason: "tools taking longer",
    family: "work",
  },
  retrieval: {
    label: "Retrieval",
    reason: "retrieval taking longer",
    family: "work",
  },
  other: {
    label: "Outside the steps",
    reason: "time outside the recorded steps",
    family: "other",
  },
};

/** The declared rule in words, from the worker's own constants. */
export function slowRuleText(rule: SlowRunReportData["rule"]): string {
  const multiple =
    rule.median_multiple === 2
      ? "twice"
      : `${formatCount(rule.median_multiple)} times`;
  return `Unusually slow means slower than ${Math.round(rule.percentile * 100)}% of the completed runs of the same task, on the same model server with the same limit setting, and more than ${multiple} their typical (median) time. Completed and failed runs are judged against them; cancelled runs are left out, so a quick failure or a cancellation never lowers the typical time. Tasks with fewer than ${formatCount(rule.min_group_runs)} completed runs are not judged.`;
}

export type BarSegment = {
  id: string;
  label: string;
  seconds: number;
  /** Fraction of the bar, 0 to 1. */
  share: number;
  family: PartFamily | "typical";
};

/**
 * A display threshold, not a measurement rule: a part that added or saved less than this is
 * left off a run's bar and its "quicker than typical" line, where it would only be a sliver.
 */
export const SMALLEST_SHOWN_SECONDS = 0.01;
/** Saving less than this against typical is not worth a line of its own. */
export const SMALLEST_QUICKER_SECONDS = 0.1;

/** Parts that added time, in part order; negatives and slivers left out. */
function positiveSegments(
  parts: readonly { part: TimePart; extra_seconds: number }[],
  extraTotal: number,
): BarSegment[] {
  const positive = parts.filter(
    (part) => part.extra_seconds >= SMALLEST_SHOWN_SECONDS,
  );
  const sum = positive.reduce((total, part) => total + part.extra_seconds, 0);
  if (sum <= 0 || extraTotal <= 0) return [];
  return positive.map((part) => ({
    id: part.part,
    label: PART_WORDS[part.part].label,
    seconds: part.extra_seconds,
    share: part.extra_seconds / sum,
    family: PART_WORDS[part.part].family,
  }));
}

/** "13.5 seconds of extra time the slower parts added": the denominator of every drawn share. */
function addedText(segments: readonly BarSegment[]): string {
  const added = segments.reduce((sum, segment) => sum + segment.seconds, 0);
  return `${secondsInWords(added)} of extra time the slower parts added`;
}

/**
 * Parts that were quicker than typical, in words, so they are not silently dropped. The page
 * summary says "typical"; a slow-run row says "normal", the word its bar is labelled with.
 */
function quickerText(
  parts: readonly { part: TimePart; extra_seconds: number }[],
  typicalWord: "typical" | "normal" = "typical",
): string | null {
  const quicker = parts.filter(
    (part) => part.extra_seconds <= -SMALLEST_QUICKER_SECONDS,
  );
  if (quicker.length === 0) return null;
  return quicker
    .map(
      (part) =>
        `${PART_WORDS[part.part].label.toLowerCase()} was ${secondsInWords(-part.extra_seconds)} quicker than ${typicalWord}`,
    )
    .join("; ");
}

export type SlowRunsSummary =
  | { kind: "no-runs"; lead: string }
  | { kind: "too-few"; lead: string }
  | { kind: "none-slow"; lead: string }
  | {
      kind: "slow";
      lead: string;
      segments: BarSegment[];
      /** One sentence describing the bar for assistive technology. */
      barDescription: string;
      quicker: string | null;
    };

/** The lead sentence, with the real numbers, and the bar of where all the extra time went. */
export function slowRunsSummary(report: SlowRunReportData): SlowRunsSummary {
  if (report.analysed_runs === 0)
    return {
      kind: "no-runs",
      lead: "No run has completed or failed in this scope yet, so there is nothing to judge.",
    };
  if (report.judged_runs === 0)
    return {
      kind: "too-few",
      lead: `Not enough runs of any task to judge yet: each task needs at least ${formatCount(report.rule.min_group_runs)} timed completed runs on the same model server with the same limit setting.`,
    };
  if (report.slow_run_count === 0)
    return {
      kind: "none-slow",
      lead: `None of the ${plural(report.judged_runs, "run")} judged was unusually slow for its task.`,
    };
  const segments = positiveSegments(report.extra_by_part, report.extra_seconds);
  const [largest] = extraPartRows(report);
  const runs = `${plural(report.slow_run_count, "run was", "runs were")} unusually slow`;
  const lead = largest
    ? `${runs}; ${percentText(largest.share)} of the ${addedText(segments)} was ${PART_WORDS[largest.id].reason}.`
    : `${runs}.`;
  return {
    kind: "slow",
    lead,
    segments,
    barDescription: `Where the ${addedText(segments)} went: ${segments
      .map(
        (segment) =>
          `${segment.label.toLowerCase()} ${secondsInWords(segment.seconds)} (${percentText(segment.share)})`,
      )
      .join(", ")}.`,
    quicker: quickerText(report.extra_by_part),
  };
}

export type ExtraPartRow = {
  id: TimePart;
  label: string;
  seconds: number;
  /**
   * Share of the extra time the drawn parts added (their sum), so the drawn shares add up to
   * 100% and the chart, its accessible name and the lead sentence agree. Not a share of the
   * net extra time: a part that was quicker than typical offsets it, and dividing by it would
   * give the drawn parts more than 100% between them.
   */
  share: number;
  /** The bar's length relative to the largest part, 0 to 1. */
  length: number;
  /** The part that added the most time: the one the chart highlights. */
  largest: boolean;
};

/**
 * "Where the extra time went" as one labelled bar per part that added time, largest first.
 * Parts that were quicker than typical are left to `SlowRunsSummary.quicker`, not drawn.
 */
export function extraPartRows(report: SlowRunReportData): ExtraPartRow[] {
  const added = positiveSegments(report.extra_by_part, report.extra_seconds);
  const sorted = [...added].sort((a, b) => b.seconds - a.seconds);
  const longest = sorted[0]?.seconds ?? 0;
  return sorted.map((segment, index) => ({
    id: segment.id as TimePart,
    label: segment.label,
    seconds: segment.seconds,
    share: segment.share,
    length: longest > 0 ? segment.seconds / longest : 0,
    largest: index === 0,
  }));
}

/**
 * The page summary's answer for one analysis: a short headline and one sentence under it.
 * `charted` is true when the section below has a chart to read, not only a sentence.
 */
export type AnalysisDigest = {
  headline: string;
  detail: string;
  charted: boolean;
};

/** The summary at the top of the Analysis page for the slow-run report. */
export function slowRunsDigest(report: SlowRunReportData): AnalysisDigest {
  const summary = slowRunsSummary(report);
  if (summary.kind === "no-runs")
    return {
      headline: "Nothing to judge yet",
      detail: summary.lead,
      charted: false,
    };
  if (summary.kind === "too-few")
    return { headline: "Not judged yet", detail: summary.lead, charted: false };
  if (summary.kind === "none-slow")
    return {
      headline: "No unusually slow runs",
      detail: summary.lead,
      charted: false,
    };
  const [largest] = extraPartRows(report);
  return {
    headline: `${formatCount(report.slow_run_count)} of ${plural(report.judged_runs, "run")} judged ${report.slow_run_count === 1 ? "was" : "were"} unusually slow`,
    detail: largest
      ? `${capitalise(percentText(largest.share))} of the ${addedText(summary.segments)} was ${PART_WORDS[largest.id].reason}.`
      : `Together they took ${secondsInWords(report.extra_seconds)} longer than typical.`,
    charted: true,
  };
}

/** The vLLM queue estimate in words, or null when no slow run has one. */
export function modelQueueEstimateText(
  report: SlowRunReportData,
): string | null {
  const estimate = report.estimated_model_queue;
  if (estimate === null || estimate.runs === 0) return null;
  const share =
    estimate.model_extra_seconds > 0
      ? ` (${percentText(Math.max(0, estimate.extra_seconds) / estimate.model_extra_seconds)} of their extra model time)`
      : "";
  return `Estimate, shared by overlapping runs: for the ${plural(estimate.runs, "slow run")} on vLLM, about ${secondsInWords(Math.max(0, estimate.extra_seconds))} of the model's extra time may have been waiting in vLLM's queue rather than working${share}. vLLM reports queue time only for the whole server, so runs open at the same time share one average. It is part of the model time above, not added to it; Ollama reports none.`;
}

/** Notes on runs the rule could not judge: untimed runs and groups that are too small. */
export function slowRunsCoverage(report: SlowRunReportData): string[] {
  const notes: string[] = [];
  const untimed = Object.values(report.untimed_runs).reduce(
    (sum, value) => sum + value,
    0,
  );
  if (untimed > 0) {
    const reasons = Object.entries(report.untimed_runs)
      .filter(([, value]) => value > 0)
      .map(([reason, value]) => `${formatCount(value)} ${untimedWords(reason)}`)
      .join(", ");
    notes.push(
      `${plural(untimed, "run")} could not be timed from their step ticks and ${untimed === 1 ? "is" : "are"} left out, not counted as zero: ${reasons}.`,
    );
  }
  if (report.truncated)
    notes.push(
      `Only the newest ${formatCount(report.run_limit)} completed and failed runs were read; older runs are not judged.`,
    );
  return notes;
}

function untimedWords(reason: string): string {
  switch (reason) {
    case "no_single_top_step":
      return "without one top-level step with a start and a finish";
    case "missing_ticks":
      return "with a step that never finished";
    case "several_clocks":
      return "recorded on more than one clock";
    case "overlapping_steps":
      return "whose steps overlap";
    default:
      return `left out (${reason})`;
  }
}

/** "fix-a on vllm, no limit set"; says when a setting was not recorded. */
export function groupText(group: SlowRunData["group"]): string {
  const server =
    group.model_server === null
      ? "model server not recorded"
      : `on ${group.model_server}`;
  const limit =
    group.limit_setting === null
      ? "limit setting not recorded"
      : group.limit_setting.toLowerCase();
  return `${group.task_id}, ${server}, ${limit}`;
}

export function smallGroupsText(report: SlowRunReportData): string | null {
  if (report.small_groups.length === 0) return null;
  const listed = report.small_groups
    .map(
      (group) =>
        `${groupText(group)} (${
          group.baseline_runs === group.runs
            ? plural(group.runs, "completed run")
            : `${plural(group.runs, "run")}, ${formatCount(group.baseline_runs)} completed`
        })`,
    )
    .join("; ");
  const more =
    report.small_group_runs >
    report.small_groups.reduce((sum, group) => sum + group.runs, 0)
      ? "; and more"
      : "";
  return `Not enough completed runs of these tasks to judge: ${listed}${more}.`;
}

/** Plain words for a step id: "Model call 5", "Run the tests (step 4)". */
export function stepIdTitle(stepId: string): string {
  const tool = /^tool-(\d+)-(.+)$/.exec(stepId);
  if (tool)
    return `${stepTitle({ name: tool[2], occurrence: 1 })} (step ${tool[1]})`;
  const model = /^model-call-(\d+)$/.exec(stepId);
  if (model) return `Model call ${model[1]}`;
  return stepTitle({ name: stepId.replace(/-\d+$/, ""), occurrence: 1 });
}

export type SlowRunKeyPart = { id: string; label: string; seconds: string };

export type SlowRunRow = {
  runId: string;
  rank: number;
  taskId: string;
  /** ["vllm", "inference requests limited to 1", "failed", "2026-11-26"]; the task is the title. */
  meta: string[];
  /** The full sentence for assistive technology: "Took 74.1 seconds: a normal run …". */
  lead: string;
  /** The headline figure: "74.1 seconds". */
  runText: string;
  /** Beside it: "51.1 seconds extra · 3.2× normal". */
  headlineDetail: string;
  /** The bracket over the outlined part: "normal 23.1 seconds". */
  normalLabel: string;
  /** The bracket over the coloured parts: "extra 51.1 seconds". */
  extraLabel: string;
  /** The run bar's length relative to the slowest listed run, 0 to 1. */
  runScale: number;
  /**
   * The run's bar, adding up to its run time: first the time up to a normal run (id
   * "typical", outlined), then the parts that added time. Shares are of the run time.
   */
  segments: BarSegment[];
  /** The key under the bar, largest first: parts of at least 1% of the extra. */
  keyParts: SlowRunKeyPart[];
  /** The parts under 1% of the extra, added up, with their ids for the key's swatches. */
  smallerParts: { ids: string[]; seconds: string } | null;
  /** "The extra 51.1 seconds were: model working 31.5 seconds, …", every part exactly. */
  extraLine: string;
  /** The quieter notes behind "Details": slowest step, quicker parts, vLLM estimate. */
  details: string[];
};

/**
 * A display threshold, not a measurement rule: in a row's key, a part under this share of the
 * run's extra time is added into "smaller parts"; `extraLine` still names it exactly.
 */
export const SMALLEST_KEY_SHARE = 0.01;

/** "3.2", "36": one decimal below ten times, whole numbers above. */
function timesText(ratio: number): string {
  return formatCount(
    ratio < 10 ? Math.round(ratio * 10) / 10 : Math.round(ratio),
  );
}

/** "were" for a plural duration, "was" for exactly "1 second". */
const wasOrWere = (duration: string) =>
  duration === "1 second" ? "was" : "were";

function capitalise(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

/** ["vllm", "no limit set"]: what the row's group is, without the task its title names. */
function groupSettings(group: SlowRunData["group"]): string[] {
  return [
    group.model_server ?? "model server not recorded",
    group.limit_setting === null
      ? "limit setting not recorded"
      : group.limit_setting.toLowerCase(),
  ];
}

/**
 * The slowest runs, each as one bar of its run time on one scale for every listed run, split
 * by two labelled brackets into its normal run and its extra time. The bar adds up to the run
 * time: the extra parts are drawn after the time up to normal, which is the run time less
 * those parts. When a part was quicker than normal, the outlined part is shorter than a normal
 * run and the coloured parts add up to more than the extra, by the time saved; a detail says
 * so, rather than drawing the run longer than it was.
 */
export function slowRunRows(report: SlowRunReportData): SlowRunRow[] {
  const longest = Math.max(0, ...report.runs.map((run) => run.run_seconds));
  const scaleOf = (seconds: number) => (longest > 0 ? seconds / longest : 0);
  return report.runs.map((run, index) => {
    const added = positiveSegments(run.parts, run.extra_seconds);
    const addedSum = added.reduce((sum, part) => sum + part.seconds, 0);
    // Parts are each measured within the run, so the parts that added time never exceed
    // it; the clamp only guards rounding.
    const upToTypical = Math.max(0, run.run_seconds - addedSum);
    const shareOf = (seconds: number) =>
      run.run_seconds > 0 ? seconds / run.run_seconds : 0;
    const segments: BarSegment[] = [
      {
        id: "typical",
        label: "Up to a normal run",
        seconds: upToTypical,
        share: shareOf(upToTypical),
        family: "typical",
      },
      ...added.map((segment) => ({
        ...segment,
        share: shareOf(segment.seconds),
      })),
    ];
    const bySize = [...added].sort((a, b) => b.seconds - a.seconds);
    const normal = secondsInWords(run.typical_seconds);
    const extra = secondsInWords(run.extra_seconds);
    const parts = bySize
      .map(
        (segment) =>
          `${segment.label.toLowerCase()} ${secondsInWords(segment.seconds)}`,
      )
      .join(", ");
    const extraLine = parts
      ? `The extra ${extra} ${wasOrWere(extra)}: ${parts}.`
      : `The extra ${extra} is not split by part: no part added ${secondsInWords(SMALLEST_SHOWN_SECONDS)} or more.`;
    const keyBase = run.extra_seconds > 0 ? run.extra_seconds : addedSum;
    const shown = bySize.filter(
      (segment) => segment.seconds >= SMALLEST_KEY_SHARE * keyBase,
    );
    const smaller = bySize.filter((segment) => !shown.includes(segment));
    const smallerSum = smaller.reduce(
      (sum, segment) => sum + segment.seconds,
      0,
    );
    const multiple =
      run.typical_seconds >= SMALLEST_SHOWN_SECONDS
        ? timesText(run.run_seconds / run.typical_seconds)
        : null;
    const lead = `Took ${secondsInWords(run.run_seconds)}: a normal run of this task takes ${normal}, so ${extra} ${wasOrWere(extra)} extra${multiple ? ` (about ${multiple} times normal)` : ""}.`;
    const quicker = quickerText(run.parts, "normal");
    const saved = secondsInWords(Math.max(0, addedSum - run.extra_seconds));
    const details = [
      run.slowest_step
        ? `Slowest step: ${stepIdTitle(run.slowest_step.step_id)}, ${secondsInWords(run.slowest_step.seconds)} (normal ${secondsInWords(run.slowest_step.typical_seconds)}).`
        : null,
      quicker
        ? `${capitalise(quicker)}, so the outlined part is ${saved} shorter than a normal run and the coloured parts add up to ${saved} more than the extra.`
        : null,
      run.estimated_model_queue
        ? `Estimate, shared by overlapping runs: about ${secondsInWords(run.estimated_model_queue.seconds)} of its model time may have been waiting in vLLM's queue (normal ${secondsInWords(run.estimated_model_queue.typical_seconds)}).`
        : null,
    ].filter((detail): detail is string => detail !== null);
    return {
      runId: run.run_id,
      rank: index + 1,
      taskId: run.group.task_id,
      meta: [
        ...groupSettings(run.group),
        run.state,
        run.created_at.slice(0, 10),
      ],
      lead,
      runText: secondsInWords(run.run_seconds),
      headlineDetail: `${extra} extra${multiple ? ` · ${multiple}× normal` : ""}`,
      normalLabel: `normal ${normal}`,
      extraLabel: `extra ${extra}`,
      runScale: scaleOf(run.run_seconds),
      segments,
      keyParts: shown.map((segment) => ({
        id: segment.id,
        label: segment.label,
        seconds: secondsInWords(segment.seconds),
      })),
      smallerParts:
        smaller.length > 0
          ? {
              ids: smaller.map((segment) => segment.id),
              seconds: secondsInWords(smallerSum),
            }
          : null,
      extraLine,
      details,
    };
  });
}

// ------------------------------------------------------------------------ step paths (M8)

type StepWords = { title: string; past: string };

/**
 * Plain words for a step of a path. Tool arguments are not recorded, so a read is "Read file
 * 2" (the second read in the path), never a file name.
 */
export function stepWords(
  step: Pick<PathStepData, "name" | "occurrence">,
): StepWords {
  const again = step.occurrence > 1;
  switch (step.name) {
    case "read_file":
      return {
        title: `Read file ${step.occurrence}`,
        past: `read file ${step.occurrence}`,
      };
    case "search_docs":
      return again
        ? {
            title: "Search the docs again",
            past: "searched the docs again",
          }
        : {
            title: "Search the docs",
            past: "searched the docs",
          };
    case "apply_patch":
      return again
        ? {
            title: "Write another fix",
            past: "wrote another fix",
          }
        : { title: "Write a fix", past: "wrote a fix" };
    case "run_tests":
      return again
        ? {
            title: "Run the tests again",
            past: "ran the tests again",
          }
        : {
            title: "Run the tests",
            past: "ran the tests",
          };
    case "verify-tests":
      return {
        title: "Final check: the runner's tests",
        past: "reached the final test check",
      };
    case "rejected":
      return {
        title: "Ask for something not allowed",
        past: "asked for something not allowed",
      };
    default: {
      const suffix = again
        ? ` (${step.occurrence}${ordinalSuffix(step.occurrence)} time)`
        : "";
      return {
        title: `Step “${step.name}”${suffix}`,
        past: `took step “${step.name}”${suffix}`,
      };
    }
  }
}

function ordinalSuffix(value: number) {
  const tens = value % 100;
  if (tens >= 11 && tens <= 13) return "th";
  return (
    ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[value % 10] ??
    "th"
  );
}

export const stepTitle = (step: Pick<PathStepData, "name" | "occurrence">) =>
  stepWords(step).title;

export type PathCell = {
  title: string;
  failed: boolean;
  reason: string | null;
} | null;

export type PathRow = {
  number: number;
  passed: PathCell;
  failed: PathCell;
  /** "The difference: failed runs never read file 2", on rows only one side took. */
  difference: string | null;
  description: string;
};

const cell = (step: PathStepData | undefined): PathCell =>
  step
    ? { title: stepTitle(step), failed: step.failed, reason: step.reason }
    : null;

function differenceText(
  passed: PathStepData | undefined,
  failed: PathStepData | undefined,
) {
  if (passed && !failed) {
    const words = stepWords(passed);
    return `The difference: failed runs never ${words.past}${passed.failed ? " (in passed runs, that step failed)" : ""}`;
  }
  if (failed && !passed) {
    const words = stepWords(failed);
    return `The difference: only failed runs ${words.past}${failed.failed ? ", and that step failed" : ""}`;
  }
  return null;
}

const cellWords = (side: string, value: PathCell) =>
  value === null
    ? `${side}: skipped`
    : `${side}: ${value.title}${value.failed ? ", failed" : ""}`;

export function pathRows(comparison: PathComparisonData): PathRow[] {
  const differences = new Set(comparison.difference_rows);
  return comparison.rows.map((row, index) => {
    const passed =
      row.passed === null
        ? undefined
        : comparison.passed_path.steps[row.passed];
    const failed =
      row.failed === null
        ? undefined
        : comparison.failed_path.steps[row.failed];
    const passedCell = cell(passed);
    const failedCell = cell(failed);
    const difference = differences.has(index)
      ? differenceText(passed, failed)
      : null;
    return {
      number: index + 1,
      passed: passedCell,
      failed: failedCell,
      difference,
      description: `Step ${index + 1}. ${cellWords("Passed runs", passedCell)}. ${cellWords("Failed runs", failedCell)}.${difference ? ` ${difference}.` : ""}`,
    };
  });
}

/** How the most common failed path differs from the passed one, one phrase per differing row. */
function pathChanges(comparison: PathComparisonData): string[] {
  return comparison.difference_rows.map((index) => {
    const row = comparison.rows[index];
    if (row.failed === null && row.passed !== null)
      return `skipped “${stepTitle(comparison.passed_path.steps[row.passed])}”`;
    if (row.failed !== null)
      return `added “${stepTitle(comparison.failed_path.steps[row.failed])}”${comparison.failed_path.steps[row.failed].failed ? ", which failed" : ""}`;
    return "";
  });
}

/** The lead sentence: how the task's runs ended and how the two drawn paths differ. */
export function pathLead(comparison: PathComparisonData): string {
  const ended = `On ${comparison.task_id}, ${plural(comparison.passed_runs, "run")} passed and ${formatCount(comparison.failed_runs)} failed${comparison.model_server ? ` on ${comparison.model_server}` : ""}.`;
  const changes = pathChanges(comparison);
  if (changes.length === 0)
    return `${ended} Their most common passed and failed paths took the same steps, so the steps do not explain the outcome.`;
  return `${ended} Compared with the most common passed path, the most common failed path (${plural(comparison.failed_path.runs, "run")}) ${joinWords(changes)}.`;
}

function joinWords(items: readonly string[]) {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

export function pathHeader(path: ObservedPathData): string {
  return `${plural(path.runs, "run")} took this path`;
}

/** Rarer variants that are not drawn, as one footnote. */
export function pathFootnote(comparison: PathComparisonData): string {
  const side = (
    outcome: string,
    total: number,
    drawn: ObservedPathData,
    others: readonly ObservedPathData[],
  ) => {
    const rest = total - drawn.runs;
    if (rest <= 0) return `every ${outcome} run took the path drawn`;
    const listed = others.length;
    return `${plural(rest, `${outcome} run`)} took ${listed === 1 ? "another path" : `${formatCount(listed)}${others.reduce((sum, p) => sum + p.runs, 0) < rest ? " or more" : ""} other paths`} (${others.map((p) => plural(p.runs, "run")).join(", ")})`;
  };
  const notes = [
    `Not drawn: ${side("passed", comparison.passed_runs, comparison.passed_path, comparison.other_passed_paths)}; ${side("failed", comparison.failed_runs, comparison.failed_path, comparison.other_failed_paths)}.`,
  ];
  if (comparison.unordered_runs > 0)
    notes.push(
      `${plural(comparison.unordered_runs, "run")} recorded on more than one clock ${comparison.unordered_runs === 1 ? "is" : "are"} left out, since their steps cannot be put in order.`,
    );
  return notes.join(" ");
}

const keysText = (counts: Record<string, number>) =>
  Object.keys(counts).join(" and ");

/** One setting by name; several as a count, so the caveat stays one readable line. */
const settingsText = (counts: Record<string, number>) => {
  const names = Object.keys(counts);
  return names.length === 1
    ? names[0].toLowerCase()
    : `${formatCount(names.length)} different settings`;
};

const dateRange = (path: ObservedPathData) => {
  const first = path.first_created_at.slice(0, 10);
  const last = path.last_created_at.slice(0, 10);
  return first === last ? `on ${first}` : `from ${first} to ${last}`;
};

/** What the comparison does not prove, with the ways the two groups differ besides the path. */
export function pathCaveats(comparison: PathComparisonData): string[] {
  const { passed_path: passed, failed_path: failed } = comparison;
  const differences: string[] = [];
  if (keysText(passed.model_servers) !== keysText(failed.model_servers))
    differences.push(
      `passed runs used ${keysText(passed.model_servers)} and failed runs ${keysText(failed.model_servers)}`,
    );
  if (keysText(passed.limit_settings) !== keysText(failed.limit_settings))
    differences.push(
      `limit settings: passed runs ${settingsText(passed.limit_settings)}, failed runs ${settingsText(failed.limit_settings)}`,
    );
  const dates = `Passed runs were registered ${dateRange(passed)}, failed runs ${dateRange(failed)}.`;
  return [
    differences.length > 0
      ? `This is an observed difference, not a proven cause: the runs also differ in other ways (${differences.join("; ")}).`
      : "This is an observed difference, not a proven cause: the runs may also differ in ways that are not recorded, such as load at the time.",
    dates,
    "Tool arguments are not recorded, so which file each read opened is not known.",
    "“Passed” means the run ended completed and “failed” that it ended failed, as its runner recorded; a live run records no separate task result, and cancelled runs are left out.",
  ];
}

/** Says which task and model server had nothing to compare, or asks for a task. */
export function noComparisonText(
  task: string | null,
  server: string | null,
): string {
  return task
    ? `Nothing to compare for ${task}${server ? ` on ${server}` : ""}: it needs at least one passed and one failed run.`
    : "Choose a task to compare its passed and failed runs.";
}

/** The summary at the top of the Analysis page for the paths report. */
export function pathsDigest(
  report: Pick<PathReportData, "task_id" | "model_server" | "comparison">,
  comparableTasks: number,
): AnalysisDigest {
  if (comparableTasks === 0)
    return {
      headline: "Nothing to compare yet",
      detail:
        "No task in this scope has both a passed and a failed run, so there is no pair of paths to set side by side.",
      charted: false,
    };
  const comparison = report.comparison;
  if (comparison === null)
    return {
      headline: "Nothing to compare",
      detail: noComparisonText(report.task_id, report.model_server),
      charted: false,
    };
  const runs = comparison.passed_runs + comparison.failed_runs;
  const changes = pathChanges(comparison);
  return {
    headline: `${formatCount(comparison.failed_runs)} of ${plural(runs, "run")} of ${comparison.task_id} failed${comparison.model_server ? ` on ${comparison.model_server}` : ""}`,
    detail:
      changes.length === 0
        ? "Their most common passed and failed paths took the same steps."
        : `Compared with the most common passed path, the most common failed path ${joinWords(changes)}.`,
    charted: true,
  };
}

/** A task's choice in the task menu: "fix-a: 12 passed, 5 failed". */
export const taskChoiceLabel = (task: {
  task_id: string;
  passed: number;
  failed: number;
}) =>
  `${task.task_id}: ${formatCount(task.passed)} passed, ${formatCount(task.failed)} failed`;

/** A model server's choice in the model server menu: "Only vllm: 9 passed, 73 failed". */
export const serverChoiceLabel = (outcome: {
  model_server: string;
  passed: number;
  failed: number;
}) =>
  `Only ${outcome.model_server}: ${formatCount(outcome.passed)} passed, ${formatCount(outcome.failed)} failed`;

/** Model servers that have both passed and failed runs of the task, for a fairer comparison. */
export function sameServerChoices(
  outcomes: readonly { model_server: string; passed: number; failed: number }[],
) {
  return outcomes.filter((outcome) => outcome.passed > 0 && outcome.failed > 0);
}
