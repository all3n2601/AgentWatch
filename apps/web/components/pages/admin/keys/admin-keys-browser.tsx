"use client";

import * as React from "react";
import Link from "next/link";
import { Ban, CircleCheck, KeyRound, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { StatusBadge } from "@/components/ui/status-badge";
import { EmptyState } from "@/components/widgets/state-views";
import { DEFAULT_PAGE_SIZE, paginate } from "@/lib/admin-list-page";
import {
  DEFAULT_KEY_FILTERS,
  KEY_SORT_LABEL,
  MAX_KEY_QUERY_LENGTH,
  STALE_AFTER_DAYS,
  filterKeyRows,
  sortKeyRows,
  type AdminKeyView,
  type EnterpriseOption,
  type KeyFilters,
  type KeySort,
  type KeyStatusFilter,
  type KeyTotals,
} from "@/lib/admin-keys-view";
import { formatKeyTime } from "@/lib/own-keys";
import { routes } from "@/lib/routes";
import { CardGrid, EntityCard } from "../list/entity-card";
import {
  ListBody,
  ListFooter,
  ListTabs,
  ListToolbar,
  SearchBox,
  SortSelect,
  ViewToggle,
  type ListTab,
  type ListView,
} from "../list/list-controls";
import { AdminKeysTable } from "./admin-keys-table";

const SORT_OPTIONS = (
  Object.entries(KEY_SORT_LABEL) as [KeySort, string][]
).map(([value, label]) => ({ value, label }));

type BrowserState = {
  filters: KeyFilters;
  sort: KeySort;
  page: number;
  pageSize: number;
  view: ListView;
};

function KeyCard({ row }: { row: AdminKeyView }) {
  return (
    <EntityCard
      avatar={<KeyRound className="size-6" aria-hidden />}
      title={row.name}
      subtitle={<span className="font-mono">{row.visiblePrefix}</span>}
      badge={
        row.revoked ? (
          <StatusBadge label="Revoked" tone="danger" icon={Ban} />
        ) : (
          <>
            <StatusBadge label="Active" tone="success" icon={CircleCheck} />
            {row.stale && (
              <StatusBadge
                label={
                  row.neverUsed
                    ? "Stale: never used"
                    : `Stale: ${STALE_AFTER_DAYS}+ days`
                }
                tone="warning"
                icon={TriangleAlert}
              />
            )}
          </>
        )
      }
      stats={[
        { label: "Enterprise", value: row.enterpriseName },
        { label: "Created by", value: row.creatorLabel },
        {
          label: "Last used",
          value: row.lastUsedAgo ?? "Never used",
        },
      ]}
      footer={
        <span>
          Created{" "}
          <time dateTime={row.createdAt}>{formatKeyTime(row.createdAt)}</time>
        </span>
      }
      muted={row.revoked}
      action={
        <Button asChild variant="glass" size="pill">
          <Link
            href={routes.adminEnterprise(row.enterpriseId)}
            aria-label={`Manage key ${row.name} in ${row.enterpriseName}`}
          >
            Manage
          </Link>
        </Button>
      }
    />
  );
}

/**
 * Tabs for the key's status, search, an enterprise filter, a sort, a table or cards view and a
 * pager over the loaded keys. Everything is derived from the filters and the requested page, so
 * a changed filter cannot leave a page past the end.
 */
export function AdminKeysBrowser({
  rows,
  totals,
  enterprises,
}: {
  rows: readonly AdminKeyView[];
  totals: KeyTotals;
  enterprises: readonly EnterpriseOption[];
}) {
  const [state, setState] = React.useState<BrowserState>({
    filters: DEFAULT_KEY_FILTERS,
    sort: "enterprise",
    page: 0,
    pageSize: DEFAULT_PAGE_SIZE,
    view: "table",
  });
  const { filters, view } = state;

  const matching = React.useMemo(
    () => sortKeyRows(filterKeyRows(rows, filters), state.sort),
    [rows, filters, state.sort],
  );
  const shown = paginate(matching, state.page, state.pageSize);
  const filtered = matching.length !== rows.length;

  const change = (patch: Partial<KeyFilters>) =>
    setState({ ...state, filters: { ...filters, ...patch }, page: 0 });
  const tabs: ListTab<KeyStatusFilter>[] = [
    { value: "all", label: "All", count: rows.length },
    { value: "active", label: "Active", count: totals.active },
    { value: "stale", label: "Stale", count: totals.stale },
    { value: "revoked", label: "Revoked", count: totals.revoked },
  ];
  const enterpriseOptions = [
    { value: "all", label: "All enterprises" },
    ...enterprises.map((enterprise) => ({
      value: enterprise.enterpriseId,
      label: enterprise.name,
    })),
  ];

  return (
    <ListTabs
      label="Key status"
      tabs={tabs}
      value={filters.status}
      onValueChange={(status) => change({ status })}
    >
      <ListToolbar
        label="Filter SDK keys"
        controls={
          <>
            <SearchBox
              label="Search keys by name or prefix"
              placeholder="Search by key name or prefix…"
              value={filters.query}
              maxLength={MAX_KEY_QUERY_LENGTH}
              onChange={(query) => change({ query })}
              className="col-span-2 md:max-w-sm md:flex-1"
            />
            <FilterSelect
              label="Enterprise"
              compact
              value={filters.enterpriseId}
              onValueChange={(enterpriseId) => change({ enterpriseId })}
              options={enterpriseOptions}
              className="w-full md:w-auto"
            />
            <SortSelect
              value={state.sort}
              options={SORT_OPTIONS}
              onValueChange={(sort) => setState({ ...state, sort, page: 0 })}
            />
          </>
        }
        status={
          matching.length === 0
            ? "No keys match."
            : `${matching.length} ${matching.length === 1 ? "key" : "keys"}${filtered ? ` of ${rows.length}` : ""} ${filtered ? "match the filters" : "in all"}`
        }
        view={
          <ViewToggle
            value={view}
            onValueChange={(next) => setState({ ...state, view: next })}
          />
        }
      />

      {matching.length === 0 ? (
        <EmptyState
          title="No keys match these filters"
          detail="Change the search or the filters to see more keys."
          action={
            <Button
              type="button"
              variant="glass"
              size="pill"
              onClick={() =>
                setState({ ...state, filters: DEFAULT_KEY_FILTERS, page: 0 })
              }
            >
              Clear filters
            </Button>
          }
        />
      ) : view === "table" ? (
        <AdminKeysTable rows={shown.rows} />
      ) : (
        <ListBody label="SDK key cards, scrolls">
          <CardGrid label="SDK key cards">
            {shown.rows.map((row) => (
              <li key={row.keyId}>
                <KeyCard row={row} />
              </li>
            ))}
          </CardGrid>
        </ListBody>
      )}

      <ListFooter
        noun="keys"
        page={shown}
        pageSize={state.pageSize}
        onPageChange={(page) => setState({ ...state, page })}
        onPageSizeChange={(pageSize) =>
          setState({ ...state, pageSize, page: 0 })
        }
      />
    </ListTabs>
  );
}
