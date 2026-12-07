import type { EnterpriseRow } from "./admin-data";
import { MS_PER_DAY, durationWords } from "./analysis-format";

// The Enterprises page's view model, kept pure so the totals, filters and sorting are tested
// without rendering. "Recording" is judged from each enterprise's last recorded run against
// `asOf`, which the server passes in so the server and the browser read the same.

/** An enterprise whose last run is newer than this is recording. */
export const RECORDING_WINDOW_DAYS = 7;
export const MAX_ENTERPRISE_QUERY_LENGTH = 100;

export type EnterpriseTab = "all" | EnterpriseRow["status"];
export type EnterpriseSort = "name" | "newest" | "runs" | "recent";

export const ENTERPRISE_SORT_LABEL: Record<EnterpriseSort, string> = {
  name: "Name A to Z",
  newest: "Newest first",
  runs: "Most runs",
  recent: "Recorded most recently",
};

export type EnterpriseListRow = EnterpriseRow & {
  /** Recorded a run inside the window; false for no run at all. */
  recording: boolean;
  /** "3 days ago"; null when the enterprise has no recorded run. */
  lastRecordedAgo: string | null;
  /** "2 days ago"; when the enterprise was created. */
  createdAgo: string;
};

export type EnterpriseListTotals = {
  total: number;
  active: number;
  suspended: number;
  /** Active or not, with a run inside the window. */
  recording: number;
  /** Has run before, but not inside the window. */
  quiet: number;
  /** No run recorded at all. */
  neverRecorded: number;
  /** No active SDK key, so nothing can record. */
  withoutKeys: number;
};

export function enterpriseListRows(
  rows: readonly EnterpriseRow[],
  asOf: string,
): EnterpriseListRow[] {
  const asOfMs = Date.parse(asOf);
  const ago = (iso: string) => {
    const ageMs = asOfMs - Date.parse(iso);
    return Number.isFinite(ageMs)
      ? `${durationWords(Math.max(0, ageMs))} ago`
      : null;
  };
  return rows.map((row) => {
    const lastMs = row.lastRunAt === null ? null : Date.parse(row.lastRunAt);
    return {
      ...row,
      recording:
        lastMs !== null &&
        Number.isFinite(lastMs) &&
        asOfMs - lastMs < RECORDING_WINDOW_DAYS * MS_PER_DAY,
      lastRecordedAgo: row.lastRunAt === null ? null : ago(row.lastRunAt),
      createdAgo: ago(row.createdAt) ?? "a while ago",
    };
  });
}

export function enterpriseListTotals(
  rows: readonly EnterpriseListRow[],
): EnterpriseListTotals {
  const count = (test: (row: EnterpriseListRow) => boolean) =>
    rows.filter(test).length;
  const neverRecorded = count((row) => row.lastRunAt === null);
  const recording = count((row) => row.recording);
  return {
    total: rows.length,
    active: count((row) => row.status === "active"),
    suspended: count((row) => row.status === "suspended"),
    recording,
    quiet: rows.length - recording - neverRecorded,
    neverRecorded,
    withoutKeys: count((row) => row.activeKeyCount === 0),
  };
}

export type EnterpriseFilters = {
  /** Matched anywhere in the name or slug, ignoring case and surrounding spaces. */
  query: string;
  tab: EnterpriseTab;
  /** Only enterprises with no recorded run. */
  neverRecorded: boolean;
  /** Only enterprises with no active SDK key. */
  withoutKeys: boolean;
  sort: EnterpriseSort;
};

export const DEFAULT_ENTERPRISE_FILTERS: EnterpriseFilters = {
  query: "",
  tab: "all",
  neverRecorded: false,
  withoutKeys: false,
  sort: "name",
};

export const enterpriseFiltersActive = (filters: EnterpriseFilters) =>
  filters.query.trim() !== "" ||
  filters.tab !== "all" ||
  filters.neverRecorded ||
  filters.withoutKeys;

const byText = (a: string, b: string) =>
  a.localeCompare(b, "en", { sensitivity: "base" });
const byName = (a: EnterpriseListRow, b: EnterpriseListRow) =>
  byText(a.name, b.name) || a.enterpriseId.localeCompare(b.enterpriseId);
const time = (iso: string | null) =>
  iso === null ? -Infinity : Date.parse(iso);

const SORTS: Record<
  EnterpriseSort,
  (a: EnterpriseListRow, b: EnterpriseListRow) => number
> = {
  name: byName,
  newest: (a, b) => time(b.createdAt) - time(a.createdAt) || byName(a, b),
  runs: (a, b) => b.runCount - a.runCount || byName(a, b),
  // An enterprise that never recorded has no time and sorts last.
  recent: (a, b) => {
    const first = time(a.lastRunAt);
    const second = time(b.lastRunAt);
    if (first === second) return byName(a, b);
    return second > first ? 1 : -1;
  },
};

/** The rows that match the search, tab and chips, in the chosen order. */
export function filterEnterprises(
  rows: readonly EnterpriseListRow[],
  filters: EnterpriseFilters,
): EnterpriseListRow[] {
  const query = filters.query
    .slice(0, MAX_ENTERPRISE_QUERY_LENGTH)
    .trim()
    .toLowerCase();
  return rows
    .filter(
      (row) =>
        (filters.tab === "all" || row.status === filters.tab) &&
        (!filters.neverRecorded || row.lastRunAt === null) &&
        (!filters.withoutKeys || row.activeKeyCount === 0) &&
        (query === "" ||
          row.name.toLowerCase().includes(query) ||
          row.slug.toLowerCase().includes(query)),
    )
    .sort(SORTS[filters.sort]);
}

/** Up to two capitals for a name's avatar: "Birch Labs" is "BL", "Acme" is "AC". */
export function nameInitials(name: string): string {
  const words = name.split(/[^\p{L}\p{N}]+/u).filter(Boolean);
  const letters =
    words.length >= 2
      ? `${words[0][0]}${words[1][0]}`
      : (words[0] ?? "").slice(0, 2);
  return letters === "" ? "–" : letters.toUpperCase();
}
