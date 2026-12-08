import assert from "node:assert/strict";
import test from "node:test";
import { scriptedServerLoad } from "../e2e/fixtures/admin-analysis";
import { stackView } from "../lib/admin-stack-health";
import type { ProbeResult } from "../lib/stack-probe";

const NOW = new Date("2026-12-06T12:00:00Z");
const ok = (elapsedMs: number): ProbeResult => ({ state: "ok", elapsedMs });
const load = (last: string | null) => {
  const data = scriptedServerLoad(NOW);
  return {
    status: "ok" as const,
    data: { ...data, totals: { ...data.totals, last_minute: last } },
  };
};
const view = (overrides: Partial<Parameters<typeof stackView>[0]> = {}) =>
  stackView({
    readiness: ok(12),
    load: load("2026-12-06T11:57:00Z"),
    cloud: { state: "not-on-google-cloud" },
    asOf: NOW.toISOString(),
    ...overrides,
  });
const byId = (result: ReturnType<typeof view>, id: string) =>
  result.checks.find((check) => check.id === id)!;

test("everything answering says so and gives the last report's age", () => {
  const result = view();
  assert.equal(byId(result, "api").tone, "ok");
  assert.equal(byId(result, "api").status, "Answering");
  assert.match(byId(result, "api").detail, /12 ms/);
  assert.equal(byId(result, "api").metric, "12 ms");
  assert.equal(byId(result, "database").metric, "12 ms");
  assert.match(byId(result, "api").detail, /\/readyz/);
  assert.equal(byId(result, "reports").metric, "2026-12-06 11:57 UTC");
  assert.equal(byId(result, "database").status, "Reachable");
  assert.equal(byId(result, "reports").status, "3 minutes ago");
  assert.equal(
    result.answer,
    "The ingestion API and its database are answering. The last report arrived 3 minutes ago.",
  );
});

test("an unreachable API is bad and leaves the database unknown rather than healthy", () => {
  const result = view({ readiness: { state: "unreachable" } });
  assert.equal(byId(result, "api").tone, "bad");
  assert.equal(byId(result, "database").tone, "unknown");
  assert.equal(byId(result, "database").metric, null);
  assert.match(byId(result, "database").detail, /could not be checked/);
  assert.match(result.answer, /not answering normally/);
});

test("a 503 from readyz is the database being not reachable while the API still answers", () => {
  const result = view({ readiness: { state: "unavailable", elapsedMs: 8 } });
  assert.equal(byId(result, "api").tone, "ok");
  assert.match(byId(result, "api").detail, /not ready/);
  assert.equal(byId(result, "database").tone, "bad");
  assert.equal(byId(result, "database").status, "Not reachable");
  assert.equal(
    result.answer,
    "The ingestion API is answering but cannot reach its database.",
  );
});

test("an unexpected readyz answer is unknown, with the status named", () => {
  const result = view({
    readiness: { state: "unexpected", elapsedMs: 8, httpStatus: 500 },
  });
  assert.equal(byId(result, "database").tone, "unknown");
  assert.match(byId(result, "database").detail, /HTTP 500/);
});

test("a 404 from the platform is an API answering with an error and leaves the database unknown", () => {
  const result = view({
    readiness: { state: "unexpected", elapsedMs: 5, httpStatus: 404 },
  });
  assert.equal(byId(result, "api").tone, "bad");
  assert.equal(byId(result, "api").status, "Answering with an error");
  assert.match(byId(result, "api").detail, /HTTP 404/);
  assert.equal(byId(result, "database").tone, "unknown");
  assert.match(result.answer, /not answering normally/);
});

test("no report in the window is none yet, and an unreadable load is unknown, never none", () => {
  const none = view({ load: load(null) });
  assert.equal(byId(none, "reports").status, "None yet");
  assert.match(none.answer, /No report has arrived yet/);
  const unread = view({
    load: { status: "unavailable", message: "Server load could not be read." },
  });
  assert.equal(byId(unread, "reports").tone, "unknown");
  assert.match(byId(unread, "reports").detail, /is not known/);
  assert.match(unread.answer, /could not be read/);
});

test("off Google Cloud the two resources are listed as not connected and carry no figures", () => {
  const result = view();
  assert.equal(result.cloud.state, "not-on-google-cloud");
  assert.deepEqual(
    result.cloud.cards.map((item) => item.name),
    ["Cloud Run services", "Cloud SQL database"],
  );
  for (const item of result.cloud.cards) {
    assert.equal(item.status, "Not connected: not running on Google Cloud");
    assert.deepEqual(item.figures, []);
    assert.doesNotMatch(item.detail, /\d+\s?%/);
  }
});
