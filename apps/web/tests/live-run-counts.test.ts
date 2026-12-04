import assert from "node:assert/strict";
import test from "node:test";
import { createLiveApi } from "../lib/live-api";
import { fakeFetch } from "./live-fixtures";

// The all-time state counts client (`GET /v1/live/runs/counts`). Every body here is synthetic.

const RUNS_URL = "http://live.test/v1/live/runs";
const json = (body: unknown, status = 200) => Response.json(body, { status });

const counts = (patch: Record<string, unknown> = {}) => ({
  total: 5928,
  queued: 0,
  running: 0,
  completed: 5750,
  failed: 177,
  cancelled: 1,
  first_created_at: "2026-10-03T08:00:00Z",
  last_created_at: "2026-11-26T22:48:10Z",
  ...patch,
});

test("counts are read from the counts route in the list's scope", async () => {
  const { fetchImpl, requested } = fakeFetch(() => json(counts()));

  const member = await createLiveApi(RUNS_URL, { fetchImpl }).runStateCounts();
  assert.ok(member.ok);
  assert.equal(member.data.total, 5928);
  assert.equal(requested[0].pathname, "/v1/live/runs/counts");
  assert.equal(requested[0].searchParams.has("enterprise"), false);

  await createLiveApi(RUNS_URL, {
    fetchImpl,
    enterprise: "unassigned",
  }).runStateCounts();
  assert.equal(requested[1].pathname, "/v1/live/runs/counts");
  assert.equal(requested[1].searchParams.get("enterprise"), "unassigned");
});

test("an empty scope is a measured zero with no dates", async () => {
  const { fetchImpl } = fakeFetch(() =>
    json(
      counts({
        total: 0,
        completed: 0,
        failed: 0,
        cancelled: 0,
        first_created_at: null,
        last_created_at: null,
      }),
    ),
  );
  const result = await createLiveApi(RUNS_URL, { fetchImpl }).runStateCounts();
  assert.ok(result.ok);
  assert.equal(result.data.total, 0);
  assert.equal(result.data.first_created_at, null);
});

test("a body whose counts or dates disagree is an invalid response, never a reading", async () => {
  for (const body of [
    counts({ total: 10 }),
    counts({ failed: -1, total: 5750 }),
    counts({ first_created_at: null }),
    counts({
      first_created_at: "2026-11-27T00:00:00Z",
      last_created_at: "2026-11-26T00:00:00Z",
    }),
    counts({
      total: 0,
      completed: 0,
      failed: 0,
      cancelled: 0,
    }),
    { total: 1 },
  ]) {
    const { fetchImpl } = fakeFetch(() => json(body));
    const result = await createLiveApi(RUNS_URL, {
      fetchImpl,
    }).runStateCounts();
    assert.equal(result.ok, false, JSON.stringify(body));
    assert.equal(!result.ok && result.kind, "invalid_response");
  }
});

test("a worker failure is reported as unavailable", async () => {
  const { fetchImpl } = fakeFetch(() =>
    json({ detail: "Database unavailable" }, 503),
  );
  const result = await createLiveApi(RUNS_URL, { fetchImpl }).runStateCounts();
  assert.equal(result.ok, false);
  assert.equal(!result.ok && result.kind, "unavailable");
});
