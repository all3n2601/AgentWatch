import type { AdminKeyRow, AdminKeysData } from "./admin-keys-data";
import { MS_PER_DAY, durationWords } from "./analysis-format";

// What the platform-admin SDK keys page shows, derived from the loaded keys. Staleness is
// judged against `asOf`, which the server passes in, so the same rows read the same on the
// server and in the browser and a test can fix the clock. The worker has no stale-key rule of
// its own; the threshold is named here.

/** An active key last used at least this long ago, or never used, is flagged stale. */
export const STALE_AFTER_DAYS = 30;
export const KEYS_PAGE_SIZE = 25;
export const MAX_KEY_QUERY_LENGTH = 100;

export type KeyStatusFilter = "all" | "active" | "revoked" | "stale";

export type AdminKeyView = AdminKeyRow & {
  revoked: boolean;
  /** An active key the worker has never seen used. Revoked keys are not flagged. */
  neverUsed: boolean;
  /** An active key last used at least `STALE_AFTER_DAYS` ago; a never-used key is `neverUsed`. */
  idle: boolean;
  /** Never used or idle: the flag the Stale filter selects. */
  stale: boolean;
  /** "3 days ago" for a key that has been used; null when it has never been used. */
  lastUsedAgo: string | null;
  /** Creator in words: the email, "Not recorded" (no creator), or "Unknown" (not resolvable). */
  creatorLabel: string;
};

export type KeyTotals = {
  active: number;
  /** Active keys never used. */
  neverUsed: number;
  /** Active keys that were used, the last time `STALE_AFTER_DAYS` or more ago. */
  idle: number;
  /** `neverUsed + idle`. */
  stale: number;
  revoked: number;
};

export type EnterpriseOption = { enterpriseId: string; name: string };

export type AdminKeysView = {
  /** Sorted by enterprise name, then newest first. */
  rows: AdminKeyView[];
  /** Totals cover only the enterprises whose keys were read. */
  totals: KeyTotals;
  /** Enterprises that have at least one key, for the filter. */
  enterprises: EnterpriseOption[];
  unreadable: AdminKeysData["unreadable"];
  creatorsResolved: boolean;
};

const byText = (a: string, b: string) =>
  a.localeCompare(b, "en", { sensitivity: "base" });

function creatorLabel(row: AdminKeyRow): string {
  if (row.createdByEmail) return row.createdByEmail;
  return row.createdBy === null ? "Not recorded" : "Unknown";
}

function toView(row: AdminKeyRow, asOfMs: number): AdminKeyView {
  const revoked = row.revokedAt !== null;
  const lastUsedMs =
    row.lastUsedAt === null ? null : Date.parse(row.lastUsedAt);
  const usedAgeMs = lastUsedMs === null ? null : asOfMs - lastUsedMs;
  const neverUsed = !revoked && row.lastUsedAt === null;
  // A last-used time in the future (clock skew) is never idle.
  const idle =
    !revoked &&
    usedAgeMs !== null &&
    usedAgeMs >= STALE_AFTER_DAYS * MS_PER_DAY;
  return {
    ...row,
    revoked,
    neverUsed,
    idle,
    stale: neverUsed || idle,
    lastUsedAgo:
      usedAgeMs === null || Number.isNaN(usedAgeMs)
        ? null
        : `${durationWords(Math.max(0, usedAgeMs))} ago`,
    creatorLabel: creatorLabel(row),
  };
}

function newestFirst(a: AdminKeyView, b: AdminKeyView) {
  return Date.parse(b.createdAt) - Date.parse(a.createdAt);
}

export function adminKeysView(
  data: AdminKeysData,
  asOf: string,
): AdminKeysView {
  const asOfMs = Date.parse(asOf);
  const rows = data.keys
    .map((row) => toView(row, asOfMs))
    .sort(
      (a, b) =>
        byText(a.enterpriseName, b.enterpriseName) ||
        a.enterpriseId.localeCompare(b.enterpriseId) ||
        newestFirst(a, b),
    );
  const totals: KeyTotals = {
    active: 0,
    neverUsed: 0,
    idle: 0,
    stale: 0,
    revoked: 0,
  };
  const enterprises = new Map<string, EnterpriseOption>();
  for (const row of rows) {
    if (row.revoked) totals.revoked += 1;
    else totals.active += 1;
    if (row.neverUsed) totals.neverUsed += 1;
    if (row.idle) totals.idle += 1;
    if (row.stale) totals.stale += 1;
    enterprises.set(row.enterpriseId, {
      enterpriseId: row.enterpriseId,
      name: row.enterpriseName,
    });
  }
  return {
    rows,
    totals,
    enterprises: [...enterprises.values()],
    unreadable: [...data.unreadable].sort((a, b) => byText(a.name, b.name)),
    creatorsResolved: data.creatorsResolved,
  };
}

export type KeySort = "enterprise" | "newest" | "last_used" | "name";

export const KEY_SORT_LABEL: Record<KeySort, string> = {
  enterprise: "Enterprise, then newest",
  newest: "Newest first",
  last_used: "Used most recently",
  name: "Name A to Z",
};

const lastUsedMs = (row: AdminKeyView) =>
  row.lastUsedAt === null ? -Infinity : Date.parse(row.lastUsedAt);

/** `rows` in the chosen order. "enterprise" is the order `adminKeysView` already returns. */
export function sortKeyRows(
  rows: readonly AdminKeyView[],
  sort: KeySort,
): AdminKeyView[] {
  const ordered = [...rows];
  const tie = (a: AdminKeyView, b: AdminKeyView) =>
    byText(a.enterpriseName, b.enterpriseName) ||
    a.enterpriseId.localeCompare(b.enterpriseId) ||
    newestFirst(a, b);
  if (sort === "newest")
    return ordered.sort((a, b) => newestFirst(a, b) || tie(a, b));
  if (sort === "name")
    return ordered.sort((a, b) => byText(a.name, b.name) || tie(a, b));
  if (sort === "last_used")
    // A key never used has no time and sorts last.
    return ordered.sort((a, b) => {
      const first = lastUsedMs(a);
      const second = lastUsedMs(b);
      if (first === second) return tie(a, b);
      return second > first ? 1 : -1;
    });
  return ordered.sort(tie);
}

export type KeyFilters = {
  query: string;
  /** An enterprise id, or "all". */
  enterpriseId: string;
  status: KeyStatusFilter;
};

export const DEFAULT_KEY_FILTERS: KeyFilters = {
  query: "",
  enterpriseId: "all",
  status: "all",
};

const STATUS_MATCH: Record<KeyStatusFilter, (row: AdminKeyView) => boolean> = {
  all: () => true,
  active: (row) => !row.revoked,
  revoked: (row) => row.revoked,
  stale: (row) => row.stale,
};

/** Rows matching the search (name or visible prefix, ignoring case) and both filters. */
export function filterKeyRows(
  rows: readonly AdminKeyView[],
  filters: KeyFilters,
): AdminKeyView[] {
  const query = filters.query
    .slice(0, MAX_KEY_QUERY_LENGTH)
    .trim()
    .toLowerCase();
  return rows.filter(
    (row) =>
      STATUS_MATCH[filters.status](row) &&
      (filters.enterpriseId === "all" ||
        row.enterpriseId === filters.enterpriseId) &&
      (query === "" ||
        row.name.toLowerCase().includes(query) ||
        row.visiblePrefix.toLowerCase().includes(query)),
  );
}

export type KeyPage = {
  rows: AdminKeyView[];
  /** The page shown, zero-based, clamped into range. */
  page: number;
  pageCount: number;
  /** One-based positions of the first and last row shown; 0 and 0 when there are none. */
  from: number;
  to: number;
};

export function pageOfKeys(
  rows: readonly AdminKeyView[],
  requestedPage: number,
  pageSize: number = KEYS_PAGE_SIZE,
): KeyPage {
  const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(Math.max(0, requestedPage), pageCount - 1);
  const start = page * pageSize;
  const shown = rows.slice(start, start + pageSize);
  return {
    rows: shown,
    page,
    pageCount,
    from: shown.length === 0 ? 0 : start + 1,
    to: start + shown.length,
  };
}
