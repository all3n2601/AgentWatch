import assert from "node:assert/strict";
import test from "node:test";
import { paginate, pageSlots } from "../lib/admin-list-page";

const numbers = (count: number) => Array.from({ length: count }, (_, i) => i);

test("paginate returns the page's rows and one-based positions", () => {
  const page = paginate(numbers(60), 1, 25);
  assert.deepEqual(page.rows, numbers(60).slice(25, 50));
  assert.equal(page.pageCount, 3);
  assert.equal(page.first, 26);
  assert.equal(page.last, 50);
  assert.equal(page.total, 60);
});

test("paginate clamps a page past the end after the list shrank, and an empty list has one empty page", () => {
  const past = paginate(numbers(30), 9, 25);
  assert.equal(past.page, 1);
  assert.equal(past.first, 26);
  assert.equal(past.last, 30);
  const empty = paginate([], 3, 25);
  assert.equal(empty.page, 0);
  assert.equal(empty.pageCount, 1);
  assert.equal(empty.first, 0);
  assert.equal(empty.last, 0);
});

test("paginate treats a negative or fractional request and a zero page size safely", () => {
  assert.equal(paginate(numbers(10), -4, 5).page, 0);
  assert.equal(paginate(numbers(10), 1.9, 5).page, 1);
  assert.equal(paginate(numbers(3), 0, 0).rows.length, 1);
});

test("pageSlots shows the first, the last and the neighbours with gaps between", () => {
  assert.deepEqual(pageSlots(0, 1), [0]);
  assert.deepEqual(pageSlots(1, 3), [0, 1, 2]);
  assert.deepEqual(pageSlots(0, 10), [0, 1, "gap", 9]);
  assert.deepEqual(pageSlots(5, 10), [0, "gap", 4, 5, 6, "gap", 9]);
  assert.deepEqual(pageSlots(9, 10), [0, "gap", 8, 9]);
});
