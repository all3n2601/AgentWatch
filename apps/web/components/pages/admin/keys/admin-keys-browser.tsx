"use client";

import * as React from "react";
import { Search } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { EmptyState } from "@/components/widgets/state-views";
import {
  DEFAULT_KEY_FILTERS,
  MAX_KEY_QUERY_LENGTH,
  filterKeyRows,
  pageOfKeys,
  type AdminKeyView,
  type EnterpriseOption,
  type KeyFilters,
  type KeyStatusFilter,
} from "@/lib/admin-keys-view";
import { formatCount } from "@/lib/analysis-format";
import { AdminKeysTable } from "./admin-keys-table";

const STATUS_OPTIONS: { value: KeyStatusFilter; label: string }[] = [
  { value: "all", label: "All statuses" },
  { value: "active", label: "Active" },
  { value: "revoked", label: "Revoked" },
  { value: "stale", label: "Stale" },
];

function isStatus(value: string): value is KeyStatusFilter {
  return STATUS_OPTIONS.some((option) => option.value === value);
}

/**
 * Search, filters and pages over the loaded keys. Everything is derived from the filters and
 * the requested page, so a changed filter cannot leave a page past the end.
 */
export function AdminKeysBrowser({
  rows,
  enterprises,
}: {
  rows: readonly AdminKeyView[];
  enterprises: readonly EnterpriseOption[];
}) {
  const searchId = React.useId();
  const [filters, setFilters] = React.useState<KeyFilters>(DEFAULT_KEY_FILTERS);
  const [requestedPage, setRequestedPage] = React.useState(0);

  const matching = React.useMemo(
    () => filterKeyRows(rows, filters),
    [rows, filters],
  );
  const view = pageOfKeys(matching, requestedPage);
  const filtered = matching.length !== rows.length;

  function change(next: Partial<KeyFilters>) {
    setFilters((current) => ({ ...current, ...next }));
    setRequestedPage(0);
  }

  const enterpriseOptions = [
    { value: "all", label: "All enterprises" },
    ...enterprises.map((enterprise) => ({
      value: enterprise.enterpriseId,
      label: enterprise.name,
    })),
  ];

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3">
        <div className="relative w-full min-w-0 sm:max-w-sm sm:flex-1">
          <label htmlFor={searchId} className="sr-only">
            Search keys by name or prefix
          </label>
          <Search
            className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-ink-muted"
            aria-hidden
          />
          <input
            id={searchId}
            type="search"
            value={filters.query}
            maxLength={MAX_KEY_QUERY_LENGTH}
            placeholder="Search by key name or prefix…"
            onChange={(event) => change({ query: event.target.value })}
            className="glass-raised h-14 w-full rounded-2xl pr-4 pl-12 text-[15px] text-ink outline-none placeholder:text-ink-subtle focus-visible:ring-[3px] focus-visible:ring-brand/40"
          />
        </div>
        <FilterSelect
          label="Enterprise"
          caption
          value={filters.enterpriseId}
          onValueChange={(enterpriseId) => change({ enterpriseId })}
          options={enterpriseOptions}
          className="w-full sm:w-auto"
        />
        <FilterSelect
          label="Status"
          caption
          value={filters.status}
          onValueChange={(status) => isStatus(status) && change({ status })}
          options={STATUS_OPTIONS}
          className="w-full sm:w-auto"
        />
      </div>

      <p
        role="status"
        aria-live="polite"
        className="text-[13px] text-ink-muted"
      >
        {matching.length === 0
          ? "No keys match."
          : `Showing ${formatCount(view.from)} to ${formatCount(view.to)} of ${formatCount(matching.length)} ${matching.length === 1 ? "key" : "keys"}${filtered ? ` (${formatCount(rows.length)} in all)` : ""}.`}
      </p>

      {matching.length === 0 ? (
        <EmptyState
          title="No keys match these filters"
          detail="Change the search or the filters to see more keys."
          action={
            <Button
              type="button"
              variant="glass"
              size="pill"
              onClick={() => {
                setFilters(DEFAULT_KEY_FILTERS);
                setRequestedPage(0);
              }}
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <AdminKeysTable rows={view.rows} />
      )}

      {view.pageCount > 1 && (
        <nav
          aria-label="SDK keys pages"
          className="flex flex-wrap items-center justify-between gap-3"
        >
          <Button
            type="button"
            variant="glass"
            size="pill"
            disabled={view.page === 0}
            onClick={() => setRequestedPage(view.page - 1)}
          >
            Previous
          </Button>
          <span className="text-sm text-ink-muted">
            Page {formatCount(view.page + 1)} of {formatCount(view.pageCount)}
          </span>
          <Button
            type="button"
            variant="glass"
            size="pill"
            disabled={view.page >= view.pageCount - 1}
            onClick={() => setRequestedPage(view.page + 1)}
          >
            Next
          </Button>
        </nav>
      )}
    </div>
  );
}
