import assert from "node:assert/strict";
import test from "node:test";
import {
  attributionPageSchema,
  type AttributionPageData,
} from "../lib/attribution-schema";
import type { LiveApiResult } from "../lib/live-api";
import {
  runPageSchema,
  runSnapshotSchema,
  type LiveRunPage,
  type LiveRunSnapshot,
  type LiveRunStateCounts,
} from "../lib/live-api-schema";
import {
  createLiveHomeGate,
  homeCooldownMs,
  LIVE_HOME_BUSY_MESSAGE,
  LIVE_HOME_CACHE_LIMIT,
  LIVE_HOME_COOLDOWN_MS,
  loadLiveOverviewWith,
  type LiveOverviewDeps,
  type LiveOverviewLoad,
} from "../lib/live-overview-load-core";
import { LIVE_STEP_RUN_LIMIT } from "../lib/live-overview";
import {
  attributionItem,
  attributionPage,
  attributionRecord,
  CONFIDENT_CPU,
  modelStatus,
  scored,
} from "./attribution-fixtures";
import {
  at,
  finishedStepView,
  runIdFor,
  runSnapshot,
  runSummary,
} from "./live-fixtures";

// Synthetic fixtures only: these tests drive the loader with scripted deps, never a worker.

type RunSpec = { model?: string | null; state?: string; second?: number };

function runPage(specs: RunSpec[], nextCursor: number | null = null) {
  return runPageSchema.parse({
    runs: specs.map((spec, index) =>
      runSummary(runIdFor(index + 1), index + 1, spec.state ?? "completed", {
        model: spec.model,
        createdAt: at(spec.second ?? index),
      }),
    ),
    next_cursor: nextCursor,
  });
}

const ok = <T>(data: T): LiveApiResult<T> => ({ ok: true, data });

/** Synthetic all-time counts; deliberately unlike any page so a mix-up shows. */
const COUNTS: LiveRunStateCounts = {
  total: 5928,
  queued: 0,
  running: 0,
  completed: 5750,
  failed: 177,
  cancelled: 1,
  first_created_at: "2026-10-03T08:00:00Z",
  last_created_at: "2026-11-26T22:48:10Z",
};
const counted = async () => ok(COUNTS);
const failure = (message: string): LiveApiResult<never> => ({
  ok: false,
  kind: "unavailable",
  message,
});

function snapshotOf(runId: string): LiveRunSnapshot {
  return runSnapshotSchema.parse(
    runSnapshot(
      {
        state: "completed",
        steps: [
          finishedStepView("step-0", { runId, queue: 1, execution: 2 }),
          finishedStepView("step-1", { runId, type: "model_call" }),
        ],
      },
      runId,
    ),
  );
}

function attributionsOf(runId: string): AttributionPageData {
  return attributionPageSchema.parse(
    attributionPage(
      runId,
      [
        attributionItem(
          1,
          attributionRecord(runId, "step-0", {
            verdict: "cpu_sandbox",
            model: scored(CONFIDENT_CPU),
          }),
        ),
      ],
      { model: modelStatus("ready_promoted") },
    ),
  );
}

/** Scripted deps that log every call and the highest number of calls in flight at once. */
function scripted(
  page: LiveApiResult<LiveRunPage>,
  overrides: {
    snapshot?: (id: string) => LiveApiResult<LiveRunSnapshot>;
    attributions?: (id: string) => LiveApiResult<AttributionPageData>;
    counts?: () => Promise<LiveApiResult<LiveRunStateCounts>>;
    delayMs?: number;
  } = {},
) {
  const log: string[] = [];
  let inFlight = 0;
  let peak = 0;
  const track = async <T>(entry: string, result: () => T): Promise<T> => {
    log.push(entry);
    inFlight += 1;
    peak = Math.max(peak, inFlight);
    await new Promise((resolve) => setTimeout(resolve, overrides.delayMs ?? 0));
    inFlight -= 1;
    return result();
  };
  return {
    log,
    peak: () => peak,
    deps: {
      runPage: () => track("list", () => page),
      // Not logged: the tests below count step reads; the counts read has its own tests.
      runCounts: overrides.counts ?? counted,
      snapshot: (id: string) =>
        track(`snapshot:${id}`, () =>
          (overrides.snapshot ?? ((rid) => ok(snapshotOf(rid))))(id),
        ),
      attributions: (id: string) =>
        track(`attributions:${id}`, () =>
          (overrides.attributions ?? ((rid) => ok(attributionsOf(rid))))(id),
        ),
    },
  };
}

test("a list failure is unavailable with the worker's message, never empty", async () => {
  const { deps, log } = scripted(failure("The live API could not be reached."));
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "unavailable");
  assert.match(
    load.kind === "unavailable" ? load.message : "",
    /could not be reached/,
  );
  assert.deepEqual(log, ["list"]);
});

test("an empty list is empty, distinct from unavailable, and reads nothing else", async () => {
  const { deps, log } = scripted(ok(runPage([])));
  const load = await loadLiveOverviewWith(deps, {});
  assert.deepEqual(load, { kind: "empty" });
  assert.deepEqual(log, ["list"]);
});

test("only the selected group's newest 20 runs are fetched for steps and attributions", async () => {
  const specs: RunSpec[] = [];
  for (let n = 0; n < 30; n += 1) specs.push({ model: "alpha", second: n });
  for (let n = 0; n < 5; n += 1) specs.push({ model: "beta", second: 100 + n });
  const { deps, log } = scripted(ok(runPage(specs)));
  const load = await loadLiveOverviewWith(deps, { model: "alpha" });
  assert.equal(load.kind, "ready");
  // runs 1..30 are alpha (created at seconds 0..29): the newest 20 are runs 11..30.
  const expected = new Set(
    Array.from({ length: 20 }, (_, index) => runIdFor(11 + index)),
  );
  const snapshotIds = log
    .filter((entry) => entry.startsWith("snapshot:"))
    .map((entry) => entry.slice("snapshot:".length));
  const attributionIds = log
    .filter((entry) => entry.startsWith("attributions:"))
    .map((entry) => entry.slice("attributions:".length));
  assert.equal(snapshotIds.length, LIVE_STEP_RUN_LIMIT);
  assert.deepEqual(new Set(snapshotIds), expected);
  assert.deepEqual(new Set(attributionIds), expected);
  assert.equal(log.filter((entry) => entry === "list").length, 1);
  if (load.kind === "ready") {
    assert.equal(load.overview.selected.label, "alpha");
    assert.equal(load.overview.scope.stepRunsCovered, 20);
    assert.deepEqual(load.notes, []);
  }
});

test("a model that is not in the list falls back to the largest group and fetches its runs", async () => {
  const { deps, log } = scripted(
    ok(runPage([{ model: "alpha" }, { model: "alpha" }, { model: "beta" }])),
  );
  const load = await loadLiveOverviewWith(deps, { model: "forged-model" });
  assert.equal(load.kind, "ready");
  if (load.kind === "ready")
    assert.equal(load.overview.selected.label, "alpha");
  const fetched = log.filter((entry) => entry.startsWith("snapshot:"));
  assert.equal(fetched.length, 2);
});

test("the unlabelled flag selects the unlabelled group", async () => {
  const { deps } = scripted(
    ok(runPage([{ model: "alpha" }, {}, {}, { model: null }])),
  );
  const load = await loadLiveOverviewWith(deps, { unlabelled: true });
  assert.equal(load.kind, "ready");
  if (load.kind === "ready") {
    assert.equal(load.overview.selected.label, null);
    assert.equal(load.overview.scope.stepRunsSampled, 3);
  }
});

test("concurrency never exceeds 4, even when a larger value is requested", async () => {
  const specs: RunSpec[] = Array.from({ length: 20 }, (_, n) => ({
    model: "alpha",
    second: n,
  }));
  for (const requested of [undefined, 4, 99]) {
    const run = scripted(ok(runPage(specs)), { delayMs: 3 });
    const load = await loadLiveOverviewWith(
      run.deps,
      {},
      { concurrency: requested },
    );
    assert.equal(load.kind, "ready");
    assert.ok(run.peak() <= 4, `peak ${run.peak()} for ${requested}`);
    assert.ok(run.peak() >= 2, "reads actually overlap");
  }
});

test("limits at or below zero never reach the sampler and fall back to the defaults", async () => {
  const specs: RunSpec[] = Array.from({ length: 25 }, (_, n) => ({
    model: "alpha",
    second: n,
  }));
  for (const bad of [0, -3, Number.NaN, 2.5]) {
    const run = scripted(ok(runPage(specs)));
    const load = await loadLiveOverviewWith(
      run.deps,
      {},
      { stepRunLimit: bad, concurrency: bad },
    );
    assert.equal(load.kind, "ready");
    assert.equal(
      run.log.filter((entry) => entry.startsWith("snapshot:")).length,
      LIVE_STEP_RUN_LIMIT,
      `limit ${bad}`,
    );
  }
});

test("a failing snapshot adds a note, narrows coverage, and the rest still render", async () => {
  const failing = runIdFor(2);
  const { deps } = scripted(
    ok(runPage([{ model: "alpha" }, { model: "alpha" }, { model: "alpha" }])),
    {
      snapshot: (id) =>
        id === failing
          ? failure("The live API did not respond within 8 s.")
          : ok(snapshotOf(id)),
    },
  );
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.equal(load.overview.scope.stepRunsSampled, 3);
  assert.equal(load.overview.scope.stepRunsCovered, 2);
  assert.equal(load.overview.steps.available, true);
  assert.equal(load.notes.length, 1);
  assert.match(load.notes[0], /1 of 3 sampled runs/);
  assert.match(load.notes[0], /did not respond within 8 s/);
  // Attributions were unaffected.
  assert.equal(load.overview.attributionCoverage.runsRead, 3);
});

test("failing attributions degrade only their sections with a note", async () => {
  const { deps } = scripted(
    ok(runPage([{ model: "alpha" }, { model: "alpha" }])),
    {
      attributions: () =>
        failure("The live API returned a body that is not JSON."),
    },
  );
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.equal(load.overview.steps.available, true);
  assert.equal(load.overview.telemetry.available, false);
  assert.equal(load.overview.attributionCoverage.runsFailed, 2);
  assert.equal(load.notes.length, 1);
  assert.match(load.notes[0], /Attributions could not be read for 2 of 2/);
});

test("a thrown dependency is a failed read, not an unhandled rejection or a zero", async () => {
  const run = scripted(ok(runPage([{ model: "alpha" }, { model: "alpha" }])));
  const load = await loadLiveOverviewWith(
    {
      ...run.deps,
      snapshot: async () => {
        throw new Error("socket hang up");
      },
    },
    {},
  );
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.equal(load.overview.steps.available, false);
  assert.match(
    load.notes.join(" "),
    /Step details could not be read for 2 of 2/,
  );
});

test("a thrown list read is unavailable", async () => {
  const load = await loadLiveOverviewWith(
    {
      runPage: async () => {
        throw new Error("boom");
      },
      runCounts: counted,
      snapshot: async () => failure("x"),
      attributions: async () => failure("x"),
    },
    {},
  );
  assert.equal(load.kind, "unavailable");
});

test("a snapshot or attribution page for another run is never substituted", async () => {
  const other = runIdFor(99);
  const { deps } = scripted(ok(runPage([{ model: "alpha" }])), {
    snapshot: () => ok(snapshotOf(other)),
    attributions: () => ok(attributionsOf(other)),
  });
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.equal(load.overview.steps.available, false);
  assert.equal(load.overview.attributionCoverage.runsRead, 0);
  assert.match(load.notes.join(" "), /another run/);
});

test("reads stop at the deadline and the skipped reads are noted, not counted as zero", async () => {
  let now = 0;
  const specs: RunSpec[] = Array.from({ length: 10 }, (_, n) => ({
    model: "alpha",
    second: n,
  }));
  const run = scripted(ok(runPage(specs)));
  const load = await loadLiveOverviewWith(
    {
      ...run.deps,
      nowMs: () => now,
      snapshot: async (id) => {
        now += 6_000; // each snapshot "takes" 6 s of the 20 s budget
        return ok(snapshotOf(id));
      },
    },
    {},
    { concurrency: 1, deadlineMs: 20_000 },
  );
  assert.equal(load.kind, "ready");
  if (load.kind !== "ready") return;
  assert.ok(load.overview.scope.stepRunsCovered < 10);
  assert.ok(load.overview.scope.stepRunsCovered >= 1);
  assert.match(load.notes.join(" "), /stopped reading after 20 s/i);
});

test("a truncated list is reported so the page can say older runs are not counted", async () => {
  const { deps } = scripted(ok(runPage([{ model: "alpha" }], 41)));
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "ready");
  if (load.kind === "ready") assert.equal(load.listTruncated, true);
  const complete = await loadLiveOverviewWith(
    scripted(ok(runPage([{ model: "alpha" }]))).deps,
    {},
  );
  if (complete.kind === "ready") assert.equal(complete.listTruncated, false);
});

test("the concurrency cap holds when reads reject or fail", async () => {
  const specs: RunSpec[] = Array.from({ length: 20 }, (_, n) => ({
    model: "alpha",
    second: n,
  }));
  const run = scripted(ok(runPage(specs)), {
    delayMs: 3,
    snapshot: (id) => {
      if (Number.parseInt(id.slice(-2), 16) % 2 === 0)
        throw new Error("The connection was reset.");
      return failure("The live API did not respond within 8 s.");
    },
    attributions: () => {
      throw new Error("The connection was reset.");
    },
  });
  const load = await loadLiveOverviewWith(run.deps, {});
  assert.equal(load.kind, "ready");
  assert.ok(run.peak() <= 4, `peak ${run.peak()}`);
  assert.ok(run.peak() >= 2, "reads actually overlap");
  // Every sampled read was still attempted: a rejection never stops the others.
  assert.equal(
    run.log.filter((entry) => entry.startsWith("snapshot:")).length,
    20,
  );
  assert.equal(
    run.log.filter((entry) => entry.startsWith("attributions:")).length,
    20,
  );
  if (load.kind === "ready") assert.equal(load.overview.steps.available, false);
});

// ---------------------------------------------------------------------------------------
// Admission: one load per user, the resolved group as the key, and a short cooldown. The
// clock is injected and every worker read is counted, so there are no sleeps and no workers.

/**
 * Deps whose reads count themselves; the list read waits for `releaseList()` and the other
 * reads for `releaseReads()`, so a test can hold a load open and issue more requests.
 */
function gated(specs: RunSpec[], overrides: { listFails?: boolean } = {}) {
  const calls = { list: 0, counts: 0, snapshot: 0, attributions: 0 };
  const open = () => {
    let release: () => void = () => undefined;
    const promise = new Promise<void>((resolve) => {
      release = resolve;
    });
    return { promise, release };
  };
  const listGate = open();
  const readGate = open();
  const deps: LiveOverviewDeps = {
    runPage: async () => {
      calls.list += 1;
      await listGate.promise;
      return overrides.listFails
        ? failure("The live API could not be reached.")
        : ok(runPage(specs));
    },
    runCounts: async () => {
      calls.counts += 1;
      await listGate.promise;
      return ok(COUNTS);
    },
    snapshot: async (id) => {
      calls.snapshot += 1;
      await readGate.promise;
      return ok(snapshotOf(id));
    },
    attributions: async (id) => {
      calls.attributions += 1;
      await readGate.promise;
      return ok(attributionsOf(id));
    },
  };
  return {
    calls,
    deps,
    total: () =>
      calls.list + calls.counts + calls.snapshot + calls.attributions,
    releaseList: () => listGate.release(),
    releaseReads: () => readGate.release(),
    releaseAll: () => {
      listGate.release();
      readGate.release();
    },
  };
}

/** Lets queued promise continuations run; no timers are involved. */
const flush = async () => {
  for (let turn = 0; turn < 20; turn += 1) await Promise.resolve();
};

const GROUPS: RunSpec[] = [
  { model: "alpha", second: 1 },
  { model: "alpha", second: 2 },
  { model: "beta", second: 3 },
  { model: null, second: 4 },
];

function newGate(options: { cooldownMs?: number; maxCached?: number } = {}) {
  const clock = { now: 0 };
  const gate = createLiveHomeGate({
    nowMs: () => clock.now,
    cooldownMs: options.cooldownMs ?? LIVE_HOME_COOLDOWN_MS,
    maxCached: options.maxCached,
  });
  return { gate, clock };
}

const me = { userId: "user-1", enterprise: undefined };

const selectedLabel = (load: LiveOverviewLoad) =>
  load.kind === "ready" ? load.overview.selected.label : load.kind;

test("N concurrent requests with N junk models from one user make one set of worker reads", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  const requests = Array.from({ length: 12 }, (_, n) =>
    gate.load(me, { model: `junk-${n}` }, () => run.deps),
  );
  run.releaseAll();
  const loads = await Promise.all(requests);
  // Every junk model resolves to the largest group, so all share one load and one result.
  assert.ok(loads.every((load) => load === loads[0]));
  assert.equal(selectedLabel(loads[0]), "alpha");
  // 1 list + 2 runs of the resolved group x (snapshot + attributions), not 12 times that.
  assert.deepEqual(run.calls, {
    list: 1,
    counts: 1,
    snapshot: 2,
    attributions: 2,
  });
});

test("a request for another group by the same user is busy and starts no worker read", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  const first = gate.load(me, {}, () => run.deps);
  let built = 0;
  const other = gate.load(me, { model: "beta" }, () => {
    built += 1;
    return run.deps;
  });
  const unlabelled = gate.load(me, { unlabelled: true }, () => {
    built += 1;
    return run.deps;
  });
  run.releaseAll();
  const [shared, busyBeta, busyUnlabelled] = await Promise.all([
    first,
    other,
    unlabelled,
  ]);
  assert.equal(shared.kind, "ready");
  for (const load of [busyBeta, busyUnlabelled])
    assert.deepEqual(load, { kind: "busy", message: LIVE_HOME_BUSY_MESSAGE });
  assert.equal(built, 0, "a busy request builds no API client");
  assert.deepEqual(run.calls, {
    list: 1,
    counts: 1,
    snapshot: 2,
    attributions: 2,
  });
});

test("a different scope by the same user is busy while a load runs", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  const first = gate.load(me, {}, () => run.deps);
  const scoped = await gate.load(
    { userId: me.userId, enterprise: "unassigned" },
    {},
    () => run.deps,
  );
  assert.equal(scoped.kind, "busy");
  run.releaseAll();
  await first;
  assert.equal(run.calls.list, 1);
});

test("the busy state is not an error, an empty Home or zeros, and the user can load again once it settles", async () => {
  const { gate } = newGate({ cooldownMs: 0 });
  const run = gated(GROUPS);
  const first = gate.load(me, {}, () => run.deps);
  // Telling a different group from the running one takes the shared list, not more reads.
  run.releaseList();
  const busy = await gate.load(me, { model: "beta" }, () => run.deps);
  assert.equal(busy.kind, "busy");
  assert.match(
    busy.kind === "busy" ? busy.message : "",
    /still loading from another request\. Reload in a few seconds\./,
  );
  run.releaseAll();
  await first;
  const second = gated(GROUPS);
  second.releaseAll();
  const later = await gate.load(me, { model: "beta" }, () => second.deps);
  assert.equal(selectedLabel(later), "beta");
  assert.equal(second.calls.list, 1);
});

test("another user is never blocked and never shares a load", async () => {
  const { gate } = newGate();
  const mine = gated(GROUPS);
  const theirs = gated(GROUPS);
  const first = gate.load(me, {}, () => mine.deps);
  const second = gate.load(
    { userId: "user-2", enterprise: undefined },
    {},
    () => theirs.deps,
  );
  mine.releaseAll();
  theirs.releaseAll();
  const [a, b] = await Promise.all([first, second]);
  assert.equal(a.kind, "ready");
  assert.equal(b.kind, "ready");
  assert.notEqual(a, b);
  assert.equal(mine.calls.list, 1);
  assert.equal(theirs.calls.list, 1);
});

test("a joining request waits for the shared list and gets the same failure", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS, { listFails: true });
  const first = gate.load(me, {}, () => run.deps);
  const second = gate.load(me, { model: "beta" }, () => run.deps);
  await flush();
  assert.equal(run.calls.list, 1);
  run.releaseAll();
  const [a, b] = await Promise.all([first, second]);
  assert.equal(a.kind, "unavailable");
  assert.equal(b, a);
});

test("the cooldown serves a repeat inside 5 s without a worker call and reads again after", async () => {
  const { gate, clock } = newGate();
  const first = gated(GROUPS);
  first.releaseAll();
  const loaded = await gate.load(me, {}, () => first.deps);
  assert.equal(loaded.kind, "ready");
  const readsAfterFirst = first.total();

  clock.now = 4_999;
  let built = 0;
  const repeat = await gate.load(me, {}, () => {
    built += 1;
    return first.deps;
  });
  assert.equal(repeat, loaded);
  // A junk model resolves to the same group, so it is served from the same entry.
  assert.equal(
    await gate.load(me, { model: "forged" }, () => first.deps),
    loaded,
  );
  assert.equal(built, 0);
  assert.equal(first.total(), readsAfterFirst);

  clock.now = 5_000;
  const second = gated(GROUPS);
  second.releaseAll();
  const refreshed = await gate.load(me, {}, () => second.deps);
  assert.notEqual(refreshed, loaded);
  assert.equal(second.calls.list, 1);
});

test("the cooldown is keyed by user, scope and resolved group and never crosses them", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  run.releaseAll();
  const alpha = await gate.load(me, {}, () => run.deps);
  assert.equal(selectedLabel(alpha), "alpha");

  const reads = async (
    identity: { userId: string; enterprise: string | undefined },
    request: { model?: string; unlabelled?: boolean },
  ) => {
    const next = gated(GROUPS);
    next.releaseAll();
    const load = await gate.load(identity, request, () => next.deps);
    return { load, listReads: next.calls.list };
  };
  // Another user, another scope and another real group each read the worker.
  const otherUser = await reads(
    { userId: "user-2", enterprise: undefined },
    {},
  );
  assert.equal(otherUser.listReads, 1);
  assert.notEqual(otherUser.load, alpha);
  const otherScope = await reads(
    { userId: "user-1", enterprise: "unassigned" },
    {},
  );
  assert.equal(otherScope.listReads, 1);
  const beta = await reads(me, { model: "beta" });
  assert.equal(beta.listReads, 1);
  assert.equal(selectedLabel(beta.load), "beta");
  // The first entries are still there for their own key.
  assert.equal((await reads(me, {})).listReads, 0);
  assert.equal((await reads(me, { model: "beta" })).listReads, 0);
});

test("a failed load and a load with read notes are not kept", async () => {
  const { gate } = newGate();
  const down = gated(GROUPS, { listFails: true });
  down.releaseAll();
  assert.equal((await gate.load(me, {}, () => down.deps)).kind, "unavailable");
  const afterFailure = gated(GROUPS);
  afterFailure.releaseAll();
  assert.equal(
    (await gate.load(me, {}, () => afterFailure.deps)).kind,
    "ready",
  );
  assert.equal(afterFailure.calls.list, 1, "the failure was not served again");

  const partial = newGate();
  const flaky = gated(GROUPS);
  flaky.releaseAll();
  const withNotes = await partial.gate.load(me, {}, () => ({
    ...flaky.deps,
    snapshot: async () => failure("The live API did not respond within 8 s."),
  }));
  assert.equal(withNotes.kind, "ready");
  assert.ok(withNotes.kind === "ready" && withNotes.notes.length > 0);
  const retry = gated(GROUPS);
  retry.releaseAll();
  await partial.gate.load(me, {}, () => retry.deps);
  assert.equal(retry.calls.list, 1, "a partial result was not served again");
});

test("an empty Home is not kept, so a first run shows up on the next request", async () => {
  const { gate } = newGate();
  const none = gated([]);
  none.releaseAll();
  assert.deepEqual(await gate.load(me, {}, () => none.deps), { kind: "empty" });
  const next = gated(GROUPS);
  next.releaseAll();
  assert.equal((await gate.load(me, {}, () => next.deps)).kind, "ready");
  assert.equal(next.calls.list, 1);
});

test("a cooldown of zero turns the reuse off but a user still runs one load at a time", async () => {
  const { gate } = newGate({ cooldownMs: 0 });
  const first = gated(GROUPS);
  first.releaseAll();
  await gate.load(me, {}, () => first.deps);
  const second = gated(GROUPS);
  second.releaseAll();
  await gate.load(me, {}, () => second.deps);
  assert.equal(second.calls.list, 1);
  const held = gated(GROUPS);
  const running = gate.load(me, {}, () => held.deps);
  held.releaseList();
  assert.equal(
    (await gate.load(me, { model: "beta" }, () => held.deps)).kind,
    "busy",
  );
  held.releaseAll();
  await running;
});

test("the cooldown cache is bounded and drops the oldest entry first", async () => {
  const { gate, clock } = newGate({ maxCached: 3 });
  const users = ["u1", "u2", "u3", "u4", "u5"];
  for (const userId of users) {
    const run = gated(GROUPS);
    run.releaseAll();
    await gate.load({ userId, enterprise: undefined }, {}, () => run.deps);
    clock.now += 1;
  }
  const listReads = async (userId: string) => {
    const run = gated(GROUPS);
    run.releaseAll();
    await gate.load({ userId, enterprise: undefined }, {}, () => run.deps);
    return run.calls.list;
  };
  // The newest three are served from the cache (checked first, as reading adds entries).
  assert.equal(await listReads("u5"), 0);
  assert.equal(await listReads("u4"), 0);
  assert.equal(await listReads("u3"), 0);
  // The two oldest were evicted.
  assert.equal(await listReads("u1"), 1);
  assert.ok(LIVE_HOME_CACHE_LIMIT >= 1);
});

test("an entry expires when the clock moves backwards, never serving a negative age", async () => {
  const { gate, clock } = newGate();
  clock.now = 10_000;
  const first = gated(GROUPS);
  first.releaseAll();
  await gate.load(me, {}, () => first.deps);
  clock.now = 9_000;
  const again = gated(GROUPS);
  again.releaseAll();
  await gate.load(me, {}, () => again.deps);
  assert.equal(again.calls.list, 1);
});

test("the cooldown comes from AGENTWATCH_HOME_COOLDOWN_SECONDS: default 5, 0 off, junk the default", () => {
  assert.equal(LIVE_HOME_COOLDOWN_MS, 5_000);
  assert.equal(homeCooldownMs(undefined), 5_000);
  assert.equal(homeCooldownMs(""), 5_000);
  assert.equal(homeCooldownMs("0"), 0);
  assert.equal(homeCooldownMs("2.5"), 2_500);
  for (const bad of ["abc", "-1", "61", "NaN", "Infinity"])
    assert.equal(homeCooldownMs(bad), 5_000, bad);
});

test("a rejecting load releases the user's slot so the next request can start", async () => {
  const { gate } = newGate();
  const broken: LiveOverviewDeps = {
    runPage: async () => ok(runPage(GROUPS)),
    runCounts: counted,
    snapshot: async () => {
      throw new Error("boom");
    },
    attributions: async () => {
      throw new Error("boom");
    },
  };
  const degraded = await gate.load(me, {}, () => broken);
  assert.equal(degraded.kind, "ready");
  const next = gated(GROUPS);
  next.releaseAll();
  await gate.load(me, {}, () => next.deps);
  assert.equal(next.calls.list, 1);
});

test("a ready load carries the scope's all-time counts from their own read", async () => {
  const { deps } = scripted(
    ok(runPage([{ model: "alpha" }, { model: "alpha" }])),
  );
  const load = await loadLiveOverviewWith(deps, {});
  assert.equal(load.kind, "ready");
  assert.deepEqual(load.kind === "ready" && load.allTime, {
    available: true,
    value: COUNTS,
  });
  // The page's own figures stay the page's: 2 listed runs, not the 5,928 counted.
  assert.equal(load.kind === "ready" && load.overview.scope.runsListed, 2);
});

test("all-time counts that cannot be read are unavailable with the reason, never zero", async () => {
  for (const counts of [
    async () => failure("The live API responded with HTTP 503."),
    async (): Promise<LiveApiResult<LiveRunStateCounts>> => {
      throw new Error("socket hang up");
    },
  ]) {
    const { deps } = scripted(ok(runPage([{ model: "alpha" }])), { counts });
    const load = await loadLiveOverviewWith(deps, {});
    assert.equal(load.kind, "ready", "the page still renders its own runs");
    const allTime = load.kind === "ready" ? load.allTime : null;
    assert.equal(allTime?.available, false);
    assert.match(
      allTime && !allTime.available ? allTime.reason : "",
      /^All-time totals could not be read: (The live API responded with HTTP 503\.|socket hang up)$/,
    );
  }
});

test("a load without its all-time counts is not kept for the cooldown", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  run.releaseAll();
  const partial = await gate.load(me, {}, () => ({
    ...run.deps,
    runCounts: async () => failure("The live API could not be reached."),
  }));
  assert.ok(partial.kind === "ready" && !partial.allTime.available);
  const retry = gated(GROUPS);
  retry.releaseAll();
  const next = await gate.load(me, {}, () => retry.deps);
  assert.equal(retry.calls.list, 1, "the partial result was not served again");
  assert.equal(retry.calls.counts, 1);
  assert.ok(next.kind === "ready" && next.allTime.available);
});

test("the counts are read once per load, alongside the list, and shared by a joining request", async () => {
  const { gate } = newGate();
  const run = gated(GROUPS);
  const first = gate.load(me, {}, () => run.deps);
  const joined = gate.load(me, { model: "forged" }, () => run.deps);
  await flush();
  // Both scope reads start before either answers.
  assert.deepEqual([run.calls.list, run.calls.counts], [1, 1]);
  run.releaseAll();
  const [a, b] = await Promise.all([first, joined]);
  assert.equal(a, b);
  assert.equal(run.calls.counts, 1);
});
