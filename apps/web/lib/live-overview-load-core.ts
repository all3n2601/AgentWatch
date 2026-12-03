import type { AttributionPageData } from "./attribution-schema";
import { LIVE_RUN_LIST_LIMIT, type LiveApiResult } from "./live-api";
import type {
  LiveRunPage,
  LiveRunSnapshot,
  LiveRunStateCounts,
} from "./live-api-schema";
import {
  buildLiveOverview,
  LIVE_STEP_RUN_LIMIT,
  requestedGroupKey,
  resolveGroupKey,
  selectLiveGroup,
  stepSampleRunIds,
  type LiveOverview,
  type Measured,
  type Unavailable,
} from "./live-overview";
import { readRunSnapshot } from "./live-snapshot";
import type { LiveRunView } from "./live-view";

// Reads what the enterprise Home needs from the live API: one page of runs and the scope's
// all-time state counts (in parallel), then for the selected group's newest runs a snapshot
// and an attribution page each. The calls are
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
  /** Every run in the same scope as `runPage`, counted by state; not limited to one page. */
  runCounts: () => Promise<LiveApiResult<LiveRunStateCounts>>;
  /** The run's snapshot; only its steps and gaps are used, so one record is enough. */
  snapshot: (runId: string) => Promise<LiveApiResult<LiveRunSnapshot>>;
  attributions: (runId: string) => Promise<LiveApiResult<AttributionPageData>>;
  /** A monotonic clock in milliseconds; injectable so the deadline is testable. */
  nowMs?: () => number;
};

/** What the Home page can pass: the model switcher's two query parameters. */
export type LiveOverviewRequest = {
  model?: string;
  unlabelled?: boolean;
};

/**
 * Bounds the loader applies. The page never passes these (so they are not part of what a load
 * is keyed by); tests do, to prove each bound.
 */
export type LiveOverviewLimits = {
  /** The list size the worker was asked for; reported, not enforced here. */
  listLimit?: number;
  stepRunLimit?: number;
  concurrency?: number;
  deadlineMs?: number;
};

/**
 * Every run in the scope by state, from its own worker read. Unavailable when that read failed:
 * the page then says so and never shows the page's counts, or zero, in its place.
 */
export type AllTimeCounts = Measured<LiveRunStateCounts> | Unavailable;

/** A load that read the worker: what the page renders. */
export type SettledLiveOverview =
  | {
      kind: "ready";
      overview: LiveOverview;
      /** Visible per-section degradation messages; empty when every read succeeded. */
      notes: string[];
      /** Older runs exist beyond the listed page and are not counted. */
      listTruncated: boolean;
      allTime: AllTimeCounts;
    }
  | { kind: "empty" }
  | { kind: "unavailable"; message: string };

export type LiveOverviewLoad =
  | SettledLiveOverview
  /**
   * Another Home load by the same user is running, so this request made no worker read. Not a
   * failure and not an empty or zero Home: the page says so and asks for a reload.
   */
  | { kind: "busy"; message: string };

export const LIVE_HOME_BUSY_MESSAGE =
  "Your Home is still loading from another request. Reload in a few seconds.";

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

/**
 * The scope-level reads that start every load (the run list and the all-time counts, made in
 * parallel); shared by requests of one user and scope. The two are separate statements, so a
 * run recorded between them can be in one and not the other.
 */
export type RunListRead =
  | {
      kind: "ok";
      runs: LiveRunPage["runs"];
      listTruncated: boolean;
      allTime: AllTimeCounts;
    }
  | { kind: "unavailable"; message: string };

const ALL_TIME_UNAVAILABLE = "All-time totals could not be read:";

/** Never rejects: a failed or thrown counts read is an unavailable reading, never zero. */
async function readAllTime(
  deps: Pick<LiveOverviewDeps, "runCounts">,
): Promise<AllTimeCounts> {
  try {
    const counts = await deps.runCounts();
    return counts.ok
      ? { available: true, value: counts.data }
      : {
          available: false,
          reason: `${ALL_TIME_UNAVAILABLE} ${counts.message}`,
        };
  } catch (error) {
    return {
      available: false,
      reason: `${ALL_TIME_UNAVAILABLE} ${messageOf(error)}`,
    };
  }
}

/** Never rejects: a thrown dependency is an unavailable list, not an unhandled rejection. */
export async function readRunList(
  deps: Pick<LiveOverviewDeps, "runPage" | "runCounts">,
): Promise<RunListRead> {
  const allTime = readAllTime(deps);
  let page: LiveApiResult<LiveRunPage>;
  try {
    page = await deps.runPage();
  } catch (error) {
    await allTime;
    return { kind: "unavailable", message: messageOf(error) };
  }
  if (!page.ok) {
    await allTime;
    return { kind: "unavailable", message: page.message };
  }
  return {
    kind: "ok",
    runs: page.data.runs,
    listTruncated: page.data.next_cursor !== null,
    allTime: await allTime,
  };
}

/**
 * Reads the snapshots and attributions of the selected group's newest runs and builds the
 * overview. `startedMs` is when the whole load began, so the deadline covers the list read too.
 */
export async function loadSelectedGroup(
  deps: LiveOverviewDeps,
  list: Extract<RunListRead, { kind: "ok" }>,
  selectedKey: string,
  limits: LiveOverviewLimits = {},
  startedMs: number = (deps.nowMs ?? (() => performance.now()))(),
): Promise<SettledLiveOverview> {
  const stepRunLimit = positiveInt(limits.stepRunLimit, LIVE_STEP_RUN_LIMIT);
  const concurrency = Math.min(
    positiveInt(limits.concurrency, LIVE_OVERVIEW_CONCURRENCY),
    LIVE_OVERVIEW_CONCURRENCY,
  );
  const deadlineMs = positiveInt(limits.deadlineMs, LIVE_OVERVIEW_DEADLINE_MS);
  const listLimit = positiveInt(limits.listLimit, LIVE_RUN_LIST_LIMIT);
  const nowMs = deps.nowMs ?? (() => performance.now());
  const { runs } = list;

  const sampleIds = stepSampleRunIds(runs, selectedKey, stepRunLimit);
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
    selectedKey,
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
    listTruncated: list.listTruncated,
    allTime: list.allTime,
  };
}

/** One load without any sharing: the list read, then the selected group's reads. */
export async function loadLiveOverviewWith(
  deps: LiveOverviewDeps,
  request: LiveOverviewRequest,
  limits: LiveOverviewLimits = {},
): Promise<SettledLiveOverview> {
  const nowMs = deps.nowMs ?? (() => performance.now());
  const startedMs = nowMs();
  const list = await readRunList(deps);
  if (list.kind !== "ok") return list;
  const selection = selectLiveGroup(list.runs, request);
  if (selection === null) return { kind: "empty" };
  return loadSelectedGroup(
    deps,
    list,
    selection.selected.key,
    limits,
    startedMs,
  );
}

// ---------------------------------------------------------------------------------------
// Admission: what keeps one signed-in member from loading the worker
//
// One Home view costs up to 1 list + 1 count + 20 snapshot + 20 attribution reads, and every
// read opens its own database connection in the worker (it has no pool). So per web-server
// process:
//  - a user has at most ONE running load; a different request by the same user makes no worker
//    read and renders `busy`. Only a request for the same scope and the same RESOLVED group
//    (junk `?model=` values resolve to the largest group) joins the running load and shares
//    its result. The list read is shared too, because resolving a request's group needs it.
//  - a successful, complete result is kept for a short cooldown (default 5 s) per user, scope
//    and resolved group, so a reload inside it makes no worker read. This is a deliberate,
//    bounded exception to "no cache": data may be up to the cooldown old, a failure, a result
//    with read notes or one without its all-time counts is never kept, and the entry count is
//    capped.
// Both are per process: several web servers multiply them, and the worker has no limit of its
// own. Callers authorise first (the page runs `requirePageSession` before any of this), so a
// revoked session never reaches the cooldown; the cache holds nothing across users.

/** How long a successful Home load is reused for the same user, scope and group. */
export const LIVE_HOME_COOLDOWN_MS = 5_000;
/** Cooldown entries kept per process; the oldest is dropped first. */
export const LIVE_HOME_CACHE_LIMIT = 64;
const MAX_COOLDOWN_SECONDS = 60;

/**
 * Reads AGENTWATCH_HOME_COOLDOWN_SECONDS: unset or blank is the default, 0 turns the cooldown
 * off, and anything that is not a number from 0 to 60 is the default rather than a surprise.
 */
export function homeCooldownMs(raw: string | undefined): number {
  if (raw === undefined || raw.trim() === "") return LIVE_HOME_COOLDOWN_MS;
  const seconds = Number(raw);
  return Number.isFinite(seconds) &&
    seconds >= 0 &&
    seconds <= MAX_COOLDOWN_SECONDS
    ? seconds * 1000
    : LIVE_HOME_COOLDOWN_MS;
}

export type LiveHomeGateOptions = {
  /** A monotonic clock in milliseconds. */
  nowMs: () => number;
  /** 0 turns the cooldown off; a load is still limited to one per user. */
  cooldownMs: number;
  maxCached?: number;
};

/** Whose Home this is: the verified session's user and the validated admin scope. */
export type LiveHomeIdentity = {
  userId: string;
  /** The admin's chosen scope; undefined for a member's own enterprise. */
  enterprise: string | undefined;
};

type ReadyLoad = Extract<SettledLiveOverview, { kind: "ready" }>;

type RunningLoad = {
  scopeKey: string;
  list: Promise<RunListRead>;
  /** The group the first request resolved to; null when there is no list or no run. */
  groupKey: Promise<string | null>;
  result: Promise<SettledLiveOverview>;
};

type CooledLoad = {
  userId: string;
  scopeKey: string;
  atMs: number;
  /** Every group of the overview, largest first, so a junk model can be resolved without a read. */
  groupKeys: string[];
  selectedKey: string;
  load: ReadyLoad;
};

const scopeKeyOf = (enterprise: string | undefined) =>
  JSON.stringify(enterprise ?? null);

export function createLiveHomeGate(options: LiveHomeGateOptions) {
  const { nowMs, cooldownMs } = options;
  const maxCached = options.maxCached ?? LIVE_HOME_CACHE_LIMIT;
  const running = new Map<string, RunningLoad>();
  const cooled = new Map<string, CooledLoad>();
  const busy: LiveOverviewLoad = {
    kind: "busy",
    message: LIVE_HOME_BUSY_MESSAGE,
  };

  /** Entries older than the cooldown go; a clock that moved backwards ends an entry too. */
  const pruneCooled = (now: number) => {
    for (const [key, entry] of cooled)
      if (!(now - entry.atMs >= 0 && now - entry.atMs < cooldownMs))
        cooled.delete(key);
  };

  const cooledFor = (
    userId: string,
    scopeKey: string,
    request: LiveOverviewRequest,
  ): ReadyLoad | null => {
    if (cooldownMs <= 0) return null;
    pruneCooled(nowMs());
    const fresh = [...cooled.values()].filter(
      (entry) => entry.userId === userId && entry.scopeKey === scopeKey,
    );
    if (fresh.length === 0) return null;
    const requested = requestedGroupKey(request);
    const direct = fresh.find((entry) => entry.selectedKey === requested);
    if (direct !== undefined) return direct.load;
    // The request names no cached group: resolve it as the worker's list would have.
    const newest = fresh.reduce((a, b) => (b.atMs > a.atMs ? b : a));
    const resolved = resolveGroupKey(newest.groupKeys, request);
    return fresh.find((entry) => entry.selectedKey === resolved)?.load ?? null;
  };

  const remember = (userId: string, scopeKey: string, load: ReadyLoad) => {
    // A load with read notes or without its all-time counts is partial, and one that failed is
    // not a result: none is reused.
    if (cooldownMs <= 0 || load.notes.length > 0 || !load.allTime.available)
      return;
    const now = nowMs();
    pruneCooled(now);
    const selectedKey = load.overview.selected.key;
    const key = JSON.stringify([userId, scopeKey, selectedKey]);
    cooled.delete(key);
    cooled.set(key, {
      userId,
      scopeKey,
      atMs: now,
      groupKeys: load.overview.groups.map((group) => group.key),
      selectedKey,
      load,
    });
    while (cooled.size > maxCached) {
      const oldest = cooled.keys().next();
      if (oldest.done) break;
      cooled.delete(oldest.value);
    }
  };

  const start = (
    { userId, enterprise }: LiveHomeIdentity,
    request: LiveOverviewRequest,
    deps: LiveOverviewDeps,
    limits: LiveOverviewLimits,
  ): Promise<SettledLiveOverview> => {
    const scopeKey = scopeKeyOf(enterprise);
    const clock = deps.nowMs ?? nowMs;
    const loadDeps = { ...deps, nowMs: clock };
    const startedMs = clock();
    const list = readRunList(loadDeps);
    const groupKey = list.then((read) =>
      read.kind === "ok"
        ? (selectLiveGroup(read.runs, request)?.selected.key ?? null)
        : null,
    );
    const result = (async (): Promise<SettledLiveOverview> => {
      const read = await list;
      if (read.kind !== "ok") return read;
      const key = await groupKey;
      if (key === null) return { kind: "empty" };
      return loadSelectedGroup(loadDeps, read, key, limits, startedMs);
    })().then(
      (settled) => {
        release();
        if (settled.kind === "ready") remember(userId, scopeKey, settled);
        return settled;
      },
      (error: unknown) => {
        release();
        throw error;
      },
    );
    const slot: RunningLoad = { scopeKey, list, groupKey, result };
    // Set before any await: a second request of this user sees the slot in the same tick.
    running.set(userId, slot);
    function release() {
      if (running.get(userId) === slot) running.delete(userId);
    }
    return result;
  };

  /** Joins the running load when it is the same scope and resolved group, else `busy`. */
  const joinOrBusy = async (
    slot: RunningLoad,
    scopeKey: string,
    request: LiveOverviewRequest,
  ): Promise<LiveOverviewLoad> => {
    if (slot.scopeKey !== scopeKey) return busy;
    const [read, ownerKey] = await Promise.all([slot.list, slot.groupKey]);
    // Nothing to resolve a group against (list failed or no runs): the same outcome for all.
    if (read.kind !== "ok" || ownerKey === null) return slot.result;
    const mine = selectLiveGroup(read.runs, request)?.selected.key;
    return mine === ownerKey ? slot.result : busy;
  };

  /**
   * The Home load for an already authorised user. `makeDeps` runs only when a load starts, so a
   * busy or cooled request builds no API client. Every request is served from reads made with
   * the first requester's session (same user id), at most one load deadline old.
   */
  return {
    load(
      identity: LiveHomeIdentity,
      request: LiveOverviewRequest,
      makeDeps: () => LiveOverviewDeps,
      limits: LiveOverviewLimits = {},
    ): Promise<LiveOverviewLoad> {
      const scopeKey = scopeKeyOf(identity.enterprise);
      const reused = cooledFor(identity.userId, scopeKey, request);
      if (reused !== null) return Promise.resolve(reused);
      const slot = running.get(identity.userId);
      if (slot !== undefined) return joinOrBusy(slot, scopeKey, request);
      return start(identity, request, makeDeps(), limits);
    },
  };
}
