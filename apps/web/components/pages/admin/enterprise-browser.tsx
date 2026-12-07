"use client";

import * as React from "react";
import Link from "next/link";
import { CircleCheck, PauseCircle } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { EmptyState } from "@/components/widgets/state-views";
import {
  DEFAULT_ENTERPRISE_FILTERS,
  ENTERPRISE_SORT_LABEL,
  MAX_ENTERPRISE_QUERY_LENGTH,
  enterpriseFiltersActive,
  filterEnterprises,
  nameInitials,
  type EnterpriseFilters,
  type EnterpriseListRow,
  type EnterpriseListTotals,
  type EnterpriseSort,
  type EnterpriseTab,
} from "@/lib/admin-enterprise-list-view";
import { DEFAULT_PAGE_SIZE, paginate } from "@/lib/admin-list-page";
import { formatCount, plural } from "@/lib/analysis-format";
import { routes } from "@/lib/routes";
import { CardGrid, EntityCard } from "./list/entity-card";
import {
  ListBody,
  ListFooter,
  ListTabs,
  ListToolbar,
  QuickFilter,
  SearchBox,
  SortSelect,
  ViewToggle,
  type ListTab,
  type ListView,
} from "./list/list-controls";
import { EnterpriseTable } from "./enterprise-table";

const SORT_OPTIONS = (
  Object.entries(ENTERPRISE_SORT_LABEL) as [EnterpriseSort, string][]
).map(([value, label]) => ({ value, label }));

function StatusPill({ status }: { status: EnterpriseListRow["status"] }) {
  return status === "active" ? (
    <StatusBadge label="Active" tone="success" icon={CircleCheck} />
  ) : (
    <StatusBadge label="Suspended" tone="warning" icon={PauseCircle} />
  );
}

function EnterpriseCard({ row }: { row: EnterpriseListRow }) {
  return (
    <EntityCard
      avatar={nameInitials(row.name)}
      title={row.name}
      subtitle={<span className="font-mono">{row.slug}</span>}
      badge={<StatusPill status={row.status} />}
      stats={[
        { label: "Users", value: formatCount(row.userCount) },
        { label: "Active keys", value: formatCount(row.activeKeyCount) },
        { label: "Runs", value: formatCount(row.runCount) },
        {
          label: "GPUs (declared)",
          value:
            row.declaredGpuCount === null
              ? "not declared"
              : formatCount(row.declaredGpuCount),
        },
      ]}
      footer={
        <span className="flex flex-wrap justify-between gap-x-3">
          <span>
            {row.lastRecordedAgo
              ? `Last recorded ${row.lastRecordedAgo}`
              : "No run recorded"}
          </span>
          <span>Created {row.createdAgo}</span>
        </span>
      }
      action={
        <Button asChild variant="glass" size="pill">
          <Link href={routes.adminEnterprise(row.enterpriseId)}>
            Open enterprise
            <span className="sr-only"> {row.name}</span>
          </Link>
        </Button>
      }
    />
  );
}

type BrowserState = {
  filters: EnterpriseFilters;
  page: number;
  pageSize: number;
  view: ListView;
};

/**
 * Every enterprise with tabs for its status, a search over name and slug, two quick filters, a
 * sort, a table or cards view and a pager. The rows come from the server in full; filtering,
 * sorting and paging are derived here, and a change to a filter returns to the first page.
 */
export function EnterpriseBrowser({
  rows,
  totals,
}: {
  rows: readonly EnterpriseListRow[];
  totals: EnterpriseListTotals;
}) {
  const [state, setState] = React.useState<BrowserState>({
    filters: DEFAULT_ENTERPRISE_FILTERS,
    page: 0,
    pageSize: DEFAULT_PAGE_SIZE,
    view: "table",
  });
  const { filters, view } = state;
  const matches = React.useMemo(
    () => filterEnterprises(rows, filters),
    [rows, filters],
  );
  const shown = paginate(matches, state.page, state.pageSize);
  const narrowed = enterpriseFiltersActive(filters);

  const update = (patch: Partial<EnterpriseFilters>) =>
    setState({ ...state, filters: { ...filters, ...patch }, page: 0 });
  const tabs: ListTab<EnterpriseTab>[] = [
    { value: "all", label: "All", count: totals.total },
    { value: "active", label: "Active", count: totals.active },
    { value: "suspended", label: "Suspended", count: totals.suspended },
  ];

  return (
    <ListTabs
      label="Enterprise status"
      tabs={tabs}
      value={filters.tab}
      onValueChange={(tab) => update({ tab })}
    >
      <ListToolbar
        label="Filter enterprises"
        controls={
          <>
            <SearchBox
              label="Search enterprises"
              placeholder="Search by name or slug…"
              value={filters.query}
              maxLength={MAX_ENTERPRISE_QUERY_LENGTH}
              onChange={(query) => update({ query })}
              className="col-span-2 md:max-w-sm md:flex-1"
            />
            <SortSelect
              value={filters.sort}
              options={SORT_OPTIONS}
              onValueChange={(sort) => update({ sort })}
            />
          </>
        }
        quickFilters={
          <>
            <QuickFilter
              label="Never recorded"
              count={totals.neverRecorded}
              pressed={filters.neverRecorded}
              onPressedChange={(neverRecorded) => update({ neverRecorded })}
            />
            <QuickFilter
              label="No active key"
              count={totals.withoutKeys}
              pressed={filters.withoutKeys}
              onPressedChange={(withoutKeys) => update({ withoutKeys })}
            />
          </>
        }
        status={
          narrowed
            ? `${matches.length} of ${plural(rows.length, "enterprise")} match the filters`
            : plural(rows.length, "enterprise")
        }
        view={
          <ViewToggle
            value={view}
            onValueChange={(next) => setState({ ...state, view: next })}
          />
        }
      />

      {matches.length === 0 ? (
        <EmptyState
          title="No enterprises match these filters"
          detail="Change the search, the tab or a quick filter to see more enterprises."
          action={
            <Button
              variant="glass"
              size="pill"
              onClick={() =>
                setState({
                  ...state,
                  filters: DEFAULT_ENTERPRISE_FILTERS,
                  page: 0,
                })
              }
            >
              Clear filters
            </Button>
          }
        />
      ) : view === "table" ? (
        <EnterpriseTable enterprises={shown.rows} />
      ) : (
        <ListBody label="Enterprise cards, scrolls">
          <CardGrid label="Enterprise cards">
            {shown.rows.map((row) => (
              <li key={row.enterpriseId}>
                <EnterpriseCard row={row} />
              </li>
            ))}
          </CardGrid>
        </ListBody>
      )}

      <ListFooter
        noun="enterprises"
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
