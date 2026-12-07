import assert from "node:assert/strict";
import test from "node:test";
import {
  scriptedCustomerHealth,
  scriptedServerLoad,
} from "../e2e/fixtures/admin-analysis";
import {
  AUDIT_PAGE_LIMIT,
  RECENT_RUN_LIMIT,
  formatAuditDetail,
  loadAuditPageWith,
  loadCustomerHealthWith,
  loadEnterpriseKeysWith,
  loadEnterpriseListWith,
  loadEnterpriseRunsWith,
  loadEnterpriseUsersWith,
  loadEnterpriseWith,
  loadServerLoadWith,
  parseAuditCursor,
} from "../lib/admin-data";
import type { LiveApi } from "../lib/live-api";
import { revokeKeysChoice } from "../lib/revoke-keys-choice";

const ENTERPRISE_ID = "44444444-4444-4444-8444-444444444444";
const OTHER_ID = "55555555-5555-4555-8555-555555555555";
const USER_ID = "11111111-1111-4111-8111-111111111111";

const summary = (id: string, name: string, overrides = {}) => ({
  enterprise_id: id,
  name,
  slug: name.toLowerCase(),
  status: "active" as const,
  created_at: "2026-12-01T09:30:00Z",
  run_count: 0,
  last_run_at: null,
  user_count: 0,
  active_key_count: 0,
  declared_gpu_count: null,
  declared_node_count: null,
  ...overrides,
});
const unavailable = {
  ok: false as const,
  kind: "unavailable" as const,
  message: "The identity API responded with HTTP 503.",
};

test("the enterprise list keeps zero counts and a missing last-run time distinct", async () => {
  const result = await loadEnterpriseListWith({
    listEnterprises: async () => ({
      ok: true,
      data: {
        enterprises: [
          summary(OTHER_ID, "beta", {
            run_count: 3,
            last_run_at: "2026-12-02T08:00:00Z",
          }),
          summary(ENTERPRISE_ID, "Alpha"),
        ],
      },
    }),
  });
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.deepEqual(
    result.data.map((row) => row.name),
    ["Alpha", "beta"],
  );
  assert.equal(result.data[0].runCount, 0);
  assert.equal(result.data[0].lastRunAt, null);
  assert.equal(result.data[1].lastRunAt, "2026-12-02T08:00:00Z");
});

test("an empty enterprise list is ok and an unreachable one is unavailable, not empty", async () => {
  const empty = await loadEnterpriseListWith({
    listEnterprises: async () => ({ ok: true, data: { enterprises: [] } }),
  });
  assert.deepEqual(empty, { status: "ok", data: [] });
  const down = await loadEnterpriseListWith({
    listEnterprises: async () => unavailable,
  });
  assert.equal(down.status, "unavailable");
  if (down.status === "unavailable")
    assert.match(down.message, /could not be loaded/i);
});

test("one enterprise is found in the list, or reported missing, or unavailable", async () => {
  const identity = {
    listEnterprises: async () => ({
      ok: true as const,
      data: { enterprises: [summary(ENTERPRISE_ID, "Alpha")] },
    }),
  };
  const found = await loadEnterpriseWith(identity, ENTERPRISE_ID.toUpperCase());
  assert.equal(found.status, "ok");
  assert.deepEqual(await loadEnterpriseWith(identity, OTHER_ID), {
    status: "not_found",
  });
  const down = await loadEnterpriseWith(
    { listEnterprises: async () => unavailable },
    ENTERPRISE_ID,
  );
  assert.equal(down.status, "unavailable");
});

const OTHER_USER_ID = "33333333-3333-4333-8333-333333333333";
const adminUser = (email: string, userId = USER_ID) => ({
  user_id: userId,
  email,
  role: "enterprise_member" as const,
  status: "active" as const,
  enterprise_id: ENTERPRISE_ID,
  created_at: "2026-12-01T09:30:00Z",
});
const enterpriseKey = (createdBy: string | null, revokedAt: string | null) => ({
  key_id: "22222222-2222-4222-8222-222222222222",
  enterprise_id: ENTERPRISE_ID,
  name: "ci",
  visible_prefix: "awk_live_0123",
  created_by: createdBy,
  created_at: "2026-12-01T09:30:00Z",
  last_used_at: null,
  revoked_at: revokedAt,
});
const noKeys = async () => ({ ok: true as const, data: { keys: [] } });

test("users are requested for this enterprise only and sorted by email", async () => {
  const requested: (string | undefined)[] = [];
  const keysRequested: string[] = [];
  const result = await loadEnterpriseUsersWith(
    {
      listUsers: async (id?: string) => {
        requested.push(id);
        return {
          ok: true,
          data: { users: [adminUser("b@x.test"), adminUser("a@x.test")] },
        };
      },
      listEnterpriseKeys: async (id: string) => {
        keysRequested.push(id);
        return { ok: true, data: { keys: [] } };
      },
    },
    ENTERPRISE_ID,
  );
  assert.deepEqual(requested, [ENTERPRISE_ID]);
  assert.deepEqual(keysRequested, [ENTERPRISE_ID]);
  assert.equal(result.status, "ok");
  if (result.status === "ok")
    assert.deepEqual(
      result.data.map((row) => row.email),
      ["a@x.test", "b@x.test"],
    );
  const empty = await loadEnterpriseUsersWith(
    {
      listUsers: async () => ({ ok: true, data: { users: [] } }),
      listEnterpriseKeys: noKeys,
    },
    ENTERPRISE_ID,
  );
  assert.deepEqual(empty, { status: "ok", data: [] });
  const down = await loadEnterpriseUsersWith(
    { listUsers: async () => unavailable, listEnterpriseKeys: noKeys },
    ENTERPRISE_ID,
  );
  assert.equal(down.status, "unavailable");
});

test("each user carries the active keys they created, and an unread key list is unknown, not zero", async () => {
  const listUsers = async () => ({
    ok: true as const,
    data: {
      users: [adminUser("a@x.test"), adminUser("b@x.test", OTHER_USER_ID)],
    },
  });
  const counted = await loadEnterpriseUsersWith(
    {
      listUsers,
      listEnterpriseKeys: async () => ({
        ok: true,
        data: {
          keys: [
            enterpriseKey(USER_ID, null),
            enterpriseKey(USER_ID, null),
            enterpriseKey(USER_ID, null),
            // Revoked keys and keys without a recorded creator are not revoked again.
            enterpriseKey(USER_ID, "2026-12-02T00:00:00Z"),
            enterpriseKey(null, null),
          ],
        },
      }),
    },
    ENTERPRISE_ID,
  );
  assert.equal(counted.status, "ok");
  if (counted.status === "ok")
    assert.deepEqual(
      counted.data.map((row) => [row.email, row.activeKeysCreated]),
      [
        ["a@x.test", 3],
        ["b@x.test", 0],
      ],
    );

  // The users still load when the key list cannot be read; their counts are unknown.
  const unread = await loadEnterpriseUsersWith(
    { listUsers, listEnterpriseKeys: async () => unavailable },
    ENTERPRISE_ID,
  );
  assert.equal(unread.status, "ok");
  if (unread.status === "ok")
    assert.deepEqual(
      unread.data.map((row) => row.activeKeysCreated),
      [null, null],
    );
});

test("the deactivate dialog names how many keys it would revoke, and offers nothing to revoke at zero", () => {
  assert.deepEqual(revokeKeysChoice(3), {
    offered: true,
    label: "Also revoke the 3 SDK keys they created",
  });
  assert.deepEqual(revokeKeysChoice(1), {
    offered: true,
    label: "Also revoke the 1 SDK key they created",
  });
  assert.deepEqual(revokeKeysChoice(1200), {
    offered: true,
    label: "Also revoke the 1,200 SDK keys they created",
  });
  assert.deepEqual(revokeKeysChoice(0), {
    offered: false,
    text: "They have created no active SDK keys, so no key is revoked.",
  });
  // An unknown count is never shown as zero.
  const unknown = revokeKeysChoice(null);
  assert.equal(unknown.offered, true);
  if (unknown.offered) {
    assert.match(unknown.label, /could not be read/);
    assert.doesNotMatch(unknown.label, /\d/);
  }
});

test("keys carry the prefix only, active first, and never a secret", async () => {
  const key = (name: string, revokedAt: string | null) => ({
    key_id: "22222222-2222-4222-8222-222222222222",
    enterprise_id: ENTERPRISE_ID,
    name,
    visible_prefix: "awk_live_0123",
    created_by: USER_ID,
    created_at: "2026-12-01T09:30:00Z",
    last_used_at: null,
    revoked_at: revokedAt,
  });
  const result = await loadEnterpriseKeysWith(
    {
      listEnterpriseKeys: async () => ({
        ok: true,
        data: { keys: [key("old", "2026-12-02T00:00:00Z"), key("new", null)] },
      }),
    },
    ENTERPRISE_ID,
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.deepEqual(
    result.data.map((row) => row.name),
    ["new", "old"],
  );
  assert.equal(JSON.stringify(result.data).includes(USER_ID), false);
  const gone = await loadEnterpriseKeysWith(
    {
      listEnterpriseKeys: async () => ({
        ok: false,
        kind: "not_found",
        message: "Not found.",
      }),
    },
    ENTERPRISE_ID,
  );
  assert.equal(gone.status, "unavailable");
});

function runSummary(index: number) {
  return {
    run_id: `00000000-0000-4000-8000-${String(index).padStart(12, "0")}`,
    registration: { task_id: `task-${index}` },
    state: "completed",
    created_at: "2026-12-02T08:00:00Z",
    updated_at: "2026-12-02T08:05:00Z",
  };
}
const livePage = (count: number, nextCursor: number | null) =>
  ({
    runPage: async () => ({
      ok: true,
      data: {
        runs: Array.from({ length: count }, (_, index) =>
          runSummary(index + 1),
        ),
        next_cursor: nextCursor,
      },
    }),
  }) as unknown as Pick<LiveApi, "runPage">;

test("recent runs: zero runs is a measured empty list, a failure is unavailable", async () => {
  const none = await loadEnterpriseRunsWith(livePage(0, null));
  assert.deepEqual(none, { status: "ok", data: { runs: [], hasMore: false } });
  const down = await loadEnterpriseRunsWith({
    runPage: async () => ({
      ok: false,
      kind: "unavailable",
      message: "The live API could not be reached.",
    }),
  });
  assert.equal(down.status, "unavailable");
  if (down.status === "unavailable")
    assert.match(down.message, /could not be read/i);
});

test("recent runs are capped and say when more exist", async () => {
  const capped = await loadEnterpriseRunsWith(
    livePage(RECENT_RUN_LIMIT + 5, null),
  );
  assert.equal(capped.status, "ok");
  if (capped.status !== "ok") return;
  assert.equal(capped.data.runs.length, RECENT_RUN_LIMIT);
  assert.equal(capped.data.hasMore, true);
  const next = await loadEnterpriseRunsWith(livePage(2, 7));
  if (next.status === "ok") assert.equal(next.data.hasMore, true);
  assert.deepEqual(Object.keys(capped.data.runs[0]).sort(), [
    "createdAt",
    "runId",
    "state",
    "taskId",
    "updatedAt",
  ]);
});

test("the audit cursor is a positive safe integer or it is ignored", () => {
  assert.equal(parseAuditCursor("42"), 42);
  assert.equal(parseAuditCursor(undefined), undefined);
  for (const raw of [
    "0",
    "-1",
    "1.5",
    "1e3",
    "abc",
    "",
    " 5",
    "9007199254740993",
    ["1", "2"],
    "0x10",
  ])
    assert.equal(parseAuditCursor(raw), undefined, String(raw));
});

const event = (id: number, overrides = {}) => ({
  event_id: id,
  at: "2026-12-02T10:00:00Z",
  actor_user_id: USER_ID,
  enterprise_id: ENTERPRISE_ID,
  action: "key.revoked",
  target: "key:abc",
  detail: {},
  ...overrides,
});

test("the audit page asks for before = the previous page's next_cursor", async () => {
  const asked: unknown[] = [];
  const identity = {
    audit: async (query: unknown) => {
      asked.push(query);
      return {
        ok: true as const,
        data: { events: [event(9)], next_cursor: 9 },
      };
    },
    listUsers: async () => ({ ok: true as const, data: { users: [] } }),
  };
  const first = await loadAuditPageWith(identity, undefined);
  assert.equal(first.status, "ok");
  assert.deepEqual(asked[0], { limit: AUDIT_PAGE_LIMIT });
  if (first.status !== "ok") return;
  assert.equal(first.nextCursor, 9);
  assert.equal(first.before, undefined);
  const second = await loadAuditPageWith(identity, String(first.nextCursor));
  assert.deepEqual(asked[1], { before: 9, limit: AUDIT_PAGE_LIMIT });
  assert.equal(second.status === "ok" && second.before, 9);
});

test("a bad cursor falls back to the newest page and says so; the last page has no next cursor", async () => {
  const asked: unknown[] = [];
  const result = await loadAuditPageWith(
    {
      audit: async (query: unknown) => {
        asked.push(query);
        return { ok: true as const, data: { events: [], next_cursor: null } };
      },
      listUsers: async () => ({ ok: true as const, data: { users: [] } }),
    },
    "oops",
  );
  assert.deepEqual(asked, [{ limit: AUDIT_PAGE_LIMIT }]);
  assert.equal(result.status, "ok");
  if (result.status === "ok") {
    assert.equal(result.cursorIgnored, true);
    assert.equal(result.nextCursor, null);
    assert.deepEqual(result.events, []);
  }
});

test("audit actors resolve to an email when the user list is readable, else stay an id", async () => {
  const withUsers = await loadAuditPageWith(
    {
      audit: async () => ({
        ok: true as const,
        data: {
          events: [event(2), event(1, { actor_user_id: null })],
          next_cursor: null,
        },
      }),
      listUsers: async () => ({
        ok: true as const,
        data: {
          users: [
            {
              user_id: USER_ID,
              email: "admin@x.test",
              role: "platform_admin" as const,
              status: "active" as const,
              enterprise_id: null,
              created_at: "2026-12-01T09:30:00Z",
            },
          ],
        },
      }),
    },
    undefined,
  );
  assert.equal(withUsers.status, "ok");
  if (withUsers.status === "ok") {
    assert.deepEqual(withUsers.events[0].actor, {
      userId: USER_ID,
      email: "admin@x.test",
    });
    assert.equal(withUsers.events[1].actor, null);
    assert.equal(withUsers.actorsResolved, true);
  }
  const without = await loadAuditPageWith(
    {
      audit: async () => ({
        ok: true as const,
        data: { events: [event(2)], next_cursor: null },
      }),
      listUsers: async () => unavailable,
    },
    undefined,
  );
  if (without.status === "ok") {
    assert.deepEqual(without.events[0].actor, { userId: USER_ID, email: null });
    assert.equal(without.actorsResolved, false);
  }
  const down = await loadAuditPageWith(
    { audit: async () => unavailable, listUsers: async () => unavailable },
    undefined,
  );
  assert.equal(down.status, "unavailable");
});

test("audit detail is plain text: sorted keys, no markup interpretation, secrets hidden, bounded", () => {
  assert.equal(formatAuditDetail({}), "");
  assert.equal(
    formatAuditDetail({
      role: "enterprise_member",
      count: 3,
      ok: true,
      none: null,
    }),
    "count: 3; none: none; ok: true; role: enterprise_member",
  );
  assert.equal(
    formatAuditDetail({ note: "<img src=x onerror=alert(1)>" }),
    "note: <img src=x onerror=alert(1)>",
  );
  const hidden = formatAuditDetail({
    token: "awk_live_SECRET",
    session_token: "s3",
    password: "p",
    visible_prefix: "awk_live_0123",
    nested: { api_key: "k", ok: 1 },
  });
  assert.equal(hidden.includes("SECRET"), false);
  assert.equal(hidden.includes("s3"), false);
  assert.match(hidden, /token: \[hidden\]/);
  assert.match(hidden, /password: \[hidden\]/);
  assert.match(hidden, /visible_prefix: awk_live_0123/);
  assert.equal(hidden.includes('"k"'), false);
  const long = formatAuditDetail({ blob: "x".repeat(1000) });
  assert.ok(long.length < 400);
  assert.match(long, /…$/);
});

test("only a UUID is an enterprise id", async () => {
  const { isEnterpriseId } = await import("../lib/admin-data");
  assert.equal(isEnterpriseId(ENTERPRISE_ID), true);
  assert.equal(isEnterpriseId(ENTERPRISE_ID.toUpperCase()), true);
  for (const value of [
    "",
    "acme",
    "../admin",
    `${ENTERPRISE_ID}x`,
    "unassigned",
  ])
    assert.equal(isEnterpriseId(value), false, value);
});

test("the admin analyses report an outage as unavailable, never as no companies or reports", async () => {
  const health = await loadCustomerHealthWith({
    customerHealth: async () => unavailable,
  });
  assert.deepEqual(health, {
    status: "unavailable",
    message: "Customer health could not be read. Try again in a moment.",
  });
  const denied = await loadServerLoadWith(
    {
      serverLoad: async () => ({
        ok: false as const,
        kind: "forbidden" as const,
        message: "Forbidden",
      }),
    },
    90,
  );
  assert.deepEqual(denied, {
    status: "unavailable",
    message: "Server load could not be read. This account cannot read it.",
  });
});

test("the admin analyses pass the worker's answer and the requested window through", async () => {
  const asked: number[] = [];
  const payload = scriptedServerLoad(new Date("2026-12-03T12:00:00Z"));
  const load = await loadServerLoadWith(
    {
      serverLoad: async (days) => {
        asked.push(days);
        return { ok: true as const, data: payload };
      },
    },
    90,
  );
  assert.deepEqual(asked, [90]);
  assert.equal(load.status === "ok" && load.data, payload);
  const health = scriptedCustomerHealth(new Date("2026-12-03T12:00:00Z"));
  const loaded = await loadCustomerHealthWith({
    customerHealth: async () => ({ ok: true as const, data: health }),
  });
  assert.equal(loaded.status === "ok" && loaded.data, health);
});
