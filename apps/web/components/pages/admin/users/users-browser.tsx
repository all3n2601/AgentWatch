"use client";

import * as React from "react";
import Link from "next/link";
import { Ban, Building2, CircleCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { StatusBadge } from "@/components/ui/status-badge";
import { EmptyState } from "@/components/widgets/state-views";
import { DEFAULT_PAGE_SIZE, paginate } from "@/lib/admin-list-page";
import {
  ALL_FILTER,
  DEFAULT_USER_FILTERS,
  STATUS_LABEL,
  USER_SORT_LABEL,
  filterUsers,
  filtersActive,
  sortUsers,
  type FilterOption,
  type UserFilters,
  type UserListRow,
  type UserSort,
  type UsersTotals,
} from "@/lib/admin-users-view";
import { plural } from "@/lib/analysis-format";
import { formatKeyTime } from "@/lib/own-keys";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "../table-region";
import { CardGrid, EntityCard } from "../list/entity-card";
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
} from "../list/list-controls";

const MAX_QUERY_LENGTH = 200;
const FILTER_CLASS = "w-full min-w-0 md:w-auto md:min-w-40 md:flex-none";

const STATUS_OPTIONS: FilterOption[] = [
  { value: ALL_FILTER, label: "All statuses" },
  ...Object.entries(STATUS_LABEL).map(([value, label]) => ({ value, label })),
];
const SORT_OPTIONS = (
  Object.entries(USER_SORT_LABEL) as [UserSort, string][]
).map(([value, label]) => ({ value, label }));

const isStatusFilter = (value: string): value is UserFilters["status"] =>
  STATUS_OPTIONS.some((option) => option.value === value);

type BrowserState = {
  filters: UserFilters;
  sort: UserSort;
  page: number;
  pageSize: number;
  view: ListView;
};

/**
 * Every user with tabs for their role, a search box, enterprise and status filters, a sort, a
 * table or cards view and a pager. The rows come from the server in full; filtering, sorting and
 * paging are derived here, and a change to a filter returns to the first page. Read only:
 * deactivation and password reset stay on each enterprise's page, which every row links to.
 */
export function UsersBrowser({
  rows,
  totals,
  enterpriseOptions,
}: {
  rows: readonly UserListRow[];
  totals: UsersTotals;
  enterpriseOptions: readonly FilterOption[];
}) {
  const [state, setState] = React.useState<BrowserState>({
    filters: DEFAULT_USER_FILTERS,
    sort: "enterprise",
    page: 0,
    pageSize: DEFAULT_PAGE_SIZE,
    view: "table",
  });
  const { filters, view } = state;

  const matches = React.useMemo(
    () => sortUsers(filterUsers(rows, filters), state.sort),
    [rows, filters, state.sort],
  );
  const shown = paginate(matches, state.page, state.pageSize);
  const narrowed = filtersActive(filters);

  const update = (patch: Partial<UserFilters>) =>
    setState({ ...state, filters: { ...filters, ...patch }, page: 0 });
  const tabs: ListTab<UserFilters["role"]>[] = [
    { value: ALL_FILTER, label: "All", count: totals.total },
    { value: "enterprise_member", label: "Members", count: totals.members },
    {
      value: "platform_admin",
      label: "Platform admins",
      count: totals.platformAdmins,
    },
  ];

  return (
    <ListTabs
      label="User role"
      tabs={tabs}
      value={filters.role}
      onValueChange={(role) => update({ role })}
    >
      <ListToolbar
        label="Filter users"
        controls={
          <>
            <SearchBox
              label="Search users by email"
              placeholder="Search by email…"
              value={filters.query}
              maxLength={MAX_QUERY_LENGTH}
              onChange={(query) => update({ query })}
              className="col-span-2 md:max-w-sm md:flex-1"
            />
            <FilterSelect
              compact
              label="Enterprise"
              icon={Building2}
              value={filters.enterprise}
              onValueChange={(enterprise) => update({ enterprise })}
              options={[
                { value: ALL_FILTER, label: "All enterprises" },
                ...enterpriseOptions,
              ]}
              className={FILTER_CLASS}
            />
            <FilterSelect
              compact
              label="Status"
              icon={CircleCheck}
              value={filters.status}
              onValueChange={(status) =>
                isStatusFilter(status) && update({ status })
              }
              options={STATUS_OPTIONS}
              className={FILTER_CLASS}
            />
            <SortSelect
              value={state.sort}
              options={SORT_OPTIONS}
              onValueChange={(sort) => setState({ ...state, sort, page: 0 })}
            />
          </>
        }
        quickFilters={
          <QuickFilter
            label="Deactivated"
            count={totals.deactivated}
            pressed={filters.status === "deactivated"}
            onPressedChange={(on) =>
              update({ status: on ? "deactivated" : ALL_FILTER })
            }
          />
        }
        status={
          narrowed
            ? `${matches.length} of ${plural(rows.length, "user")} match the filters`
            : plural(rows.length, "user")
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
          title="No users match these filters"
          detail="Change the search or a filter to see more of the platform's users."
          action={
            <Button
              variant="glass"
              size="pill"
              onClick={() =>
                setState({ ...state, filters: DEFAULT_USER_FILTERS, page: 0 })
              }
            >
              Clear filters
            </Button>
          }
        />
      ) : view === "table" ? (
        <TableRegion
          fill
          label="Users table"
          caption="Every user with their enterprise, role and status"
        >
          <thead>
            <tr>
              <th scope="col">Email</th>
              <th scope="col">Enterprise</th>
              <th scope="col">Role</th>
              <th scope="col">Status</th>
              <th scope="col">Created</th>
              <th scope="col">Manage</th>
            </tr>
          </thead>
          <tbody>
            {shown.rows.map((row) => (
              <UserRowView key={row.userId} row={row} />
            ))}
          </tbody>
        </TableRegion>
      ) : (
        <ListBody label="User cards, scrolls">
          <CardGrid label="User cards">
            {shown.rows.map((row) => (
              <li key={row.userId}>
                <UserCard row={row} />
              </li>
            ))}
          </CardGrid>
        </ListBody>
      )}

      <ListFooter
        noun="users"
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

function StatusPill({ active }: { active: boolean }) {
  return active ? (
    <StatusBadge label="Active" tone="success" icon={CircleCheck} />
  ) : (
    <StatusBadge label="Deactivated" tone="danger" icon={Ban} />
  );
}

function ManageLink({ row }: { row: UserListRow }) {
  return row.enterpriseHref ? (
    <Button asChild variant="glass" size="pill">
      <Link
        href={row.enterpriseHref}
        aria-label={`Manage ${row.email} on the enterprise page`}
      >
        Manage
      </Link>
    </Button>
  ) : (
    <span className="text-sm text-ink-muted">Platform account</span>
  );
}

function UserCard({ row }: { row: UserListRow }) {
  const active = row.status === "active";
  return (
    <EntityCard
      avatar={row.email.slice(0, 2).toUpperCase()}
      title={row.email}
      subtitle={row.roleLabel}
      badge={<StatusPill active={active} />}
      stats={[
        { label: "Enterprise", value: row.enterpriseName },
        {
          label: "Created",
          value: (
            <time dateTime={row.createdAt}>{formatKeyTime(row.createdAt)}</time>
          ),
        },
      ]}
      muted={!active}
      action={<ManageLink row={row} />}
    />
  );
}

function UserRowView({ row }: { row: UserListRow }) {
  const active = row.status === "active";
  return (
    <tr data-status={row.status}>
      <RowHeader className={active ? undefined : "text-ink-muted"}>
        {row.email}
      </RowHeader>
      <td className={WRAP_CELL_CLASS}>
        {row.enterpriseHref ? (
          <Link
            href={row.enterpriseHref}
            className="inline-flex min-h-11 items-center font-medium text-brand-ink underline underline-offset-2"
          >
            {row.enterpriseName}
          </Link>
        ) : (
          row.enterpriseName
        )}
      </td>
      <td className={CELL_CLASS}>{row.roleLabel}</td>
      <td className={CELL_CLASS}>
        <StatusPill active={active} />
      </td>
      <td className={WRAP_CELL_CLASS}>
        <time dateTime={row.createdAt}>{formatKeyTime(row.createdAt)}</time>
      </td>
      <td className={CELL_CLASS}>
        <ManageLink row={row} />
      </td>
    </tr>
  );
}
