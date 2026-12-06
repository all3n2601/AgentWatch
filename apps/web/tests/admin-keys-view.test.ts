import assert from "node:assert/strict";
import test from "node:test";
import type { AdminKeyRow, AdminKeysData } from "../lib/admin-keys-data";
import {
  KEYS_PAGE_SIZE,
  STALE_AFTER_DAYS,
  adminKeysView,
  filterKeyRows,
  sortKeyRows,
  pageOfKeys,
  type AdminKeyView,
  DEFAULT_KEY_FILTERS,
} from "../lib/admin-keys-view";

const AS_OF = "2026-12-05T12:00:00Z";
const DAY_MS = 86_400_000;
const daysBefore = (days: number, extraMs = 0) =>
  new Date(Date.parse(AS_OF) - days * DAY_MS - extraMs).toISOString();

let counter = 0;
function row(overrides: Partial<AdminKeyRow> = {}): AdminKeyRow {
  counter += 1;
  return {
    keyId: `key-${counter}`,
    name: `key ${counter}`,
    visiblePrefix: `aw_live_TEST_${counter}`,
    enterpriseId: "ent-a",
    enterpriseName: "Acme",
    createdBy: null,
    createdByEmail: null,
    createdAt: "2026-11-01T09:00:00Z",
    lastUsedAt: daysBefore(1),
    revokedAt: null,
    ...overrides,
  };
}
const data = (
  keys: AdminKeyRow[],
  overrides: Partial<AdminKeysData> = {},
): AdminKeysData => ({
  keys,
  unreadable: [],
  creatorsResolved: true,
  ...overrides,
});

test("a key used exactly 30 days ago is stale and one used just under 30 days ago is not", () => {
  const view = adminKeysView(
    data([
      row({ name: "boundary", lastUsedAt: daysBefore(STALE_AFTER_DAYS) }),
      row({
        name: "just-inside",
        lastUsedAt: daysBefore(STALE_AFTER_DAYS, -1_000),
      }),
      row({ name: "older", lastUsedAt: daysBefore(90) }),
    ]),
    AS_OF,
  );
  const byName = new Map(view.rows.map((r) => [r.name, r]));
  assert.equal(byName.get("boundary")?.stale, true);
  assert.equal(byName.get("boundary")?.idle, true);
  assert.equal(byName.get("just-inside")?.stale, false);
  assert.equal(byName.get("older")?.idle, true);
  assert.equal(view.totals.idle, 2);
});

test("a never-used active key is stale but is not counted as idle", () => {
  const view = adminKeysView(data([row({ lastUsedAt: null })]), AS_OF);
  const [only] = view.rows;
  assert.equal(only.neverUsed, true);
  assert.equal(only.idle, false);
  assert.equal(only.stale, true);
  assert.equal(only.lastUsedAgo, null);
  assert.deepEqual(view.totals, {
    active: 1,
    neverUsed: 1,
    idle: 0,
    stale: 1,
    revoked: 0,
  });
});

test("a revoked key is only revoked: never flagged stale or never used", () => {
  const view = adminKeysView(
    data([
      row({ lastUsedAt: null, revokedAt: daysBefore(2) }),
      row({ lastUsedAt: daysBefore(60), revokedAt: daysBefore(2) }),
    ]),
    AS_OF,
  );
  assert.ok(view.rows.every((r) => r.revoked && !r.stale && !r.neverUsed));
  assert.deepEqual(view.totals, {
    active: 0,
    neverUsed: 0,
    idle: 0,
    stale: 0,
    revoked: 2,
  });
});

test("a last-used time in the future is not idle and reads as just now", () => {
  const [only] = adminKeysView(
    data([row({ lastUsedAt: "2026-12-06T00:00:00Z" })]),
    AS_OF,
  ).rows;
  assert.equal(only.idle, false);
  assert.equal(only.lastUsedAgo, "under a minute ago");
});

test("relative last-used time is written in words", () => {
  const [only] = adminKeysView(
    data([row({ lastUsedAt: daysBefore(3) })]),
    AS_OF,
  ).rows;
  assert.equal(only.lastUsedAgo, "3 days ago");
});

test("rows sort by enterprise name then newest first", () => {
  const view = adminKeysView(
    data([
      row({
        name: "b-old",
        enterpriseId: "b",
        enterpriseName: "Birch",
        createdAt: "2026-10-01T00:00:00Z",
      }),
      row({ name: "a-old", createdAt: "2026-10-01T00:00:00Z" }),
      row({
        name: "b-new",
        enterpriseId: "b",
        enterpriseName: "Birch",
        createdAt: "2026-11-20T00:00:00Z",
      }),
      row({ name: "a-new", createdAt: "2026-11-20T00:00:00Z" }),
    ]),
    AS_OF,
  );
  assert.deepEqual(
    view.rows.map((r) => r.name),
    ["a-new", "a-old", "b-new", "b-old"],
  );
  assert.deepEqual(
    view.enterprises.map((e) => e.name),
    ["Acme", "Birch"],
  );
});

test("the creator is the email, 'Not recorded' without a creator, or 'Unknown' when unresolved", () => {
  const view = adminKeysView(
    data([
      row({ name: "known", createdBy: "u1", createdByEmail: "ada@acme.test" }),
      row({ name: "none", createdBy: null }),
      row({ name: "gone", createdBy: "u9" }),
    ]),
    AS_OF,
  );
  const label = (name: string) =>
    view.rows.find((r) => r.name === name)?.creatorLabel;
  assert.equal(label("known"), "ada@acme.test");
  assert.equal(label("none"), "Not recorded");
  assert.equal(label("gone"), "Unknown");
});

test("unreadable enterprises are carried through, sorted, and never turned into totals", () => {
  const view = adminKeysView(
    data([row()], {
      unreadable: [
        { enterpriseId: "z", name: "Zed" },
        { enterpriseId: "c", name: "Cedar" },
      ],
      creatorsResolved: false,
    }),
    AS_OF,
  );
  assert.deepEqual(
    view.unreadable.map((e) => e.name),
    ["Cedar", "Zed"],
  );
  assert.equal(view.creatorsResolved, false);
  assert.equal(view.totals.active, 1);
});

test("an empty key list has zero totals and no enterprise options", () => {
  const view = adminKeysView(data([]), AS_OF);
  assert.deepEqual(view.rows, []);
  assert.deepEqual(view.enterprises, []);
  assert.equal(view.totals.active, 0);
});

function sample(): AdminKeyView[] {
  return adminKeysView(
    data([
      row({ name: "ci-pipeline", visiblePrefix: "aw_live_AAAA" }),
      row({
        name: "batch",
        visiblePrefix: "aw_live_BBBB",
        enterpriseId: "b",
        enterpriseName: "Birch",
        lastUsedAt: null,
      }),
      row({
        name: "old",
        visiblePrefix: "aw_live_CCCC",
        revokedAt: daysBefore(1),
      }),
    ]),
    AS_OF,
  ).rows;
}

test("search matches key name or visible prefix, ignoring case and padding", () => {
  const rows = sample();
  const names = (query: string) =>
    filterKeyRows(rows, { ...DEFAULT_KEY_FILTERS, query }).map((r) => r.name);
  assert.deepEqual(names("  CI-pipe "), ["ci-pipeline"]);
  assert.deepEqual(names("aw_live_bbbb"), ["batch"]);
  assert.deepEqual(names("zzz"), []);
  assert.equal(names("").length, 3);
});

test("the enterprise and status filters combine with the search", () => {
  const rows = sample();
  const names = (filters: Partial<typeof DEFAULT_KEY_FILTERS>) =>
    filterKeyRows(rows, { ...DEFAULT_KEY_FILTERS, ...filters }).map(
      (r) => r.name,
    );
  assert.deepEqual(names({ status: "revoked" }), ["old"]);
  assert.deepEqual(names({ status: "active" }).sort(), [
    "batch",
    "ci-pipeline",
  ]);
  assert.deepEqual(names({ status: "stale" }), ["batch"]);
  assert.deepEqual(names({ enterpriseId: "b" }), ["batch"]);
  assert.deepEqual(names({ enterpriseId: "b", status: "revoked" }), []);
});

test("pages hold 25 rows, clamp an out-of-range page, and report the positions shown", () => {
  const rows = adminKeysView(
    data(Array.from({ length: 60 }, () => row())),
    AS_OF,
  ).rows;
  const first = pageOfKeys(rows, 0);
  assert.equal(first.rows.length, KEYS_PAGE_SIZE);
  assert.equal(first.pageCount, 3);
  assert.deepEqual([first.from, first.to], [1, 25]);
  const last = pageOfKeys(rows, 99);
  assert.equal(last.page, 2);
  assert.equal(last.rows.length, 10);
  assert.deepEqual([last.from, last.to], [51, 60]);
  const none = pageOfKeys([], 3);
  assert.deepEqual(
    [none.page, none.pageCount, none.from, none.to],
    [0, 1, 0, 0],
  );
});

test("sortKeyRows orders by newest, name or last used, with a never-used key last", () => {
  const view = adminKeysView(
    data([
      row({
        name: "b",
        createdAt: "2026-11-02T00:00:00Z",
        lastUsedAt: daysBefore(5),
      }),
      row({ name: "a", createdAt: "2026-11-03T00:00:00Z", lastUsedAt: null }),
      row({
        name: "c",
        createdAt: "2026-11-01T00:00:00Z",
        lastUsedAt: daysBefore(1),
      }),
    ]),
    AS_OF,
  );
  const order = (sort: Parameters<typeof sortKeyRows>[1]) =>
    sortKeyRows(view.rows, sort).map((key) => key.name);
  assert.deepEqual(order("newest"), ["a", "b", "c"]);
  assert.deepEqual(order("name"), ["a", "b", "c"]);
  assert.deepEqual(order("last_used"), ["c", "b", "a"]);
  assert.deepEqual(
    order("enterprise"),
    view.rows.map((key) => key.name),
  );
});
