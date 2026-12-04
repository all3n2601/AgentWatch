// Synthetic run analysis bodies (api/openapi/analysis.json shapes) for unit and browser tests.
// Every number here is made up for a test; none is recorded evidence.

import type {
  PathReportData,
  SlowRunData,
  SlowRunReportData,
} from "../lib/run-analysis-schema";

export const SLOW_RUN_ID = "5c9d3f10-8a3b-4c2e-9f1a-0d2b7e6a4c11";
export const SECOND_SLOW_RUN_ID = "6d0e4a21-9b4c-4d3f-8a2b-1e3c8f7b5d22";

type Parts = Partial<
  Record<"queue" | "model" | "tools" | "retrieval" | "other", [number, number]>
>;

/** One slow run: `parts` maps a part to [seconds, typical seconds]; others are 0 against 0. */
export function slowRun(
  runId: string,
  parts: Parts,
  overrides: Partial<SlowRunData> = {},
): SlowRunData {
  const all = (["queue", "model", "tools", "retrieval", "other"] as const).map(
    (part) => {
      const [seconds, typical] = parts[part] ?? [0, 0];
      return {
        part,
        seconds,
        typical_seconds: typical,
        extra_seconds: seconds - typical,
      };
    },
  );
  const run = all.reduce((sum, part) => sum + part.seconds, 0);
  const typical = all.reduce((sum, part) => sum + part.typical_seconds, 0);
  return {
    run_id: runId,
    state: "completed",
    created_at: "2026-11-15T23:37:14.148982+00:00",
    group: {
      task_id: "fix-slug-case",
      model_server: "ollama",
      limit_setting: "No limit set",
      runs: 40,
      baseline_runs: 36,
    },
    group_median_seconds: typical,
    group_percentile_seconds: typical * 1.5,
    run_seconds: run,
    typical_seconds: typical,
    extra_seconds: run - typical,
    parts: all,
    slowest_step: {
      step_id: "model-call-1",
      step_type: "model_call",
      seconds: 9,
      typical_seconds: 1,
    },
    estimated_model_queue: null,
    ...overrides,
  };
}

export function slowRunReport(
  overrides: Partial<SlowRunReportData> = {},
): SlowRunReportData {
  const runs = overrides.runs ?? [
    slowRun(SLOW_RUN_ID, { model: [9, 1], tools: [0.5, 0.5], queue: [1, 0] }),
    slowRun(
      SECOND_SLOW_RUN_ID,
      { model: [5, 1], queue: [0.5, 0], tools: [0.2, 0.5] },
      {
        group: {
          task_id: "fix-config",
          model_server: "vllm",
          limit_setting: null,
          runs: 25,
          baseline_runs: 22,
        },
        estimated_model_queue: {
          seconds: 2,
          typical_seconds: 0.5,
          extra_seconds: 1.5,
        },
      },
    ),
  ];
  const totals = (
    ["queue", "model", "tools", "retrieval", "other"] as const
  ).map((part) => ({
    part,
    extra_seconds: runs.reduce(
      (sum, run) =>
        sum + (run.parts.find((p) => p.part === part)?.extra_seconds ?? 0),
      0,
    ),
  }));
  return {
    rule: { percentile: 0.95, median_multiple: 2, min_group_runs: 20 },
    analysed_runs: 70,
    run_limit: 10000,
    truncated: false,
    untimed_runs: {
      no_single_top_step: 1,
      missing_ticks: 0,
      several_clocks: 0,
      overlapping_steps: 0,
    },
    judged_runs: 65,
    judged_groups: 2,
    small_group_runs: 4,
    small_groups: [
      {
        task_id: "fix-retry-delay",
        model_server: "ollama",
        limit_setting: "No limit set",
        runs: 4,
        baseline_runs: 3,
      },
    ],
    slow_run_count: runs.length,
    extra_seconds: totals.reduce((sum, part) => sum + part.extra_seconds, 0),
    extra_by_part: totals,
    estimated_model_queue: {
      runs: 1,
      extra_seconds: 1.5,
      model_extra_seconds: 4,
    },
    listed_limit: 50,
    runs,
    ...overrides,
  };
}

const step = (
  name: string,
  occurrence = 1,
  failed = false,
  reason: string | null = null,
) => ({
  name,
  step_type:
    name === "search_docs" ? ("retrieval" as const) : ("tool" as const),
  occurrence,
  failed,
  reason,
});

const path = (
  outcome: "passed" | "failed",
  runs: number,
  steps: ReturnType<typeof step>[],
  server: string,
  first = "2026-11-05T10:00:00+00:00",
  last = "2026-11-05T12:00:00+00:00",
) => ({
  outcome,
  runs,
  steps,
  model_servers: { [server]: runs },
  limit_settings: { "No limit set": runs },
  first_created_at: first,
  last_created_at: last,
});

/** A task whose failed runs read one file where passed runs read two, and also ran the tests. */
export function pathReport(
  overrides: Partial<PathReportData> = {},
): PathReportData {
  return {
    tasks: [
      { task_id: "fix-window-count", passed: 12, failed: 5 },
      { task_id: "fix-config", passed: 9, failed: 3 },
      { task_id: "fix-always-passes", passed: 30, failed: 0 },
    ],
    tasks_truncated: false,
    task_id: "fix-window-count",
    model_server: null,
    server_outcomes: [
      { model_server: "ollama", passed: 12, failed: 1 },
      { model_server: "vllm", passed: 0, failed: 4 },
    ],
    comparable: true,
    run_limit: 10000,
    truncated: false,
    comparison: {
      task_id: "fix-window-count",
      model_server: null,
      passed_runs: 12,
      failed_runs: 5,
      unordered_runs: 0,
      passed_path: path(
        "passed",
        10,
        [
          step("search_docs"),
          step("read_file"),
          step("read_file", 2),
          step("apply_patch"),
        ],
        "ollama",
      ),
      failed_path: path(
        "failed",
        4,
        [
          step("search_docs"),
          step("read_file"),
          step("apply_patch"),
          step("apply_patch", 2, true, "Only one patch per file is allowed"),
        ],
        "vllm",
        "2026-11-11T10:00:00+00:00",
        "2026-11-26T10:00:00+00:00",
      ),
      rows: [
        { passed: 0, failed: 0 },
        { passed: 1, failed: 1 },
        { passed: 2, failed: null },
        { passed: 3, failed: 2 },
        { passed: null, failed: 3 },
      ],
      difference_rows: [2, 4],
      other_passed_paths: [
        path("passed", 2, [step("search_docs"), step("read_file")], "ollama"),
      ],
      other_failed_paths: [
        path("failed", 1, [step("search_docs"), step("read_file")], "ollama"),
      ],
    },
    ...overrides,
  };
}
