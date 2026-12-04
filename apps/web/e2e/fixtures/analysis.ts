import type {
  PathReportData,
  SlowRunReportData,
} from "../../lib/run-analysis-schema";
import { pathReport, slowRunReport } from "../../tests/analysis-fixtures";

// Synthetic run analysis bodies (api/openapi/analysis.json) for browser tests only.

export * from "../../tests/analysis-fixtures";

export type AnalysisKind = "slow-runs" | "paths";

/** What the worker answers for a scope with no runs: nothing analysed, nothing judged. */
export function emptySlowRunReport(): SlowRunReportData {
  return slowRunReport({
    analysed_runs: 0,
    untimed_runs: {
      no_single_top_step: 0,
      missing_ticks: 0,
      several_clocks: 0,
      overlapping_steps: 0,
    },
    judged_runs: 0,
    judged_groups: 0,
    small_group_runs: 0,
    small_groups: [],
    slow_run_count: 0,
    extra_seconds: 0,
    extra_by_part: (
      ["queue", "model", "tools", "retrieval", "other"] as const
    ).map((part) => ({ part, extra_seconds: 0 })),
    estimated_model_queue: {
      runs: 0,
      extra_seconds: 0,
      model_extra_seconds: 0,
    },
    runs: [],
  });
}

/** What the worker answers for a scope with no runs, echoing the requested task and server. */
export function emptyPathReport(
  task: string | null,
  server: string | null,
): PathReportData {
  return pathReport({
    tasks: [],
    task_id: task,
    model_server: task === null ? null : server,
    server_outcomes: [],
    comparable: false,
    comparison: null,
  });
}
