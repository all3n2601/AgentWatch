import assert from "node:assert/strict";
import test from "node:test";
import { weeklyCounts } from "../lib/admin-weekly-counts";

const AS_OF = "2026-12-06T12:00:00Z";
const DAY_MS = 86_400_000;
const daysBefore = (days: number) =>
  new Date(Date.parse(AS_OF) - days * DAY_MS).toISOString();

test("each time lands in the week it falls in, oldest week first", () => {
  const { weeks, total } = weeklyCounts(
    [daysBefore(0), daysBefore(6), daysBefore(7), daysBefore(20)],
    AS_OF,
    4,
  );
  assert.deepEqual(weeks, [0, 1, 1, 2]);
  assert.equal(total, 4);
});

test("a time older than the window, in the future or not a date is left out", () => {
  const { weeks, total } = weeklyCounts(
    [daysBefore(28), daysBefore(-1), "not a date", daysBefore(27)],
    AS_OF,
    4,
  );
  assert.deepEqual(weeks, [1, 0, 0, 0]);
  assert.equal(total, 1);
});

test("no times give twelve zero weeks by default", () => {
  const { weeks, total } = weeklyCounts([], AS_OF);
  assert.equal(weeks.length, 12);
  assert.ok(weeks.every((count) => count === 0));
  assert.equal(total, 0);
});
