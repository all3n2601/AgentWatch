import { z } from "zod";
import type {
  ObservedPath,
  PathComparison,
  PathReport,
  SlowRun,
  SlowRunReport,
} from "@agentwatch/sdk";
import { LIVE_RUN_STATES } from "./live-api-schema";

// Runtime validation of the run analysis responses (api/openapi/analysis.json): unusually slow
// runs (M11) and passed/failed step paths (M8). Objects are loose so the worker may add fields
// compatibly; every number must be finite, and counts whole and non-negative.

export const TIME_PARTS = [
  "queue",
  "model",
  "tools",
  "retrieval",
  "other",
] as const;
export type TimePart = (typeof TIME_PARTS)[number];
export const UNTIMED_REASONS = [
  "no_single_top_step",
  "missing_ticks",
  "several_clocks",
  "overlapping_steps",
] as const;
export type UntimedReason = (typeof UNTIMED_REASONS)[number];

const count = z.number().int().nonnegative();
const finite = z.number().finite();
const nonNegative = finite.nonnegative();
const timestamp = z.iso.datetime({ offset: true });
const stepType = z.enum(["model_call", "tool", "retrieval", "other"]);

const runGroup = z.looseObject({
  task_id: z.string(),
  model_server: z.string().nullable(),
  limit_setting: z.string().nullable(),
  /** Timed completed and failed runs of the group. */
  runs: count,
  /** Timed completed runs: the only ones that set the group's median and percentile. */
  baseline_runs: count,
});

const slowRun = z.looseObject({
  run_id: z.uuid(),
  state: z.enum(LIVE_RUN_STATES),
  created_at: timestamp,
  group: runGroup,
  group_median_seconds: nonNegative,
  group_percentile_seconds: nonNegative,
  run_seconds: nonNegative,
  typical_seconds: nonNegative,
  extra_seconds: finite,
  parts: z.array(
    z.looseObject({
      part: z.enum(TIME_PARTS),
      seconds: nonNegative,
      typical_seconds: nonNegative,
      extra_seconds: finite,
    }),
  ),
  slowest_step: z
    .looseObject({
      step_id: z.string(),
      step_type: stepType,
      seconds: nonNegative,
      typical_seconds: nonNegative,
    })
    .nullable(),
  estimated_model_queue: z
    .looseObject({
      seconds: nonNegative,
      typical_seconds: nonNegative,
      extra_seconds: finite,
    })
    .nullable(),
}) satisfies z.ZodType<SlowRun>;

export const slowRunReportSchema = z.looseObject({
  rule: z.looseObject({
    percentile: finite.min(0).max(1),
    median_multiple: finite.positive(),
    min_group_runs: count,
  }),
  analysed_runs: count,
  run_limit: count,
  truncated: z.boolean(),
  // Keyed by reason; any string key is kept so a reason added later does not fail the read.
  untimed_runs: z.record(z.string(), count),
  judged_runs: count,
  judged_groups: count,
  small_group_runs: count,
  small_groups: z.array(runGroup),
  slow_run_count: count,
  extra_seconds: finite,
  extra_by_part: z.array(
    z.looseObject({ part: z.enum(TIME_PARTS), extra_seconds: finite }),
  ),
  estimated_model_queue: z
    .looseObject({
      runs: count,
      extra_seconds: finite,
      model_extra_seconds: finite,
    })
    .nullable(),
  listed_limit: count,
  runs: z.array(slowRun),
}) satisfies z.ZodType<SlowRunReport>;
export type SlowRunReportData = z.infer<typeof slowRunReportSchema>;
export type SlowRunData = SlowRunReportData["runs"][number];

const observedPath = z.looseObject({
  outcome: z.enum(["passed", "failed"]),
  runs: count,
  steps: z.array(
    z.looseObject({
      name: z.string(),
      step_type: z.enum(["tool", "retrieval", "other"]),
      occurrence: count.min(1),
      failed: z.boolean(),
      reason: z.string().nullable(),
    }),
  ),
  model_servers: z.record(z.string(), count),
  limit_settings: z.record(z.string(), count),
  first_created_at: timestamp,
  last_created_at: timestamp,
}) satisfies z.ZodType<ObservedPath>;

const pathComparison = z
  .looseObject({
    task_id: z.string(),
    model_server: z.string().nullable(),
    passed_runs: count,
    failed_runs: count,
    unordered_runs: count,
    passed_path: observedPath,
    failed_path: observedPath,
    rows: z.array(
      z.looseObject({ passed: count.nullable(), failed: count.nullable() }),
    ),
    difference_rows: z.array(count),
    other_passed_paths: z.array(observedPath),
    other_failed_paths: z.array(observedPath),
  })
  // Every row must point at a step its path has, so the view never reads past a path's end.
  .refine(
    (comparison) =>
      comparison.rows.every(
        (row) =>
          (row.passed === null ||
            row.passed < comparison.passed_path.steps.length) &&
          (row.failed === null ||
            row.failed < comparison.failed_path.steps.length) &&
          (row.passed !== null || row.failed !== null),
      ) &&
      comparison.difference_rows.every(
        (index) => index < comparison.rows.length,
      ),
    { message: "Aligned rows must point at steps of the two paths" },
  ) satisfies z.ZodType<PathComparison>;

export const pathReportSchema = z.looseObject({
  tasks: z.array(
    z.looseObject({ task_id: z.string(), passed: count, failed: count }),
  ),
  tasks_truncated: z.boolean(),
  task_id: z.string().nullable(),
  model_server: z.string().nullable(),
  server_outcomes: z.array(
    z.looseObject({ model_server: z.string(), passed: count, failed: count }),
  ),
  comparable: z.boolean(),
  run_limit: count,
  truncated: z.boolean(),
  comparison: pathComparison.nullable(),
}) satisfies z.ZodType<PathReport>;
export type PathReportData = z.infer<typeof pathReportSchema>;
export type PathComparisonData = NonNullable<PathReportData["comparison"]>;
export type ObservedPathData = PathComparisonData["passed_path"];
export type PathStepData = ObservedPathData["steps"][number];
