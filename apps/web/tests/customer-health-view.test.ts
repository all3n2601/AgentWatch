import assert from "node:assert/strict";
import test from "node:test";
import {
  ANALYSIS_THRESHOLDS,
  customerHealthWithoutRunTimes,
  emptyCustomerHealth,
  enterpriseHealth,
  healthActivity,
  judgement,
  scriptedCustomerHealth,
} from "../e2e/fixtures/admin-analysis";
import { customerHealthSchema } from "../lib/admin-analysis-schema";
import {
  activityView,
  flagAdvice,
  healthRow,
  healthView,
  rulesText,
} from "../lib/customer-health-view";
import { MISSING_VALUE } from "../lib/measurement-format";

const NOW = new Date("2026-12-03T12:00:00Z");
const AS_OF = NOW.toISOString();

test("the synthetic payloads match the wire schema", () => {
  assert.equal(
    customerHealthSchema.safeParse(scriptedCustomerHealth(NOW)).success,
    true,
  );
  assert.equal(
    customerHealthSchema.safeParse(emptyCustomerHealth(NOW)).success,
    true,
  );
});

test("rows run worst first, then by name, and the answer carries the real counts", () => {
  const view = healthView(scriptedCustomerHealth(NOW));
  assert.deepEqual(
    view.rows.map((row) => [row.name, row.tone]),
    [
      ["Birch Labs", "help"],
      ["Cedar Works", "help"],
      ["Delta Analytics", "watch"],
      ["Elm Street AI", "watch"],
      ["Fir Partners", "wait"],
    ],
  );
  assert.deepEqual(view.counts, { help: 2, watch: 2, ok: 0, wait: 1 });
  assert.equal(
    view.answer,
    "2 of 5 companies need help now: 1 is stuck before a first run, and Cedar Works is failing more than usual; 2 of 5 run every week.",
  );
});

test("the answer names the unassigned producers only when their status needs attention", () => {
  const health = scriptedCustomerHealth(NOW);
  health.unassigned.judgement = judgement(
    "R8",
    "failing_more_than_usual",
    "help",
  );
  assert.match(
    healthView(health).answer,
    /Runs with no company, from the platform's own producers, are marked “Failing more than usual”\.$/,
  );
  assert.equal(
    healthView(emptyCustomerHealth(NOW)).answer,
    "No companies have been created yet.",
  );
});

test("a missing failure share reads as the dash, never as 0%", () => {
  const view = activityView(healthActivity(), ANALYSIS_THRESHOLDS, "Acme");
  assert.equal(view.failedText, MISSING_VALUE);
  assert.equal(view.runTimeText, MISSING_VALUE);
  assert.equal(view.runTimeNote, null);
  assert.match(
    view.usualText,
    /fewer than 5 finished runs in the 4 weeks before/,
  );
  assert.match(view.description, /No run finished this week\./);
  assert.match(view.description, /not measured/);
  assert.doesNotMatch(view.description, /0%/);
});

test("a measured zero failure share stays a measured 0%", () => {
  const view = activityView(
    healthActivity({
      weeks: [
        { runs: 4, finished: 4, failed: 0 },
        { runs: 0, finished: 0, failed: 0 },
        { runs: 0, finished: 0, failed: 0 },
        { runs: 0, finished: 0, failed: 0 },
        { runs: 0, finished: 0, failed: 0 },
      ],
      failed_share: 0,
    }),
    ANALYSIS_THRESHOLDS,
    "Acme",
  );
  assert.equal(view.failedText, "0% (0 of 4)");
});

test("run time names how many runs it is the median of, capped at the newest", () => {
  const capped = activityView(
    healthActivity({ typical_run_seconds: 2.5, timed_runs: 200 }),
    ANALYSIS_THRESHOLDS,
    "Acme",
  );
  assert.equal(capped.runTimeText, "2.5 seconds");
  assert.equal(capped.runTimeNote, "median of the newest 200 completed runs");
  const few = activityView(
    healthActivity({ typical_run_seconds: 40, timed_runs: 1 }),
    ANALYSIS_THRESHOLDS,
    "Acme",
  );
  assert.equal(few.runTimeNote, "median of 1 completed run");
});

test("run times the worker could not read in time say so, never 'not measured'", () => {
  const health = customerHealthWithoutRunTimes(NOW);
  assert.equal(customerHealthSchema.safeParse(health).success, true);
  const view = healthView(health);
  for (const activity of [
    ...view.rows.map((row) => row.activity),
    view.unassigned.activity,
  ]) {
    assert.equal(activity.runTimeText, "Unavailable");
    assert.equal(activity.runTimeNote, "could not be read in time");
    assert.match(
      activity.description,
      /Typical run time this week: could not be read in time\.$/,
    );
  }
  assert.match(
    view.activityAnswer,
    /Typical run times could not be read in time, so they show as Unavailable; every other figure was read\.$/,
  );
  // The statuses come from the other figures, which were read, so they do not change.
  const read = healthView(scriptedCustomerHealth(NOW));
  assert.deepEqual(
    view.rows.map((row) => row.code),
    read.rows.map((row) => row.code),
  );
  assert.doesNotMatch(read.activityAnswer, /could not be read/);
});

test("journey steps carry real dates, gaps and where the company is now", () => {
  const view = healthView(scriptedCustomerHealth(NOW));
  const birch = view.rows.find((row) => row.name === "Birch Labs")!;
  assert.deepEqual(
    birch.journey.map((step) => step.reached),
    [true, true, true, true, false, false],
  );
  assert.equal(birch.journeyPosition, 3);
  assert.equal(birch.journey[1].gap, "1 hour");
  assert.equal(birch.journey[3].gap, "4 days");
  assert.equal(birch.journey[4].at, null);
  assert.match(birch.journey[4].description, /has not reached “First run” yet/);
  assert.match(
    birch.advice.why,
    /SDK key made 5 days ago, never used, and no run has arrived/,
  );
  const cedar = view.rows.find((row) => row.name === "Cedar Works")!;
  assert.equal(cedar.journeyPosition, 5);
  assert.match(
    cedar.journey[5].description,
    /ran this week and last week \(20 runs and 22 runs\)/,
  );
});

test("a healthy company with a key risk leads with the risk", () => {
  const view = healthView(scriptedCustomerHealth(NOW));
  const delta = view.rows.find((row) => row.name === "Delta Analytics")!;
  assert.equal(delta.status, "Healthy, key risk");
  assert.match(
    delta.advice.why,
    /Key “ci runner” was made by a person who is now deactivated/,
  );
  assert.equal(
    delta.advice.action,
    "Ask them to replace “ci runner” and revoke it.",
  );
  assert.deepEqual(delta.alsoAdvice, []);
});

test("key risks beyond the listed ones are counted, not dropped", () => {
  const row = enterpriseHealth(9, "Grove", "2026-11-01T00:00:00Z", {
    judgement: judgement(
      "F",
      "healthy_key_risk",
      "watch",
      [
        {
          code: "key_never_used",
          key_name: null,
          since: "2026-11-20T12:00:00Z",
        },
      ],
      2,
    ),
  });
  const view = healthRow(row, ANALYSIS_THRESHOLDS, AS_OF);
  assert.match(
    view.advice.why,
    /Key “unnamed” has never been used since it was made 13 days ago/,
  );
  assert.equal(view.alsoAdvice[0].why, "2 more keys with a risk.");
});

test("a sign-in risk without a date says nobody signed in since joining", () => {
  assert.equal(
    flagAdvice(
      { code: "no_recent_sign_in", key_name: null, since: null },
      AS_OF,
    ).why,
    "Nobody active has signed in since joining.",
  );
});

test("the funnel counts companies per step and takes the median gap", () => {
  const view = healthView(scriptedCustomerHealth(NOW));
  assert.deepEqual(
    view.funnel.map((step) => step.reached),
    [5, 5, 4, 4, 3, 2],
  );
  assert.equal(view.funnel[4].typicalGap, "24 hours");
  assert.match(
    view.journeyAnswer,
    /^3 of 5 companies have reached a first run, typically 24 hours after their SDK key was made\.$/,
  );
});

test("only companies with keys or runs count in the activity answer", () => {
  const view = healthView(scriptedCustomerHealth(NOW));
  assert.equal(view.rows.filter((row) => row.active).length, 4);
  assert.equal(
    view.activityAnswer,
    "4 companies with keys or runs sent 33 runs this week; the unassigned platform producers sent 30.",
  );
  assert.equal(view.keyUseRefreshSeconds, 300);
});

test("the rules text uses the thresholds the worker returned", () => {
  const rules = rulesText({
    ...ANALYSIS_THRESHOLDS,
    stuck_days: 3,
    failing_min_points_above: 0.2,
  });
  assert.deepEqual(
    rules.map((rule) => rule.id),
    ["R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "F"],
  );
  assert.match(rules[1].text, /Nobody invited 3 days after/);
  assert.match(rules[7].text, /at least 20 percentage points above/);
  assert.match(rules[8].text, /fewer than 50% as many this week/);
});
