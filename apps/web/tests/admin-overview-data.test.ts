import assert from "node:assert/strict";
import test from "node:test";
import { scriptedCustomerHealth } from "../e2e/fixtures/admin-analysis";
import { RECENT_AUDIT_LIMIT, loadAdminOverviewWith } from "../lib/admin-data";

const ACTOR_ID = "11111111-1111-4111-8111-111111111111";
const down = {
  ok: false as const,
  kind: "unavailable" as const,
  message: "The identity API responded with HTTP 503.",
};
const event = (id: number, detail: Record<string, unknown> = {}) => ({
  event_id: id,
  at: "2026-12-04T08:00:00Z",
  actor_user_id: ACTOR_ID,
  enterprise_id: null,
  action: "key.revoked",
  target: `key:${id}`,
  detail,
});
const NOW = new Date("2026-12-04T12:00:00Z");
const health = scriptedCustomerHealth(NOW);

const identity = (
  overrides: Partial<Parameters<typeof loadAdminOverviewWith>[0]> = {},
) => ({
  customerHealth: async () => ({ ok: true as const, data: health }),
  audit: async () => ({
    ok: true as const,
    data: { events: [event(3), event(2), event(1)], next_cursor: null },
  }),
  listUsers: async () => ({ ok: true as const, data: { users: [] } }),
  ...overrides,
});

test("both sections load: the health view and the audit rows", async () => {
  const result = await loadAdminOverviewWith(identity());
  assert.equal(result.health.status, "ok");
  if (result.health.status === "ok")
    assert.equal(result.health.data.summary.enterpriseCount, 5);
  assert.equal(result.audit.status, "ok");
  if (result.audit.status === "ok")
    assert.deepEqual(
      result.audit.data.map((row) => row.eventId),
      [3, 2, 1],
    );
});

test("only the newest audit events are kept, in the worker's order", async () => {
  const events = Array.from({ length: 12 }, (_, index) => event(12 - index));
  const result = await loadAdminOverviewWith(
    identity({
      audit: async () => ({
        ok: true as const,
        data: { events, next_cursor: 1 },
      }),
    }),
  );
  assert.equal(result.audit.status, "ok");
  if (result.audit.status === "ok") {
    assert.equal(result.audit.data.length, RECENT_AUDIT_LIMIT);
    assert.deepEqual(
      result.audit.data.map((row) => row.eventId),
      [12, 11, 10, 9, 8],
    );
  }
});

test("audit detail is redacted as the Audit log does", async () => {
  const result = await loadAdminOverviewWith(
    identity({
      audit: async () => ({
        ok: true as const,
        data: {
          events: [event(1, { token: "awk_live_secret", name: "ci" })],
          next_cursor: null,
        },
      }),
    }),
  );
  assert.equal(result.audit.status, "ok");
  if (result.audit.status === "ok")
    assert.equal(result.audit.data[0].detail, "name: ci; token: [hidden]");
});

test("an audit outage leaves the health section loaded and audit unavailable, not empty", async () => {
  const result = await loadAdminOverviewWith(
    identity({ audit: async () => down }),
  );
  assert.equal(result.health.status, "ok");
  assert.equal(result.audit.status, "unavailable");
  if (result.audit.status === "unavailable")
    assert.match(result.audit.message, /audit log could not be loaded/i);
  assert.equal("data" in result.audit, false);
});

test("a health outage leaves the audit section loaded and health unavailable, not zeros", async () => {
  const result = await loadAdminOverviewWith(
    identity({ customerHealth: async () => down }),
  );
  assert.equal(result.audit.status, "ok");
  assert.equal(result.health.status, "unavailable");
  if (result.health.status === "unavailable")
    assert.match(result.health.message, /customer health could not be read/i);
  assert.equal("data" in result.health, false);
});

test("both sections can be unavailable at once", async () => {
  const result = await loadAdminOverviewWith(
    identity({ customerHealth: async () => down, audit: async () => down }),
  );
  assert.equal(result.health.status, "unavailable");
  assert.equal(result.audit.status, "unavailable");
});

test("an empty audit log is ok with no rows", async () => {
  const result = await loadAdminOverviewWith(
    identity({
      audit: async () => ({
        ok: true as const,
        data: { events: [], next_cursor: null },
      }),
    }),
  );
  assert.deepEqual(result.audit, { status: "ok", data: [] });
});

test("the two reads start together, so one slow section does not delay the other's start", async () => {
  const started: string[] = [];
  let releaseHealth: () => void = () => undefined;
  const healthGate = new Promise<void>((resolve) => {
    releaseHealth = resolve;
  });
  const pending = loadAdminOverviewWith(
    identity({
      customerHealth: async () => {
        started.push("health");
        await healthGate;
        return { ok: true as const, data: health };
      },
      audit: async () => {
        started.push("audit");
        return { ok: true as const, data: { events: [], next_cursor: null } };
      },
    }),
  );
  await Promise.resolve();
  assert.deepEqual(started.sort(), ["audit", "health"]);
  releaseHealth();
  await pending;
});
