import type { AttributionPageData } from "./attribution-schema";
import { LIVE_RUN_LIST_LIMIT, type LiveApiResult } from "./live-api";
import type { LiveRunPage, LiveRunSnapshot } from "./live-api-schema";
import {
  buildLiveOverview,
  LIVE_STEP_RUN_LIMIT,
  selectLiveGroup,
  stepSampleRunIds,
  type LiveOverview,
} from "./live-overview";
import { readRunSnapshot } from "./live-snapshot";
import type { LiveRunView } from "./live-view";

// Reads what the enterprise Home needs from the live API: one page of runs, then for the
// selected group's newest runs a snapshot and an attribution page each. The calls are
// injected, so tenancy stays where it is enforced (the worker, through `serverLiveApi`) and
// this module only decides which reads to make, bounds them, and turns failures into notes.

/** Reads in flight at once; the worker's pool is shared with ingestion. */
export const LIVE_OVERVIEW_CONCURRENCY = 4;
/**
 * No new read starts after this long. Each read is also bounded by the live API's own timeout,
 * so the whole load takes at most this plus one such timeout.
 */
export const LIVE_OVERVIEW_DEADLINE_MS = 20_000;

export type LiveOverviewDeps = {
  runPage: () => Promise<LiveApiResult<LiveRunPage>>;
  /** The run's snapshot; only its steps and gaps are used, so one record is enough. */
  snapshot: (runId: string) => Promise<LiveApiResult<LiveRunSnapshot>>;
  attributions: (runId: string) => Promise<LiveApiResult<AttributionPageData>>;
  /** A monotonic clock in milliseconds; injectable so the deadline is testable. */
  nowMs?: () => number;
};

export type LiveOverviewRequest = {
  model?: string;
  unlabelled?: boolean;
  /** The list size the worker was asked for; reported, not enforced here. */
  listLimit?: number;
  stepRunLimit?: number;
  concurrency?: number;
  deadlineMs?: number;
};

export type LiveOverviewLoad =
  | {
      kind: "ready";
      overview: LiveOverview;
      /** Visible per-section degradation messages; empty when every read succeeded. */
      notes: string[];
      /** Older runs exist beyond the listed page and are not counted. */
      listTruncated: boolean;
    }
  | { kind: "empty" }
  | { kind: "unavailable"; message: string };

/** A positive whole number, else the fallback: a bad limit never reaches the sampler. */
const positiveInt = (value: number | undefined, fallback: number) =>
  value !== undefined && Number.isSafeInteger(value) && value > 0
    ? value
    : fallback;

type Failure = { runId: string; message: string };

const plural = (count: number, noun: string) =>
  `${count} ${noun}${count === 1 ? "" : "s"}`;

/** Runs `tasks` with at most `limit` in flight; a task never rejects, so none is lost. */
async function runBounded(
  tasks: readonly (() => Promise<void>)[],
  limit: number,
): Promise<void> {
  let next = 0;
  const worker = async () => {
    while (next < tasks.length) {
      const task = tasks[next];
      next += 1;
      await task();
    }
  };
  await Promise.all(
    Array.from({ length: Math.min(limit, tasks.length) }, worker),
  );
}

const messageOf = (error: unknown) =>
  error instanceof Error && error.message
    ? error.message
    : "The read failed unexpectedly.";

/** One note for a kind of read: how many runs failed and the distinct reasons. */
function failureNote(
  what: string,
  failures: readonly Failure[],
  sampled: number,
) {
  if (failures.length === 0) return [];
  const reasons = [...new Set(failures.map((failure) => failure.message))];
  return [
    `${what} could not be read for ${failures.length} of ${plural(sampled, "sampled run")}: ${reasons.join(" ")}`,
  ];
}

export async function loadLiveOverviewWith(
  deps: LiveOverviewDeps,
  request: LiveOverviewRequest,
): Promise<LiveOverviewLoad> {
  const stepRunLimit = positiveInt(request.stepRunLimit, LIVE_STEP_RUN_LIMIT);
  const concurrency = Math.min(
    positiveInt(request.concurrency, LIVE_OVERVIEW_CONCURRENCY),
    LIVE_OVERVIEW_CONCURRENCY,
  );
  const deadlineMs = positiveInt(request.deadlineMs, LIVE_OVERVIEW_DEADLINE_MS);
  const listLimit = positiveInt(request.listLimit, LIVE_RUN_LIST_LIMIT);
  const nowMs = deps.nowMs ?? (() => performance.now());
  const startedMs = nowMs();

  let page: LiveApiResult<LiveRunPage>;
  try {
    page = await deps.runPage();
  } catch (error) {
    return { kind: "unavailable", message: messageOf(error) };
  }
  if (!page.ok) return { kind: "unavailable", message: page.message };
  const runs = page.data.runs;
  const selection = selectLiveGroup(runs, request);
  if (selection === null) return { kind: "empty" };

  const sampleIds = stepSampleRunIds(
    runs,
    selection.selected.key,
    stepRunLimit,
  );
  const snapshots = new Map<string, LiveRunView | "failed">();
  const attributions = new Map<string, AttributionPageData | "failed">();
  const snapshotFailures: Failure[] = [];
  const attributionFailures: Failure[] = [];
  let skipped = 0;

  const overDeadline = () => nowMs() - startedMs >= deadlineMs;
  const fail = (
    failures: Failure[],
    into: Map<string, "failed" | LiveRunView | AttributionPageData>,
    runId: string,
    message: string,
  ) => {
    into.set(runId, "failed");
    failures.push({ runId, message });
  };

  const tasks = sampleIds.flatMap((runId) => [
    async () => {
      if (overDeadline()) {
        skipped += 1;
        snapshots.set(runId, "failed");
        return;
      }
      try {
        const result = await deps.snapshot(runId);
        if (!result.ok)
          fail(snapshotFailures, snapshots, runId, result.message);
        else if (result.data.run_id !== runId)
          fail(
            snapshotFailures,
            snapshots,
            runId,
            "The live API returned the snapshot of another run, which is not used.",
          );
        else snapshots.set(runId, readRunSnapshot(result.data, []));
      } catch (error) {
        fail(snapshotFailures, snapshots, runId, messageOf(error));
      }
    },
    async () => {
      if (overDeadline()) {
        skipped += 1;
        attributions.set(runId, "failed");
        return;
      }
      try {
        const result = await deps.attributions(runId);
        if (!result.ok)
          fail(attributionFailures, attributions, runId, result.message);
        else if (result.data.run_id !== runId)
          fail(
            attributionFailures,
            attributions,
            runId,
            "The live API returned the attributions of another run, which are not used.",
          );
        else attributions.set(runId, result.data);
      } catch (error) {
        fail(attributionFailures, attributions, runId, messageOf(error));
      }
    },
  ]);
  await runBounded(tasks, concurrency);

  const overview = buildLiveOverview({
    runs,
    listLimit,
    selectedKey: selection.selected.key,
    snapshots,
    attributions,
    stepRunLimit,
  });
  if (overview === null) return { kind: "empty" };
  const notes = [
    ...failureNote("Step details", snapshotFailures, sampleIds.length),
    ...failureNote("Attributions", attributionFailures, sampleIds.length),
    ...(skipped > 0
      ? [
          `Stopped reading after ${deadlineMs / 1000} s; ${plural(skipped, "read")} for the sampled runs ${skipped === 1 ? "was" : "were"} not made.`,
        ]
      : []),
  ];
  return {
    kind: "ready",
    overview,
    notes,
    listTruncated: page.data.next_cursor !== null,
  };
}

/** Loads currently being read, by `liveLoadKey`; see `shareInFlightLoad`. */
export type InFlightLoads = Map<string, Promise<LiveOverviewLoad>>;

/**
 * What makes two Home loads the same read: the signed-in user, the admin scope (undefined for
 * a member's own enterprise) and the requested group. JSON, not a delimiter, so a model label
 * holding any character cannot make two different requests collide.
 */
export function liveLoadKey(request: {
  userId: string;
  enterprise: string | undefined;
  model: string | undefined;
  unlabelled: boolean;
}): string {
  return JSON.stringify([
    request.userId,
    request.enterprise ?? null,
    request.model ?? null,
    request.unlabelled,
  ]);
}

/**
 * Lets identical concurrent requests wait on one load instead of each making the Home's worker
 * reads (up to 41 requests). This is not a cache: the entry is removed the moment the load
 * settles, whether it resolved or rejected, so nothing is served afterwards and an error is
 * never kept. Callers must key by everything that changes the answer (`liveLoadKey`).
 */
export function shareInFlightLoad(
  inFlight: InFlightLoads,
  key: string,
  start: () => Promise<LiveOverviewLoad>,
): Promise<LiveOverviewLoad> {
  const existing = inFlight.get(key);
  if (existing !== undefined) return existing;
  const shared: Promise<LiveOverviewLoad> = (async () => start())().finally(
    () => {
      if (inFlight.get(key) === shared) inFlight.delete(key);
    },
  );
  inFlight.set(key, shared);
  return shared;
}
