import assert from "node:assert/strict";
import test from "node:test";
import type { DashboardData } from "../lib/experiment-schema";
import type { LiveApiResult } from "../lib/live-api";
import {
  runPageSchema,
  runSnapshotSchema,
  type LiveRunPage,
  type LiveRunSnapshot,
} from "../lib/live-api-schema";
import { loadRunViewWith } from "../lib/run-load-core";
import { loadRunsPageWith } from "../lib/runs-page-load-core";
import {
  canReadSavedHistory,
  noSavedHistory,
} from "../lib/saved-history-access";
import { RUN_ID, runSnapshot, runSummary } from "./live-fixtures";

const SAVED: DashboardData = {
  experiments: [],
  warnings: ["saved-history-was-read"],
  source: "local",
};
const snapshot: LiveRunSnapshot = runSnapshotSchema.parse(runSnapshot());
const page: LiveRunPage = runPageSchema.parse({
  runs: [runSummary(RUN_ID, 3)],
  next_cursor: null,
});

function recorder() {
  const reads: string[] = [];
  return {
    reads,
    deps: {
      loadExperiments: async () => {
        reads.push("experiments");
        return SAVED;
      },
      loadRequestedRuns: async () => {
        reads.push("requested");
        return SAVED;
      },
    },
  };
}

test("only a platform admin may read saved research history", () => {
  assert.equal(canReadSavedHistory("platform_admin"), true);
  assert.equal(canReadSavedHistory("enterprise_member"), false);
  const none = noSavedHistory();
  assert.deepEqual(none.experiments, []);
  assert.match(none.warnings.join(" "), /enterprise accounts/);
});

test("a member's run page never reads saved history or local artifacts", async () => {
  const { reads, deps } = recorder();
  const live = async (): Promise<LiveApiResult<LiveRunSnapshot>> => ({
    ok: true,
    data: snapshot,
  });
  const loaded = await loadRunViewWith(
    { ...deps, liveSnapshot: live },
    RUN_ID,
    "enterprise_member",
  );
  assert.equal(loaded?.view.source, "live");
  assert.deepEqual(loaded?.data.experiments, []);
  assert.deepEqual(reads, []);
});

test("a run the member's scope cannot see is not found, not looked up in saved history", async () => {
  const { reads, deps } = recorder();
  const missing = async (): Promise<LiveApiResult<LiveRunSnapshot>> => ({
    ok: false,
    kind: "not_found",
    message: "The live API has no such run.",
  });
  assert.equal(
    await loadRunViewWith(
      { ...deps, liveSnapshot: missing },
      RUN_ID,
      "enterprise_member",
    ),
    null,
  );
  assert.deepEqual(reads, []);
});

test("a platform admin still falls back to saved history when the live API has no such run", async () => {
  const { reads, deps } = recorder();
  const missing = async (): Promise<LiveApiResult<LiveRunSnapshot>> => ({
    ok: false,
    kind: "not_found",
    message: "x",
  });
  await loadRunViewWith(
    { ...deps, liveSnapshot: missing },
    RUN_ID,
    "platform_admin",
  );
  assert.deepEqual(reads, ["requested"]);
});

test("an invalid run id reads nothing for either role", async () => {
  const { reads, deps } = recorder();
  for (const role of ["platform_admin", "enterprise_member"] as const)
    assert.equal(
      await loadRunViewWith(
        {
          ...deps,
          liveSnapshot: async () => {
            throw new Error("must not be called");
          },
        },
        "not-a-uuid",
        role,
      ),
      null,
    );
  assert.deepEqual(reads, []);
});

const query = { query: "", liveBefore: null };
const livePage = async (): Promise<LiveApiResult<LiveRunPage>> => ({
  ok: true,
  data: page,
});

test("a member's Runs page lists live runs only and says saved history does not apply", async () => {
  const { reads, deps } = recorder();
  const data = await loadRunsPageWith(
    { ...deps, runPage: livePage },
    query,
    "enterprise_member",
  );
  assert.deepEqual(reads, []);
  assert.equal(data.saved.source, "restricted");
  assert.deepEqual(data.saved.rows, []);
  assert.equal(data.saved.nextCursor, null);
  assert.equal(data.live.status, "ready");
});

test("a platform admin's Runs page reads both stores as before", async () => {
  const { reads, deps } = recorder();
  const data = await loadRunsPageWith(
    { ...deps, runPage: livePage },
    query,
    "platform_admin",
  );
  assert.deepEqual(reads, ["experiments"]);
  assert.equal(data.saved.source, "local");
});

test("an unreadable live page is reported as unavailable for a member too", async () => {
  const { deps } = recorder();
  const data = await loadRunsPageWith(
    {
      ...deps,
      runPage: async () => ({
        ok: false,
        kind: "unavailable",
        message: "down",
      }),
    },
    query,
    "enterprise_member",
  );
  assert.deepEqual(data.live, { status: "unavailable", reason: "down" });
});
