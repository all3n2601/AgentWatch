import assert from "node:assert/strict";
import test from "node:test";
import type { AdminUsersData } from "../lib/admin-users-data";
import {
  ALL_FILTER,
  DEFAULT_USER_FILTERS,
  PLATFORM_FILTER,
  UNKNOWN_ENTERPRISE,
  USERS_PAGE_SIZE,
  filterUsers,
  filtersActive,
  pageOfUsers,
  sortUsers,
  usersView,
} from "../lib/admin-users-view";
import type { AdminUser } from "../lib/identity-api";
import { routes } from "../lib/routes";

const ACME = "00000000-0000-4000-8000-000200000001";
const BIRCH = "00000000-0000-4000-8000-000200000002";
const GONE = "00000000-0000-4000-8000-000200000003";

const user = (n: number, overrides: Partial<AdminUser> = {}): AdminUser => ({
  user_id: `00000000-0000-4000-8000-${String(n).padStart(12, "0")}`,
  email: `user${n}@example.test`,
  role: "enterprise_member",
  status: "active",
  enterprise_id: ACME,
  created_at: "2026-12-01T09:00:00Z",
  ...overrides,
});
const admin = (n: number, email: string): AdminUser =>
  user(n, { email, role: "platform_admin", enterprise_id: null });

const data = (
  users: AdminUser[],
  enterprises: AdminUsersData["enterprises"] = [
    { enterpriseId: ACME, name: "Acme Research" },
    { enterpriseId: BIRCH, name: "Birch Labs" },
  ],
): AdminUsersData => ({ users, enterprises, namesMessage: null });

test("a row names its enterprise and links to its admin page", () => {
  const { rows } = usersView(data([user(1)]));
  assert.equal(rows[0]?.enterpriseName, "Acme Research");
  assert.equal(rows[0]?.enterpriseHref, routes.adminEnterprise(ACME));
  assert.equal(rows[0]?.roleLabel, "Member");
  assert.equal(rows[0]?.statusLabel, "Active");
});

test("a platform admin is grouped as Platform, has no enterprise page and sorts first", () => {
  const { rows } = usersView(
    data([
      user(1),
      admin(2, "root@example.test"),
      user(3, { enterprise_id: BIRCH }),
    ]),
  );
  assert.deepEqual(
    rows.map((row) => row.enterpriseName),
    ["Platform", "Acme Research", "Birch Labs"],
  );
  assert.equal(rows[0]?.enterpriseId, null);
  assert.equal(rows[0]?.enterpriseHref, null);
  assert.equal(rows[0]?.roleLabel, "Platform admin");
});

test("rows sort by enterprise then email and ties keep a fixed order", () => {
  const input = [
    user(1, { email: "zed@example.test", enterprise_id: BIRCH }),
    user(2, { email: "bob@example.test" }),
    user(3, { email: "Amy@example.test" }),
    user(4, { email: "bob@example.test" }),
    user(5, { email: "amy@example.test", enterprise_id: BIRCH }),
  ];
  const sorted = usersView(data(input)).rows.map((row) => row.userId);
  assert.deepEqual(
    sorted.map((id) => Number(id.slice(-12))),
    [3, 2, 4, 5, 1],
  );
  const reversed = usersView(data([...input].reverse())).rows.map(
    (row) => row.userId,
  );
  assert.deepEqual(reversed, sorted);
});

test("totals count roles and statuses", () => {
  const { totals } = usersView(
    data([
      user(1),
      user(2, { status: "deactivated" }),
      user(3, { status: "deactivated" }),
      admin(4, "root@example.test"),
    ]),
  );
  assert.deepEqual(totals, {
    total: 4,
    active: 2,
    deactivated: 2,
    platformAdmins: 1,
    members: 3,
  });
});

test("no users gives zero totals and no rows", () => {
  const view = usersView(data([]));
  assert.equal(view.rows.length, 0);
  assert.equal(view.totals.total, 0);
  assert.deepEqual(view.enterpriseOptions, []);
});

test("when the names are missing every enterprise reads Unknown but still links", () => {
  const { rows, enterpriseOptions } = usersView(
    data([user(1), user(2, { enterprise_id: BIRCH })], null),
  );
  assert.ok(rows.every((row) => row.enterpriseName === UNKNOWN_ENTERPRISE));
  assert.equal(rows[0]?.enterpriseHref, routes.adminEnterprise(ACME));
  assert.deepEqual(
    enterpriseOptions.map((option) => option.label),
    [
      `${UNKNOWN_ENTERPRISE} ${ACME.slice(0, 8)}`,
      `${UNKNOWN_ENTERPRISE} ${BIRCH.slice(0, 8)}`,
    ],
  );
});

test("an enterprise missing from a successful name list reads Unknown", () => {
  const { rows } = usersView(data([user(1, { enterprise_id: GONE })]));
  assert.equal(rows[0]?.enterpriseName, UNKNOWN_ENTERPRISE);
});

test("the enterprise filter lists only enterprises that have users, Platform included", () => {
  const { enterpriseOptions } = usersView(
    data([user(1), admin(2, "root@example.test")]),
  );
  assert.deepEqual(enterpriseOptions, [
    { value: PLATFORM_FILTER, label: "Platform" },
    { value: ACME, label: "Acme Research" },
  ]);
});

test("search matches part of an email, ignoring case and spaces", () => {
  const { rows } = usersView(
    data([
      user(1, { email: "Ada@Example.test" }),
      user(2, { email: "bob@example.test" }),
    ]),
  );
  const found = filterUsers(rows, {
    ...DEFAULT_USER_FILTERS,
    query: "  ADA@ ",
  });
  assert.deepEqual(
    found.map((row) => row.email),
    ["Ada@Example.test"],
  );
});

test("filters combine and each can select the platform admins", () => {
  const { rows } = usersView(
    data([
      user(1),
      user(2, { status: "deactivated" }),
      user(3, { enterprise_id: BIRCH }),
      admin(4, "root@example.test"),
    ]),
  );
  const only = (filters: Partial<typeof DEFAULT_USER_FILTERS>) =>
    filterUsers(rows, { ...DEFAULT_USER_FILTERS, ...filters }).map((row) =>
      Number(row.userId.slice(-12)),
    );
  assert.deepEqual(only({ enterprise: BIRCH }), [3]);
  assert.deepEqual(only({ enterprise: PLATFORM_FILTER }), [4]);
  assert.deepEqual(only({ role: "platform_admin" }), [4]);
  assert.deepEqual(only({ status: "deactivated" }), [2]);
  assert.deepEqual(only({ enterprise: ACME, status: "active" }), [1]);
  assert.deepEqual(only({ enterprise: BIRCH, status: "deactivated" }), []);
  assert.equal(only({}).length, 4);
});

test("filtersActive tells a default filter set from a narrowed one", () => {
  assert.equal(filtersActive(DEFAULT_USER_FILTERS), false);
  assert.equal(filtersActive({ ...DEFAULT_USER_FILTERS, query: "  " }), false);
  assert.equal(
    filtersActive({ ...DEFAULT_USER_FILTERS, role: "platform_admin" }),
    true,
  );
  assert.equal(ALL_FILTER, "all");
});

test("pages hold 25 rows and the last page holds the remainder", () => {
  const { rows } = usersView(
    data(Array.from({ length: 60 }, (_, index) => user(index + 1))),
  );
  const first = pageOfUsers(rows, 0);
  assert.equal(first.rows.length, USERS_PAGE_SIZE);
  assert.equal(first.pageCount, 3);
  assert.deepEqual([first.first, first.last], [1, 25]);
  const last = pageOfUsers(rows, 2);
  assert.equal(last.rows.length, 10);
  assert.deepEqual([last.first, last.last], [51, 60]);
});

test("a page past the end or before the start is clamped, and an empty list has one empty page", () => {
  const { rows } = usersView(data([user(1), user(2)]));
  assert.equal(pageOfUsers(rows, 9).page, 0);
  assert.equal(pageOfUsers(rows, -3).page, 0);
  const empty = pageOfUsers([], 4);
  assert.deepEqual(
    [empty.rows.length, empty.page, empty.pageCount, empty.first, empty.last],
    [0, 0, 1, 0, 0],
  );
});

test("sortUsers orders by email or by newest and keeps the enterprise order by default", () => {
  const view = usersView(
    data([
      user(1, {
        email: "zed@example.test",
        created_at: "2026-12-01T00:00:00Z",
      }),
      user(2, {
        email: "amy@example.test",
        created_at: "2026-12-03T00:00:00Z",
        enterprise_id: BIRCH,
      }),
      admin(3, "root@example.test"),
    ]),
  );
  const emails = (sort: Parameters<typeof sortUsers>[1]) =>
    sortUsers(view.rows, sort).map((row) => row.email);
  assert.deepEqual(emails("email"), [
    "amy@example.test",
    "root@example.test",
    "zed@example.test",
  ]);
  assert.deepEqual(emails("newest"), [
    "amy@example.test",
    "root@example.test",
    "zed@example.test",
  ]);
  assert.deepEqual(
    emails("enterprise"),
    view.rows.map((row) => row.email),
  );
});
