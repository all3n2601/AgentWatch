import assert from "node:assert/strict";
import test from "node:test";
import { bulkOutcome, bulkSummary, runBulk } from "../lib/bulk-run";

const noun = { one: "user", many: "users" };
const label = (item: string) => item;

test("every item is run in order and all successes are counted", async () => {
  const seen: string[] = [];
  const result = await runBulk(
    ["a", "b", "c"],
    async (item) => {
      seen.push(item);
      return { status: "ok", message: "" };
    },
    label,
  );
  assert.deepEqual(seen, ["a", "b", "c"]);
  assert.deepEqual(result, { total: 3, succeeded: 3, failures: [] });
  assert.equal(
    bulkSummary("deactivated", noun, result),
    "3 users deactivated.",
  );
});

test("a failure or a thrown error does not stop the rest and is reported by name", async () => {
  const result = await runBulk(
    ["a", "b", "c", "d"],
    async (item) => {
      if (item === "b")
        return { status: "error", message: "cannot deactivate yourself" };
      if (item === "c") throw new Error("socket closed with a secret in it");
      return { status: "ok", message: "" };
    },
    label,
  );
  assert.equal(result.succeeded, 2);
  assert.deepEqual(result.failures, [
    { label: "b", message: "cannot deactivate yourself" },
    { label: "c", message: "The request did not complete." },
  ]);
  const text = bulkSummary("deactivated", noun, result);
  assert.match(
    text,
    /^2 of 4 users deactivated\. Not done: b \(cannot deactivate yourself\); c \(The request did not complete\)\.$/,
  );
  assert.ok(
    !text.includes("secret"),
    "a thrown error's text never reaches the page",
  );
  assert.equal(bulkOutcome("deactivated", noun, result).status, "ok");
});

test("when nothing was done the outcome is an error, and long failure lists are cut", async () => {
  const items = ["a", "b", "c", "d", "e"];
  const result = await runBulk(
    items,
    async () => ({ status: "error", message: "no" }),
    label,
  );
  const text = bulkSummary("revoked", { one: "key", many: "keys" }, result);
  assert.match(
    text,
    /^None of the 5 keys were revoked\. Not done: a \(no\); b \(no\); c \(no\); and 2 more\.$/,
  );
  assert.equal(bulkOutcome("revoked", noun, result).status, "error");
});

test("an empty selection runs nothing and the wording uses the singular for one", async () => {
  const none = await runBulk(
    [],
    async () => ({ status: "ok", message: "" }),
    label,
  );
  assert.deepEqual(none, { total: 0, succeeded: 0, failures: [] });
  const one = await runBulk(
    ["a"],
    async () => ({ status: "ok", message: "" }),
    label,
  );
  assert.equal(bulkSummary("reactivated", noun, one), "1 user reactivated.");
});
