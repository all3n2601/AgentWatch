import assert from "node:assert/strict";
import test from "node:test";
import { TREND_MAX_DAYS, runsTrend } from "../lib/runs-trend";

const row = (
  at: string,
  state: "completed" | "failed" | "running" | "cancelled",
) => ({
  at,
  state,
});

test("each run is counted once, on the UTC day it entered the store, in its state group", () => {
  const trend = runsTrend([
    row("2026-10-24T08:00:00Z", "completed"),
    row("2026-10-24T23:59:00Z", "failed"),
    row("2026-10-25T00:01:00Z", "running"),
    row("2026-10-25T09:00:00Z", "cancelled"),
  ]);
  assert.deepEqual(trend.days, ["Oct 24", "Oct 25"]);
  assert.deepEqual(trend.done, [1, 0]);
  assert.deepEqual(trend.attention, [1, 1]);
  assert.deepEqual(trend.progress, [0, 1]);
  assert.equal(trend.older, 0);
});

test("a quiet day between two busy ones is drawn at zero", () => {
  const trend = runsTrend([
    row("2026-10-20T10:00:00Z", "completed"),
    row("2026-10-23T10:00:00Z", "completed"),
  ]);
  assert.deepEqual(trend.days, ["Oct 20", "Oct 21", "Oct 22", "Oct 23"]);
  assert.deepEqual(trend.done, [1, 0, 0, 1]);
});

test("only the last fourteen days are drawn and older runs are counted, not hidden", () => {
  const trend = runsTrend([
    row("2026-09-01T10:00:00Z", "completed"),
    row("2026-10-24T10:00:00Z", "completed"),
    row("2026-10-11T10:00:00Z", "completed"),
  ]);
  assert.equal(trend.days.length, TREND_MAX_DAYS);
  assert.equal(trend.older, 1);
  assert.equal(
    trend.done.reduce((a, b) => a + b, 0),
    2,
  );
});

test("no rows, or a time that is not a date, gives an empty trend", () => {
  assert.deepEqual(runsTrend([]).days, []);
  assert.deepEqual(runsTrend([row("not a date", "completed")]).days, []);
});
