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
} from "../lib/live-api-schema";
import { loadLiveOverviewWith } from "../lib/live-overview-load-core";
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
    const load = await loadLiveOverviewWith(run.deps, {
      concurrency: requested,
    });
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
    const load = await loadLiveOverviewWith(run.deps, {
      stepRunLimit: bad,
      concurrency: bad,
    });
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
