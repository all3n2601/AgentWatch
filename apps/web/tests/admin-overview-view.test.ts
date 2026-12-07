import assert from "node:assert/strict";
import test from "node:test";
import {
  emptyCustomerHealth,
  enterpriseHealth,
  healthActivity,
  judgement,
  scriptedCustomerHealth,
} from "../e2e/fixtures/admin-analysis";
import type {
  CustomerHealth,
  EnterpriseHealth,
  HealthActivity,
} from "../lib/admin-analysis-schema";
import {
  ATTENTION_LIMIT,
  CHART_SERIES_LIMIT,
  GRID_ROW_LIMIT,
  overviewView,
} from "../lib/admin-overview-view";

const NOW = new Date("2026-12-04T12:00:00Z");
const CREATED = "2026-10-01T09:00:00Z";

/** Weekly run counts, newest first as the worker sends them. */
const weekOf = (runs: number) => ({ runs, finished: runs, failed: 0 });
const weeksOf = (runs: number[]): HealthActivity["weeks"] => {
  const [a = 0, b = 0, c = 0, d = 0, e = 0] = runs;
  return [weekOf(a), weekOf(b), weekOf(c), weekOf(d), weekOf(e)];
};

const withRuns = (
  n: number,
  name: string,
  runs: number[],
  overrides: NonNullable<Parameters<typeof enterpriseHealth>[3]> = {},
) =>
  enterpriseHealth(n, name, CREATED, {
    activity: healthActivity({
      weeks: weeksOf(runs),
      total_runs: runs.reduce((sum, count) => sum + count, 0),
    }),
    judgement: judgement("R11", "healthy", "ok"),
    ...overrides,
  });

const platform = (
  enterprises: EnterpriseHealth[],
  unassigned: Partial<HealthActivity> = {},
): CustomerHealth => ({
  ...emptyCustomerHealth(NOW),
  enterprises,
  unassigned: {
    activity: healthActivity(unassigned),
    judgement: judgement("R7", "inactive", "wait"),
  },
});

test("runs this and last week are summed over enterprises, with the change against last week", () => {
  const { summary } = overviewView(
    platform([withRuns(1, "Alpha", [30, 10]), withRuns(2, "Beta", [10, 10])]),
  );
  assert.equal(summary.runsThisWeek, 40);
  assert.equal(summary.runsLastWeek, 20);
  assert.equal(summary.runsChangePercent, 100);
  assert.equal(summary.enterpriseCount, 2);
});

test("enterprises recording this week are counted, and the weekly totals read oldest first", () => {
  const { summary } = overviewView(
    platform([
      withRuns(1, "Alpha", [3, 1, 0, 0, 5]),
      withRuns(2, "Beta", [0, 2, 4, 0, 0]),
      withRuns(3, "Gamma", [7, 0, 0, 1, 0]),
    ]),
  );
  assert.equal(summary.recordingThisWeek, 2);
  assert.deepEqual(summary.weeklyTotals, [5, 1, 4, 3, 10]);
});

test("a last week with no run has no baseline, not a 0% or infinite change", () => {
  const { summary } = overviewView(platform([withRuns(1, "Alpha", [7, 0])]));
  assert.equal(summary.runsThisWeek, 7);
  assert.equal(summary.runsLastWeek, 0);
  assert.equal(summary.runsChangePercent, null);
});

test("a drop in runs is a negative change", () => {
  const { summary } = overviewView(platform([withRuns(1, "Alpha", [1, 4])]));
  assert.equal(summary.runsChangePercent, -75);
});

test("unassigned runs stay out of every enterprise total", () => {
  const view = overviewView(
    platform([withRuns(1, "Alpha", [3, 2, 1, 0, 0])], {
      weeks: weeksOf([90, 80, 0, 0, 0]),
      total_runs: 500,
    }),
  );
  assert.equal(view.summary.runsThisWeek, 3);
  assert.equal(view.summary.runsLastWeek, 2);
  assert.equal(view.weekly.totalRuns, 6);
});

test("tones, suspended, people and invites come from the worker's judgement and counts", () => {
  const view = overviewView(
    platform([
      withRuns(1, "Alpha", [1], {
        judgement: judgement("R8", "failing_more_than_usual", "help"),
        people: { active: 3 },
        invites: { open: 1 },
      }),
      withRuns(2, "Beta", [1], {
        status: "suspended",
        judgement: judgement("R1", "suspended", "wait"),
        people: { active: 2 },
        invites: { open: 2 },
      }),
      withRuns(3, "Gamma", [1], {
        judgement: judgement("R9", "activity_dropped", "watch"),
      }),
      withRuns(4, "Delta", [1]),
    ]),
  );
  assert.deepEqual(view.summary.tones, { help: 1, watch: 1, ok: 1, wait: 1 });
  assert.equal(view.summary.needHelp, 1);
  assert.equal(view.summary.suspended, 1);
  assert.equal(view.summary.activeUsers, 5);
  assert.equal(view.summary.openInvites, 3);
});

test("attention lists help before watch, by name inside a tone, and nothing else", () => {
  const help = (n: number, name: string) =>
    withRuns(n, name, [1], {
      judgement: judgement("R8", "failing_more_than_usual", "help"),
    });
  const watch = (n: number, name: string) =>
    withRuns(n, name, [1], {
      judgement: judgement("R9", "activity_dropped", "watch"),
    });
  const view = overviewView(
    platform([
      watch(1, "Alpha"),
      help(2, "Zulu"),
      withRuns(3, "Healthy Co", [1]),
      help(4, "Mike"),
      watch(5, "Bravo"),
    ]),
  );
  assert.deepEqual(
    view.attention.map((item) => [item.name, item.tone]),
    [
      ["Mike", "help"],
      ["Zulu", "help"],
      ["Alpha", "watch"],
      ["Bravo", "watch"],
    ],
  );
  const [first] = view.attention;
  assert.equal(first.status, "Failing more than usual");
  assert.match(first.href, /^\/admin\/enterprises\//);
  assert.ok(first.why.length > 0);
});

test("attention stops at the limit and keeps the help rows when watch rows overflow", () => {
  const rows = Array.from({ length: ATTENTION_LIMIT + 3 }, (_, index) =>
    withRuns(index + 1, `Watch ${index}`, [1], {
      judgement: judgement("R9", "activity_dropped", "watch"),
    }),
  );
  rows.push(
    withRuns(99, "Zz Needs help", [1], {
      judgement: judgement("R8", "failing_more_than_usual", "help"),
    }),
  );
  const { attention } = overviewView(platform(rows));
  assert.equal(attention.length, ATTENTION_LIMIT);
  assert.equal(attention[0].name, "Zz Needs help");
  assert.equal(attention[0].tone, "help");
});

test("weeks read oldest first and are labelled by the day each ends, in UTC", () => {
  const { weekly } = overviewView(
    platform([withRuns(1, "Alpha", [5, 4, 3, 2, 1])]),
  );
  assert.deepEqual(weekly.series[0].weeks, [1, 2, 3, 4, 5]);
  assert.equal(weekly.weekDays, 7);
  assert.deepEqual(weekly.weekLabels, [
    "Week ending Nov 6",
    "Week ending Nov 13",
    "Week ending Nov 20",
    "Week ending Nov 27",
    "Week ending Dec 4",
  ]);
});

test("the busiest enterprises are their own series and the rest are grouped as Other", () => {
  const enterprises = [
    withRuns(1, "E1", [10, 0, 0, 0, 0]),
    withRuns(2, "E2", [20, 0, 0, 0, 0]),
    withRuns(3, "E3", [30, 0, 0, 0, 0]),
    withRuns(4, "E4", [40, 0, 0, 0, 0]),
    withRuns(5, "E5", [0, 5, 0, 0, 0]),
    withRuns(6, "E6", [0, 0, 0, 0, 5]),
  ];
  const { weekly } = overviewView(platform(enterprises));
  assert.equal(weekly.series.length, CHART_SERIES_LIMIT + 1);
  assert.deepEqual(
    weekly.series.map((series) => series.id),
    [
      enterprises[3].enterprise_id,
      enterprises[2].enterprise_id,
      enterprises[1].enterprise_id,
      enterprises[0].enterprise_id,
      "other",
    ],
  );
  const other = weekly.series[CHART_SERIES_LIMIT];
  assert.equal(other.name, "Other");
  assert.deepEqual(other.weeks, [5, 0, 0, 5, 0]);
  assert.equal(other.total, 10);
  assert.equal(weekly.totalRuns, 110);
  const shares = weekly.series.map((series) => series.share ?? Number.NaN);
  assert.ok(Math.abs(shares.reduce((a, b) => a + b, 0) - 1) < 1e-9);
  assert.equal(weekly.series[0].share, 40 / 110);
});

test("no Other series appears when every enterprise fits", () => {
  const { weekly } = overviewView(
    platform(
      Array.from({ length: CHART_SERIES_LIMIT }, (_, index) =>
        withRuns(index + 1, `E${index}`, [index + 1]),
      ),
    ),
  );
  assert.equal(weekly.series.length, CHART_SERIES_LIMIT);
  assert.ok(weekly.series.every((series) => series.id !== "other"));
});

test("with no run in the window every share is missing, never zero", () => {
  const { weekly } = overviewView(
    platform([withRuns(1, "Alpha", [0]), withRuns(2, "Beta", [0])]),
  );
  assert.equal(weekly.totalRuns, 0);
  assert.deepEqual(
    weekly.series.map((series) => series.share),
    [null, null],
  );
  assert.deepEqual(weekly.series[0].weeks, [0, 0, 0, 0, 0]);
});

test("an empty platform has zero counts, no attention and no series", () => {
  const view = overviewView(emptyCustomerHealth(NOW));
  assert.equal(view.summary.enterpriseCount, 0);
  assert.equal(view.summary.runsThisWeek, 0);
  assert.equal(view.summary.runsChangePercent, null);
  assert.deepEqual(view.summary.tones, { help: 0, watch: 0, ok: 0, wait: 0 });
  assert.deepEqual(view.attention, []);
  assert.deepEqual(view.weekly.series, []);
  assert.equal(view.weekly.weekLabels.length, 5);
});

test("the scripted five-company platform keeps asOf and its worker-judged counts", () => {
  const health = scriptedCustomerHealth(NOW);
  const view = overviewView(health);
  assert.equal(view.asOf, health.as_of);
  assert.equal(view.summary.needHelp, 2);
  assert.deepEqual(
    view.attention.map((item) => item.tone),
    ["help", "help", "watch", "watch"],
  );
});

test("the activity grid lists the busiest enterprises first, oldest week first, and counts those it leaves out", () => {
  const rows = Array.from({ length: GRID_ROW_LIMIT + 2 }, (_, index) =>
    withRuns(index + 1, `Company ${String(index).padStart(2, "0")}`, [
      index,
      0,
      0,
      0,
      1,
    ]),
  );
  const view = overviewView(platform(rows));
  assert.equal(view.grid.rows.length, GRID_ROW_LIMIT);
  assert.equal(view.grid.hiddenCount, 2);
  assert.equal(view.grid.rows[0].name, `Company ${GRID_ROW_LIMIT + 1}`);
  // The worker sends the newest week first; the grid reads oldest first.
  assert.equal(view.grid.rows[0].weeks[0].runs, 1);
  assert.equal(view.grid.rows[0].weeks[4].runs, GRID_ROW_LIMIT + 1);
  assert.equal(view.grid.weekLabels.length, 5);
});

test("run outcomes sum finished and failed per week and keep the rest as not finished", () => {
  const first = withRuns(1, "One", [10, 0, 0, 0, 0], {
    activity: healthActivity({
      weeks: [
        { runs: 10, finished: 6, failed: 3 },
        weekOf(0),
        weekOf(0),
        weekOf(0),
        weekOf(0),
      ],
      total_runs: 10,
    }),
  });
  const second = withRuns(2, "Two", [5, 0, 0, 0, 0]);
  const { outcomes } = overviewView(platform([first, second]));
  assert.equal(outcomes.finished[4], 11);
  assert.equal(outcomes.failed[4], 3);
  assert.equal(outcomes.notFinished[4], 1);
  assert.equal(outcomes.totalRuns, 15);
  assert.deepEqual(outcomes.finished.slice(0, 4), [0, 0, 0, 0]);
});
