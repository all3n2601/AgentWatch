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
import { compareSource } from "../lib/compare-page";
import { liveUnavailableDetail, runsScopeLine } from "../lib/runs-page";
import { loadRunViewWith, RunUnavailableError } from "../lib/run-load-core";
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

test("a member's run is not reported missing when the live API fails", async () => {
  const { reads, deps } = recorder();
  for (const kind of [
    "unavailable",
    "invalid_response",
    "invalid_request",
  ] as const)
    await assert.rejects(
      loadRunViewWith(
        {
          ...deps,
          liveSnapshot: async (): Promise<LiveApiResult<LiveRunSnapshot>> => ({
            ok: false,
            kind,
            message: "The live API did not answer.",
          }),
        },
        RUN_ID,
        "enterprise_member",
      ),
      RunUnavailableError,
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

const query = { query: "", group: "all" as const, liveBefore: null };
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
  assert.deepEqual(data.live, {
    status: "unavailable",
    reason: "down",
    filter: { search: "", group: "all" },
  });
});

const ACME = "33333333-3333-4333-8333-333333333333";

test("under an enterprise or unassigned filter a platform admin's Runs page leaves saved history out and says so", async () => {
  for (const scope of [ACME, "unassigned"]) {
    const { reads, deps } = recorder();
    const data = await loadRunsPageWith(
      { ...deps, runPage: livePage },
      query,
      "platform_admin",
      scope,
    );
    assert.deepEqual(reads, [], scope);
    assert.equal(data.saved.source, "filtered_out");
    assert.deepEqual(data.saved.rows, []);
    assert.equal(data.live.status, "ready");
    assert.match(
      runsScopeLine(data),
      /saved project history excluded under the enterprise filter/,
    );
    assert.doesNotMatch(runsScopeLine(data), /local artifact/);
  }
});

test("without a filter the admin's scope line still counts saved runs", async () => {
  const { deps } = recorder();
  const data = await loadRunsPageWith(
    { ...deps, runPage: livePage },
    query,
    "platform_admin",
  );
  assert.match(
    runsScopeLine(data),
    /local artifact files \(history unavailable\)/,
  );
});

test("a member's scope line does not mention saved history at all", async () => {
  const { deps } = recorder();
  const data = await loadRunsPageWith(
    { ...deps, runPage: livePage },
    query,
    "enterprise_member",
  );
  assert.doesNotMatch(runsScopeLine(data), /saved|local/);
});

test("a down live API never tells a member or a filtered admin that saved runs are listed", async () => {
  const { deps } = recorder();
  const down = async (): Promise<LiveApiResult<LiveRunPage>> => ({
    ok: false,
    kind: "unavailable",
    message: "down",
  });
  for (const [role, scope] of [
    ["enterprise_member", undefined],
    ["platform_admin", ACME],
  ] as const) {
    const data = await loadRunsPageWith(
      { ...deps, runPage: down },
      query,
      role,
      scope,
    );
    assert.doesNotMatch(liveUnavailableDetail(data), /shows saved runs only/);
    assert.match(liveUnavailableDetail(data), /No saved runs apply/);
  }
  const admin = await loadRunsPageWith(
    { ...deps, runPage: down },
    query,
    "platform_admin",
  );
  assert.match(liveUnavailableDetail(admin), /shows saved runs only/);
});

test("Compare names a member's restricted history honestly, never as the local fallback", () => {
  assert.equal(noSavedHistory().source, "restricted");
  const restricted = compareSource(noSavedHistory().source);
  assert.equal(restricted.localFallback, false);
  assert.doesNotMatch(restricted.label, /[Ll]ocal/);
  assert.match(restricted.label, /not available to your account/);
  assert.deepEqual(compareSource("database"), {
    label: "Saved run history",
    localFallback: false,
  });
  assert.equal(compareSource("local").localFallback, true);
  assert.equal(compareSource(undefined).localFallback, true);
});
