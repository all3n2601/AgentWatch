import { displayName } from "./dataset-view";
import type { LiveApi, LiveRunListFilter } from "./live-api";
import { liveRunSummaries } from "./live-feed-data";
import { formatQuantity } from "./measurement-format";
import { liveRow, type RunsPageFilters, type RunsPageRow } from "./runs-page";
import { liveStatesIn, type StateGroup } from "./unified-runs";

/**
 * The live half of the Runs page. Search and State are applied by the worker across every
 * live run the viewer may read, so a run beyond the loaded page is still found and the page
 * can say how many match in the whole history. Kind and Top resource stay page-local: every
 * live run is an agent run, and the live list carries no attribution.
 */

/** The filters the worker applies to live runs; search is trimmed as the worker trims it. */
export type LiveListFilter = { search: string; group: StateGroup | "all" };

export const liveListFilter = (
  filters: Pick<RunsPageFilters, "query" | "group">,
): LiveListFilter => ({ search: filters.query.trim(), group: filters.group });

export const sameLiveFilter = (a: LiveListFilter, b: LiveListFilter) =>
  a.search === b.search && a.group === b.group;

/** The worker request for a filter; counts are always asked for so the page can state them. */
export const liveRequestFilter = ({
  search,
  group,
}: LiveListFilter): LiveRunListFilter => ({
  search: search === "" ? undefined : search,
  states: group === "all" ? [] : liveStatesIn(group),
  includeCounts: true,
});

/** Whole-history figures for the viewer's scope; null when the worker did not return them. */
export type LiveRunCounts = { total: number; matched: number };

export type LiveRunsResult =
  | {
      status: "ready";
      rows: RunsPageRow[];
      nextCursor: number | null;
      counts: LiveRunCounts | null;
      /** The filter these rows were read with. */
      filter: LiveListFilter;
    }
  | { status: "unavailable"; reason: string; filter: LiveListFilter };

/** One page of live runs under `filter`; a failure is reported, never an empty page. */
export async function readLivePage(
  runPage: LiveApi["runPage"],
  filter: LiveListFilter,
  before: number | undefined,
  signal?: AbortSignal,
): Promise<LiveRunsResult> {
  const result = await runPage(before, signal, liveRequestFilter(filter));
  if (!result.ok)
    return { status: "unavailable", reason: result.message, filter };
  return {
    status: "ready",
    rows: liveRunSummaries(result.data).map(liveRow),
    nextCursor: result.data.next_cursor,
    counts: result.data.counts ?? null,
    filter,
  };
}

const count = (value: number) => formatQuantity(value, "count");
const liveRuns = (value: number) =>
  `${count(value)} live run${value === 1 ? "" : "s"}`;

/** Live runs are all agent runs (`fromLive`), so any other kind excludes every one of them. */
const LIVE_KIND = "agent";

/**
 * What the live half of the list covers under the current filters, in one sentence; null
 * when live runs are not part of the view. `loading` is true while a new filter is read.
 */
export function liveMatchLine(
  live: LiveRunsResult,
  filters: RunsPageFilters,
  loading: boolean,
): string | null {
  if (filters.source === "saved") return null;
  if (loading) return "Searching every live run…";
  if (live.status !== "ready") return null;
  const loaded = live.rows.length;
  if (live.counts === null)
    return `${liveRuns(loaded)} on this page; the live API did not return whole-history counts.`;
  const { total, matched } = live.counts;
  if (filters.kind !== "all" && filters.kind !== LIVE_KIND)
    return `No live runs match Kind “${displayName(filters.kind)}”: all ${liveRuns(total)} ${total === 1 ? "is an agent run" : "are agent runs"}.`;
  if (filters.resource !== "all")
    return `Live runs are left out by Top resource: the live list records no attribution (${liveRuns(total)} in scope).`;
  const page = matched > loaded ? ` · ${count(loaded)} on this page` : "";
  return sameLiveFilter(live.filter, { search: "", group: "all" })
    ? `${liveRuns(total)}${page}`
    : `${count(matched)} of ${liveRuns(total)} match across the whole history${page}`;
}

/**
 * What the saved half covers: its filters run in the browser over the saved runs loaded so
 * far, so the line says so whenever a filter is set. Null when saved runs are not shown.
 */
export function savedMatchLine({
  filters,
  matched,
  loaded,
  moreHistory,
}: {
  filters: RunsPageFilters;
  matched: number;
  loaded: number;
  moreHistory: boolean;
}): string | null {
  if (filters.source === "live") return null;
  const filtered =
    filters.query.trim() !== "" ||
    filters.group !== "all" ||
    filters.kind !== "all" ||
    filters.resource !== "all";
  if (!filtered) return null;
  return `${count(matched)} of ${count(loaded)} loaded saved runs match; saved-run filters apply to loaded runs only${
    moreHistory ? ", so load older saved runs to search further" : ""
  }.`;
}

/** True when the live half of the list is filtered by the worker, not left out entirely. */
const liveInView = (filters: RunsPageFilters) =>
  filters.source !== "saved" &&
  (filters.kind === "all" || filters.kind === LIVE_KIND) &&
  filters.resource === "all";

/** The empty list's explanation, naming which store was searched how far. */
export function noMatchDetail(
  live: LiveRunsResult,
  filters: RunsPageFilters,
  savedShown: boolean,
): string {
  const liveSearched =
    liveInView(filters) &&
    live.status === "ready" &&
    live.counts !== null &&
    live.counts.matched === 0;
  const saved =
    savedShown && filters.source !== "live"
      ? "Saved-run filters apply to the saved runs loaded so far; load older saved runs or clear a filter."
      : "Clear a filter to see runs.";
  return liveSearched
    ? `No live run matches across the whole history. ${saved}`
    : saved;
}
