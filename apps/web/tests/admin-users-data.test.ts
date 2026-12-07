import assert from "node:assert/strict";
import test from "node:test";
import { loadAdminUsersWith } from "../lib/admin-users-data";
import type { AdminUser } from "../lib/identity-api";

const ACME = "00000000-0000-4000-8000-000200000001";
const user = (n: number, overrides: Partial<AdminUser> = {}): AdminUser => ({
  user_id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
  email: `user${n}@example.test`,
  role: "enterprise_member",
  status: "active",
  enterprise_id: ACME,
  created_at: "2026-12-01T09:00:00Z",
  ...overrides,
});
const down = {
  ok: false as const,
  kind: "unavailable" as const,
  message: "The identity API responded with HTTP 503.",
};
const enterprise = {
  enterprise_id: ACME,
  name: "Acme Research",
  slug: "acme-research",
  status: "active" as const,
  created_at: "2026-11-01T09:00:00Z",
  run_count: 0,
  last_run_at: null,
  user_count: 1,
  active_key_count: 0,
  declared_gpu_count: null,
  declared_node_count: null,
};

const client = (
  overrides: Partial<Parameters<typeof loadAdminUsersWith>[0]> = {},
) => ({
  listUsers: async () => ({
    ok: true as const,
    data: { users: [user(1), user(2)] },
  }),
  listEnterprises: async () => ({
    ok: true as const,
    data: { enterprises: [enterprise] },
  }),
  ...overrides,
});

test("users and enterprise names load together", async () => {
  const result = await loadAdminUsersWith(client());
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.equal(result.data.users.length, 2);
  assert.deepEqual(result.data.enterprises, [
    { enterpriseId: ACME, name: "Acme Research" },
  ]);
  assert.equal(result.data.namesMessage, null);
});

test("users are read for every enterprise, not one", async () => {
  const calls: unknown[][] = [];
  await loadAdminUsersWith(
    client({
      listUsers: async (...args: unknown[]) => {
        calls.push(args);
        return { ok: true as const, data: { users: [] } };
      },
    }),
  );
  assert.deepEqual(calls, [[]]);
});

test("both reads start before either finishes", async () => {
  const started: string[] = [];
  const result = await loadAdminUsersWith({
    listUsers: async () => {
      started.push("users");
      await Promise.resolve();
      return { ok: true as const, data: { users: [] } };
    },
    listEnterprises: async () => {
      started.push("enterprises");
      return { ok: true as const, data: { enterprises: [] } };
    },
  });
  assert.equal(result.status, "ok");
  assert.deepEqual(started, ["users", "enterprises"]);
});

test("a failed users read is unavailable, never an empty list", async () => {
  const result = await loadAdminUsersWith(
    client({ listUsers: async () => down }),
  );
  assert.equal(result.status, "unavailable");
  if (result.status === "unavailable")
    assert.match(result.message, /Users could not be read\. Try again/);
});

test("an expired session says so", async () => {
  const result = await loadAdminUsersWith(
    client({
      listUsers: async () => ({
        ok: false as const,
        kind: "unauthenticated" as const,
        message: "Not authenticated",
      }),
    }),
  );
  assert.equal(result.status, "unavailable");
  if (result.status === "unavailable")
    assert.match(result.message, /Sign in again/);
});

test("failed enterprise names still list the users and say the names are missing", async () => {
  const result = await loadAdminUsersWith(
    client({ listEnterprises: async () => down }),
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.equal(result.data.users.length, 2);
  assert.equal(result.data.enterprises, null);
  assert.match(
    result.data.namesMessage ?? "",
    /Enterprise names could not be read/,
  );
});

test("no users is an ok, empty result", async () => {
  const result = await loadAdminUsersWith(
    client({
      listUsers: async () => ({ ok: true as const, data: { users: [] } }),
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status === "ok") assert.deepEqual(result.data.users, []);
});

test("a platform admin keeps a null enterprise", async () => {
  const result = await loadAdminUsersWith(
    client({
      listUsers: async () => ({
        ok: true as const,
        data: {
          users: [user(9, { role: "platform_admin", enterprise_id: null })],
        },
      }),
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status === "ok")
    assert.equal(result.data.users[0]?.enterprise_id, null);
});
