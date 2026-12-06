import assert from "node:assert/strict";
import test from "node:test";
import type { EnterpriseRow } from "../lib/admin-data";
import {
  DEFAULT_ENTERPRISE_FILTERS,
  enterpriseFiltersActive,
  enterpriseListRows,
  enterpriseListTotals,
  filterEnterprises,
  nameInitials,
} from "../lib/admin-enterprise-list-view";

const AS_OF = "2026-12-06T12:00:00Z";
const DAY_MS = 86_400_000;
const daysBefore = (days: number) =>
  new Date(Date.parse(AS_OF) - days * DAY_MS).toISOString();

let counter = 0;
function row(overrides: Partial<EnterpriseRow> = {}): EnterpriseRow {
  counter += 1;
  return {
    enterpriseId: `ent-${counter}`,
    name: `Enterprise ${counter}`,
    slug: `enterprise-${counter}`,
    status: "active",
    createdAt: daysBefore(40),
    runCount: 10,
    lastRunAt: daysBefore(1),
    userCount: 2,
    activeKeyCount: 1,
    declaredGpuCount: null,
    declaredNodeCount: null,
    ...overrides,
  };
}
const listed = (rows: EnterpriseRow[]) => enterpriseListRows(rows, AS_OF);

test("an enterprise is recording only when its last run is inside seven days", () => {
  const rows = listed([
    row({ name: "Just inside", lastRunAt: daysBefore(6) }),
    row({ name: "Boundary", lastRunAt: daysBefore(7) }),
    row({ name: "Never", lastRunAt: null, runCount: 0 }),
  ]);
  assert.deepEqual(
    rows.map((entry) => entry.recording),
    [true, false, false],
  );
  assert.equal(rows[2].lastRecordedAgo, null);
  assert.equal(rows[0].lastRecordedAgo, "6 days ago");
});

test("totals split recording, quiet and never recorded so they add up", () => {
  const totals = enterpriseListTotals(
    listed([
      row({ lastRunAt: daysBefore(1) }),
      row({ lastRunAt: daysBefore(30) }),
      row({ lastRunAt: null, runCount: 0, activeKeyCount: 0 }),
      row({ status: "suspended", lastRunAt: daysBefore(2) }),
    ]),
  );
  assert.deepEqual(totals, {
    total: 4,
    active: 3,
    suspended: 1,
    recording: 2,
    quiet: 1,
    neverRecorded: 1,
    withoutKeys: 1,
  });
});

test("the search matches the name or the slug and the tab and chips narrow it", () => {
  const rows = listed([
    row({ name: "Acme Research", slug: "acme" }),
    row({ name: "Birch Labs", slug: "birch-labs", status: "suspended" }),
    row({ name: "Cedar", slug: "cedar", lastRunAt: null, activeKeyCount: 0 }),
  ]);
  const names = (filters: Partial<typeof DEFAULT_ENTERPRISE_FILTERS>) =>
    filterEnterprises(rows, { ...DEFAULT_ENTERPRISE_FILTERS, ...filters }).map(
      (entry) => entry.name,
    );
  assert.deepEqual(names({ query: " BIRCH " }), ["Birch Labs"]);
  assert.deepEqual(names({ query: "cedar" }), ["Cedar"]);
  assert.deepEqual(names({ tab: "suspended" }), ["Birch Labs"]);
  assert.deepEqual(names({ neverRecorded: true }), ["Cedar"]);
  assert.deepEqual(names({ withoutKeys: true }), ["Cedar"]);
  assert.deepEqual(names({ tab: "active", withoutKeys: true }), ["Cedar"]);
});

test("each sort is fully ordered and a never-recorded enterprise sorts last by last recorded", () => {
  const rows = listed([
    row({
      name: "B",
      runCount: 5,
      createdAt: daysBefore(10),
      lastRunAt: daysBefore(3),
    }),
    row({ name: "A", runCount: 5, createdAt: daysBefore(30), lastRunAt: null }),
    row({
      name: "C",
      runCount: 50,
      createdAt: daysBefore(20),
      lastRunAt: daysBefore(1),
    }),
  ]);
  const order = (sort: "name" | "newest" | "runs" | "recent") =>
    filterEnterprises(rows, { ...DEFAULT_ENTERPRISE_FILTERS, sort }).map(
      (entry) => entry.name,
    );
  assert.deepEqual(order("name"), ["A", "B", "C"]);
  assert.deepEqual(order("newest"), ["B", "C", "A"]);
  assert.deepEqual(order("runs"), ["C", "A", "B"]);
  assert.deepEqual(order("recent"), ["C", "B", "A"]);
});

test("filters count as active for a search, a tab or a chip but not for the sort alone", () => {
  assert.equal(enterpriseFiltersActive(DEFAULT_ENTERPRISE_FILTERS), false);
  assert.equal(
    enterpriseFiltersActive({ ...DEFAULT_ENTERPRISE_FILTERS, sort: "runs" }),
    false,
  );
  assert.equal(
    enterpriseFiltersActive({ ...DEFAULT_ENTERPRISE_FILTERS, query: "a" }),
    true,
  );
  assert.equal(
    enterpriseFiltersActive({
      ...DEFAULT_ENTERPRISE_FILTERS,
      withoutKeys: true,
    }),
    true,
  );
});

test("nameInitials takes two capitals from two words, or the first two letters of one", () => {
  assert.equal(nameInitials("Birch Labs"), "BL");
  assert.equal(nameInitials("acme"), "AC");
  assert.equal(nameInitials("  Acme-Research Group "), "AR");
  assert.equal(nameInitials("!!!"), "–");
});
