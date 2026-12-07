import assert from "node:assert/strict";
import test from "node:test";
import {
  emptyCustomerHealth,
  enterpriseHealth,
  healthActivity,
  judgement,
  scriptedServerLoad,
} from "../e2e/fixtures/admin-analysis";
import {
  companiesRecordingPerWeek,
  gpusByEnterprise,
  hourlyVolume,
  keyUsageBuckets,
  recencyBuckets,
  timeToFirstRun,
  usersPerEnterprise,
  weekEndingLabels,
} from "../lib/admin-chart-data";

const AS_OF = "2026-12-06T12:00:00Z";
const DAY_MS = 86_400_000;
const daysAgo = (days: number) =>
  new Date(Date.parse(AS_OF) - days * DAY_MS).toISOString();
const values = (buckets: { value: number }[]) => buckets.map((b) => b.value);

test("week labels end at the as-of day, oldest first, a week apart", () => {
  assert.deepEqual(weekEndingLabels(AS_OF, 3), ["Nov 22", "Nov 29", "Dec 6"]);
});

test("recency buckets split by days since the last run and keep never recorded apart", () => {
  const buckets = recencyBuckets(
    [
      { lastRunAt: daysAgo(0) },
      { lastRunAt: daysAgo(0.5) },
      { lastRunAt: daysAgo(1) },
      { lastRunAt: daysAgo(6.9) },
      { lastRunAt: daysAgo(7) },
      { lastRunAt: daysAgo(30) },
      { lastRunAt: daysAgo(-2) },
      { lastRunAt: null },
    ],
    AS_OF,
  );
  assert.deepEqual(values(buckets), [3, 2, 1, 1, 1]);
  assert.equal(buckets.at(-1)?.label, "Never recorded");
});

test("key usage counts only active keys, with never used as its own bucket", () => {
  const buckets = keyUsageBuckets(
    [
      { revoked: false, lastUsedAt: daysAgo(2) },
      { revoked: false, lastUsedAt: null },
      { revoked: true, lastUsedAt: null },
      { revoked: true, lastUsedAt: daysAgo(1) },
      { revoked: false, lastUsedAt: daysAgo(40) },
    ],
    AS_OF,
  );
  assert.deepEqual(values(buckets), [0, 1, 0, 1, 1]);
  assert.equal(buckets.at(-1)?.label, "Never used");
});

test("users per enterprise is most first, leaves out platform admins and caps the list", () => {
  const rows = [
    { enterpriseId: "a", enterpriseName: "Acme" },
    { enterpriseId: "a", enterpriseName: "Acme" },
    { enterpriseId: "b", enterpriseName: "Birch" },
    { enterpriseId: null, enterpriseName: "Platform" },
    { enterpriseId: "c", enterpriseName: "Cedar" },
  ];
  assert.deepEqual(usersPerEnterprise(rows), [
    { label: "Acme", value: 2 },
    { label: "Birch", value: 1 },
    { label: "Cedar", value: 1 },
  ]);
  assert.equal(usersPerEnterprise(rows, 2).length, 2);
});

test("companies recording counts enterprises with a run in each week, oldest first", () => {
  const weeks = (runs: number[]) =>
    runs.map((count) => ({ runs: count, finished: count, failed: 0 }));
  const health = {
    ...emptyCustomerHealth(new Date(AS_OF)),
    enterprises: [
      enterpriseHealth(1, "A", daysAgo(60), {
        activity: healthActivity({ weeks: weeks([1, 0, 0, 0, 2]) as never }),
        judgement: judgement("R11", "healthy", "ok"),
      }),
      enterpriseHealth(2, "B", daysAgo(60), {
        activity: healthActivity({ weeks: weeks([3, 3, 0, 0, 0]) as never }),
        judgement: judgement("R11", "healthy", "ok"),
      }),
    ],
  };
  // The worker's weeks are newest first, so the oldest week is the last entry.
  assert.deepEqual(
    companiesRecordingPerWeek(health).map((week) => week.value),
    [1, 0, 0, 1, 2],
  );
});

test("time to first run buckets the wait and keeps enterprises with no run apart", () => {
  const withJourney = (
    n: number,
    createdDaysAgo: number,
    firstRunDaysAgo: number | null,
  ) =>
    enterpriseHealth(n, `E${n}`, daysAgo(createdDaysAgo), {
      journey: {
        created_at: daysAgo(createdDaysAgo),
        first_invited_at: null,
        first_accepted_at: null,
        first_key_at: null,
        first_run_at:
          firstRunDaysAgo === null ? null : daysAgo(firstRunDaysAgo),
        runs_every_week: false,
      },
      judgement: judgement("R11", "healthy", "ok"),
    });
  const health = {
    ...emptyCustomerHealth(new Date(AS_OF)),
    enterprises: [
      withJourney(1, 10, 10),
      withJourney(2, 10, 9),
      withJourney(3, 20, 14),
      withJourney(4, 30, 20),
      withJourney(5, 30, 5),
      withJourney(6, 5, null),
    ],
  };
  const buckets = timeToFirstRun(health);
  assert.deepEqual(values(buckets), [1, 1, 1, 1, 1, 1]);
  assert.equal(buckets.at(-1)?.label, "No run yet");
});

test("hourly volume covers the last 168 whole hours with zero hours included and finds the peak", () => {
  const load = scriptedServerLoad(new Date(AS_OF));
  const volume = hourlyVolume(load);
  assert.equal(volume.points.length, 168);
  assert.equal(volume.points.at(-1)?.[0], Date.parse("2026-12-06T12:00:00Z"));
  assert.equal(
    volume.total,
    volume.points.reduce((sum, [, records]) => sum + records, 0),
  );
  const busiest = Math.max(...volume.points.map(([, records]) => records));
  assert.equal(volume.peak?.records, busiest);
  const quiet = hourlyVolume({ ...load, hours: [] });
  assert.equal(quiet.total, 0);
  assert.equal(quiet.peak, null);
});

test("declared GPUs by enterprise is most first and leaves out enterprises that declared none", () => {
  const rows = [
    { name: "Birch", declaredGpuCount: 16 },
    { name: "Acme", declaredGpuCount: 40 },
    { name: "Cedar", declaredGpuCount: null },
    { name: "Delta", declaredGpuCount: 0 },
  ];
  assert.deepEqual(gpusByEnterprise(rows), [
    { label: "Acme", value: 40 },
    { label: "Birch", value: 16 },
  ]);
  assert.equal(gpusByEnterprise(rows, 1).length, 1);
});
