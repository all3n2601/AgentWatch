import assert from "node:assert/strict";
import test from "node:test";
import type { LiveApiResult, LiveRunListFilter } from "../lib/live-api";
import { runPageSchema, type LiveRunPage } from "../lib/live-api-schema";
import { liveRunSummaries } from "../lib/live-feed-data";
import {
  DEFAULT_FILTERS,
  liveRow,
  type RunsPageFilters,
} from "../lib/runs-page";
import {
  liveListFilter,
  liveMatchLine,
  liveRequestFilter,
  noMatchDetail,
  readLivePage,
  sameLiveFilter,
  savedMatchLine,
  type LiveRunsResult,
} from "../lib/runs-live-list";
import { runIdFor, runSummary } from "./live-fixtures";

const NO_FILTER = { search: "", group: "all" } as const;

function ready(
  rows: number,
  counts: { total: number; matched: number } | null,
  filter: LiveRunsResult["filter"] = NO_FILTER,
): LiveRunsResult {
  const page = runPageSchema.parse({
    runs: Array.from({ length: rows }, (_, i) =>
      runSummary(runIdFor(i + 1), 100 - i),
    ),
    next_cursor: null,
  });
  return {
    status: "ready",
    rows: liveRunSummaries(page).map(liveRow),
    nextCursor: null,
    counts,
    filter,
  };
}

const filters = (changes: Partial<RunsPageFilters>): RunsPageFilters => ({
  ...DEFAULT_FILTERS,
  ...changes,
});

test("the State groups map onto the recorded live states and search is trimmed", () => {
  assert.deepEqual(
    liveListFilter(filters({ query: "  fix-slug ", group: "done" })),
    { search: "fix-slug", group: "done" },
  );
  assert.ok(
    sameLiveFilter(liveListFilter(filters({ query: "a " })), {
      search: "a",
      group: "all",
    }),
  );
  const states = (group: RunsPageFilters["group"]) =>
    liveRequestFilter({ search: "", group }).states;
  assert.deepEqual(states("all"), []);
  assert.deepEqual(states("in_progress"), ["queued", "running"]);
  assert.deepEqual(states("done"), ["completed"]);
  assert.deepEqual(states("needs_attention"), ["failed", "cancelled"]);
  assert.deepEqual(liveRequestFilter({ search: "x", group: "all" }), {
    search: "x",
    states: [],
    includeCounts: true,
  });
  assert.equal(liveRequestFilter(NO_FILTER).search, undefined);
});

test("a live page is read with the filter, keeps the counts and reports failures", async () => {
  const calls: [number | undefined, LiveRunListFilter][] = [];
  const page = runPageSchema.parse({
    runs: [runSummary(runIdFor(1), 4, "failed")],
    next_cursor: 4,
    counts: { total: 5928, matched: 178 },
  });
  const result = await readLivePage(
    async (before, _signal, filter = {}) => {
      calls.push([before, filter]);
      return { ok: true, data: page };
    },
    { search: "", group: "needs_attention" },
    90,
  );
  assert.deepEqual(calls, [
    [
      90,
      {
        search: undefined,
        states: ["failed", "cancelled"],
        includeCounts: true,
      },
    ],
  ]);
  assert.equal(result.status, "ready");
  if (result.status !== "ready") return;
  assert.deepEqual(result.counts, { total: 5928, matched: 178 });
  assert.equal(result.nextCursor, 4);
  assert.equal(result.rows[0].key, `live:${runIdFor(1)}`);

  const down = await readLivePage(
    async (): Promise<LiveApiResult<LiveRunPage>> => ({
      ok: false,
      kind: "unavailable",
      message: "down",
    }),
    { search: "x", group: "all" },
    undefined,
  );
  assert.deepEqual(down, {
    status: "unavailable",
    reason: "down",
    filter: { search: "x", group: "all" },
  });
});

test("the live line states whole-history counts and never invents one", () => {
  const searched = { search: "fix", group: "all" } as const;
  assert.equal(
    liveMatchLine(
      ready(50, { total: 5928, matched: 312 }, searched),
      filters({ query: "fix" }),
      false,
    ),
    "312 of 5,928 live runs match across the whole history · 50 on this page",
  );
  assert.equal(
    liveMatchLine(
      ready(3, { total: 5928, matched: 3 }, searched),
      filters({ query: "fix" }),
      false,
    ),
    "3 of 5,928 live runs match across the whole history",
  );
  assert.equal(
    liveMatchLine(
      ready(50, { total: 5928, matched: 5928 }),
      DEFAULT_FILTERS,
      false,
    ),
    "5,928 live runs · 50 on this page",
  );
  assert.equal(
    liveMatchLine(
      ready(50, { total: 5928, matched: 5928 }),
      filters({ kind: "cpu" }),
      false,
    ),
    "No live runs match Kind “CPU task”: all 5,928 live runs are agent runs.",
  );
  assert.match(
    liveMatchLine(
      ready(50, { total: 5928, matched: 5928 }),
      filters({ resource: "cpu_sandbox" }),
      false,
    ) ?? "",
    /left out by Top resource: the live list records no attribution/,
  );
  assert.match(
    liveMatchLine(ready(2, null), DEFAULT_FILTERS, false) ?? "",
    /did not return whole-history counts/,
  );
  assert.equal(
    liveMatchLine(ready(2, null), DEFAULT_FILTERS, true),
    "Searching every live run…",
  );
  assert.equal(
    liveMatchLine(ready(2, null), filters({ source: "saved" }), false),
    null,
  );
  assert.equal(
    liveMatchLine(
      { status: "unavailable", reason: "down", filter: NO_FILTER },
      DEFAULT_FILTERS,
      false,
    ),
    null,
  );
});

test("the saved line says saved-run filters cover loaded runs only", () => {
  assert.equal(
    savedMatchLine({
      filters: filters({ group: "done" }),
      matched: 15,
      loaded: 100,
      moreHistory: true,
    }),
    "15 of 100 loaded saved runs match; saved-run filters apply to loaded runs only, so load older saved runs to search further.",
  );
  assert.equal(
    savedMatchLine({
      filters: DEFAULT_FILTERS,
      matched: 100,
      loaded: 100,
      moreHistory: true,
    }),
    null,
  );
  assert.equal(
    savedMatchLine({
      filters: filters({ query: "x", source: "live" }),
      matched: 0,
      loaded: 100,
      moreHistory: false,
    }),
    null,
  );
});

test("an empty list says the live history was searched only when it was", () => {
  const none = ready(
    0,
    { total: 5928, matched: 0 },
    { search: "zz", group: "all" },
  );
  assert.match(
    noMatchDetail(none, filters({ query: "zz" }), false),
    /^No live run matches across the whole history\. Clear a filter/,
  );
  assert.match(
    noMatchDetail(none, filters({ query: "zz" }), true),
    /whole history\. Saved-run filters apply to the saved runs loaded so far/,
  );
  // Kind excludes every live run, so nothing about the live history is claimed.
  assert.doesNotMatch(
    noMatchDetail(none, filters({ kind: "cpu" }), true),
    /live/,
  );
  assert.doesNotMatch(
    noMatchDetail(ready(0, null), DEFAULT_FILTERS, false),
    /live/,
  );
});

test("one live run is counted in the singular", () => {
  const one = ready(1, { total: 1, matched: 0 }, { search: "x", group: "all" });
  assert.equal(
    liveMatchLine(one, filters({ query: "x" }), false),
    "0 of 1 live run match across the whole history",
  );
  assert.equal(
    liveMatchLine(ready(1, { total: 1, matched: 1 }), DEFAULT_FILTERS, false),
    "1 live run",
  );
});
