import assert from "node:assert/strict";
import test from "node:test";
import {
  KEY_READ_CONCURRENCY,
  loadAdminKeysWith,
  mapWithConcurrency,
} from "../lib/admin-keys-data";
import type { IdentityApi, KeyOut } from "../lib/identity-api";

const id = (n: number) =>
  `${String(n).padStart(8, "0")}-0000-4000-8000-000000000000`;
const down = {
  ok: false as const,
  kind: "unavailable" as const,
  message: "The identity API responded with HTTP 503.",
};

const enterprise = (n: number, name: string) => ({
  enterprise_id: id(n),
  name,
  slug: name.toLowerCase(),
  status: "active" as const,
  created_at: "2026-11-01T09:00:00Z",
  run_count: 0,
  last_run_at: null,
  user_count: 0,
  active_key_count: 0,
  declared_gpu_count: null,
  declared_node_count: null,
});
const key = (
  n: number,
  enterpriseId: string,
  overrides: Partial<KeyOut> = {},
) => ({
  key_id: id(1000 + n),
  enterprise_id: enterpriseId,
  name: `key-${n}`,
  visible_prefix: `aw_live_TEST_${n}`,
  created_by: null,
  created_at: "2026-11-02T09:00:00Z",
  last_used_at: null,
  revoked_at: null,
  ...overrides,
});
const user = (n: number, email: string) => ({
  user_id: id(2000 + n),
  email,
  role: "enterprise_member" as const,
  status: "active" as const,
  enterprise_id: id(1),
  created_at: "2026-11-01T09:00:00Z",
});

type Identity = Pick<
  IdentityApi,
  "listEnterprises" | "listEnterpriseKeys" | "listUsers"
>;
const identity = (overrides: Partial<Identity> = {}): Identity => ({
  listEnterprises: async () => ({
    ok: true,
    data: { enterprises: [enterprise(1, "Acme"), enterprise(2, "Birch")] },
  }),
  listEnterpriseKeys: async (enterpriseId: string) => ({
    ok: true,
    data: {
      keys:
        enterpriseId === id(1)
          ? [key(1, id(1), { created_by: id(2001) })]
          : [key(2, id(2))],
    },
  }),
  listUsers: async () => ({
    ok: true,
    data: { users: [user(1, "ada@acme.test")] },
  }),
  ...overrides,
});

test("keys from every enterprise are listed with their enterprise and creator email", async () => {
  const result = await loadAdminKeysWith(identity());
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.deepEqual(result.data.unreadable, []);
  assert.equal(result.data.creatorsResolved, true);
  const rows = result.data.keys;
  assert.deepEqual(
    rows.map((row) => [row.enterpriseName, row.createdByEmail]),
    [
      ["Acme", "ada@acme.test"],
      ["Birch", null],
    ],
  );
  assert.equal(rows[0].visiblePrefix, "aw_live_TEST_1");
});

test("no row carries a secret or hash field", async () => {
  const result = await loadAdminKeysWith(identity());
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  for (const row of result.data.keys)
    assert.ok(
      Object.keys(row).every((field) => !/token|secret|hash/i.test(field)),
    );
});

test("an unreachable enterprise list makes the page unavailable, not empty", async () => {
  const result = await loadAdminKeysWith(
    identity({ listEnterprises: async () => down }),
  );
  assert.equal(result.status, "unavailable");
  if (result.status === "unavailable")
    assert.match(result.message, /could not be read/);
});

test("an expired session and a forbidden account are reported in words", async () => {
  const expired = await loadAdminKeysWith(
    identity({
      listEnterprises: async () => ({
        ok: false,
        kind: "unauthenticated",
        message: "no session",
      }),
    }),
  );
  assert.equal(expired.status, "unavailable");
  if (expired.status === "unavailable")
    assert.match(expired.message, /Sign in again/);
  const forbidden = await loadAdminKeysWith(
    identity({
      listEnterprises: async () => ({
        ok: false,
        kind: "forbidden",
        message: "not an admin",
      }),
    }),
  );
  assert.equal(forbidden.status, "unavailable");
  if (forbidden.status === "unavailable")
    assert.match(forbidden.message, /cannot read/);
});

test("an enterprise whose keys cannot be read is listed and its keys stay out", async () => {
  const result = await loadAdminKeysWith(
    identity({
      listEnterpriseKeys: async (enterpriseId: string) =>
        enterpriseId === id(2)
          ? down
          : { ok: true, data: { keys: [key(1, id(1))] } },
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.deepEqual(result.data.unreadable, [
    { enterpriseId: id(2), name: "Birch" },
  ]);
  assert.deepEqual(
    result.data.keys.map((row) => row.enterpriseName),
    ["Acme"],
  );
});

test("an enterprise with no keys is read fine and is not listed as unreadable", async () => {
  const result = await loadAdminKeysWith(
    identity({
      listEnterpriseKeys: async () => ({ ok: true, data: { keys: [] } }),
    }),
  );
  assert.deepEqual(result, {
    status: "ok",
    data: { keys: [], unreadable: [], creatorsResolved: true },
  });
});

test("when the users cannot be read every creator is unknown and the page says so", async () => {
  const result = await loadAdminKeysWith(
    identity({ listUsers: async () => down }),
  );
  assert.equal(result.status, "ok");
  if (result.status !== "ok") return;
  assert.equal(result.data.creatorsResolved, false);
  assert.equal(result.data.keys.length, 2);
  assert.ok(result.data.keys.every((row) => row.createdByEmail === null));
  assert.equal(result.data.keys[0].createdBy, id(2001));
});

test("a creator missing from the users list has an id but no email", async () => {
  const result = await loadAdminKeysWith(
    identity({
      listUsers: async () => ({ ok: true, data: { users: [] } }),
    }),
  );
  assert.equal(result.status, "ok");
  if (result.status === "ok") {
    assert.equal(result.data.creatorsResolved, true);
    assert.equal(result.data.keys[0].createdByEmail, null);
  }
});

test("key reads never run more than the bound at once, and every enterprise is read once", async () => {
  const enterprises = Array.from({ length: 20 }, (_, index) =>
    enterprise(index + 1, `Company ${index + 1}`),
  );
  let inFlight = 0;
  let peak = 0;
  const reads: string[] = [];
  const result = await loadAdminKeysWith(
    identity({
      listEnterprises: async () => ({ ok: true, data: { enterprises } }),
      listEnterpriseKeys: async (enterpriseId: string) => {
        inFlight += 1;
        peak = Math.max(peak, inFlight);
        reads.push(enterpriseId);
        await new Promise((resolve) => setTimeout(resolve, 1));
        inFlight -= 1;
        return { ok: true, data: { keys: [] } };
      },
    }),
  );
  assert.equal(result.status, "ok");
  assert.equal(peak, KEY_READ_CONCURRENCY);
  assert.deepEqual(
    [...reads].sort(),
    enterprises.map((row) => row.enterprise_id).sort(),
  );
});

test("mapWithConcurrency keeps the input order and tolerates a bound above the item count", async () => {
  const results = await mapWithConcurrency([30, 1, 10], 8, async (delay) => {
    await new Promise((resolve) => setTimeout(resolve, delay));
    return delay * 2;
  });
  assert.deepEqual(results, [60, 2, 20]);
  assert.deepEqual(await mapWithConcurrency([], 6, async () => 1), []);
});
