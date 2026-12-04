import type { LiveApiResult } from "./live-api";
import { analysisIdentifier, type AnalysisApi } from "./run-analysis-api";
import type { PathReportData, SlowRunReportData } from "./run-analysis-schema";

// Which analysis reads the Analysis page makes. The API is injected, so tenancy stays with
// the worker (`serverAnalysisApi` forwards the session) and tests can script each answer.

export type SlowRunsLoad =
  | { kind: "ready"; report: SlowRunReportData }
  | { kind: "unavailable"; message: string };

export type RunPathsLoad =
  | {
      kind: "ready";
      report: PathReportData;
      /** Tasks with at least one passed and one failed run, the only ones compared. */
      comparableTasks: PathReportData["tasks"];
    }
  | { kind: "unavailable"; message: string };

/** The Analysis page's `?task=` and `?server=`, kept only when each is one acceptable value. */
export function runPathsQuery(params: {
  task?: string | readonly string[];
  server?: string | readonly string[];
}): { task: string | undefined; server: string | undefined } {
  return {
    task: analysisIdentifier(params.task),
    server: analysisIdentifier(params.server),
  };
}

/** The reason only: each panel's own title already says which analysis could not be read. */
const unavailable = (result: { message: string }) => ({
  kind: "unavailable" as const,
  message: result.message,
});

async function settle<T>(read: () => Promise<LiveApiResult<T>>) {
  try {
    return await read();
  } catch (error) {
    return {
      ok: false as const,
      kind: "unavailable" as const,
      message:
        error instanceof Error && error.message
          ? error.message
          : "The read failed unexpectedly.",
    };
  }
}

export async function loadSlowRuns(
  api: Pick<AnalysisApi, "slowRuns">,
): Promise<SlowRunsLoad> {
  const result = await settle(() => api.slowRuns());
  return result.ok
    ? { kind: "ready", report: result.data }
    : unavailable(result);
}

const comparable = (tasks: PathReportData["tasks"]) =>
  tasks.filter((task) => task.passed > 0 && task.failed > 0);

/**
 * The requested task's comparison; without one, the comparable task with the most failed
 * runs (the worker lists those first), which takes a second read once the list is known.
 */
export async function loadRunPaths(
  api: Pick<AnalysisApi, "paths">,
  { task, server }: { task?: string; server?: string },
): Promise<RunPathsLoad> {
  const first = await settle(() => api.paths(task, task ? server : undefined));
  if (!first.ok) return unavailable(first);
  const tasks = comparable(first.data.tasks);
  if (task !== undefined || tasks.length === 0)
    return { kind: "ready", report: first.data, comparableTasks: tasks };
  const chosen = await settle(() => api.paths(tasks[0].task_id));
  return chosen.ok
    ? {
        kind: "ready",
        report: chosen.data,
        comparableTasks: comparable(chosen.data.tasks),
      }
    : unavailable(chosen);
}
