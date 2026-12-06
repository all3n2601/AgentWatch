"use client";

import * as React from "react";
import Link from "next/link";
import { Ban, Building2, CircleCheck, Search, ShieldCheck } from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect } from "@/components/ui/filter-select";
import { StatusBadge } from "@/components/ui/status-badge";
import { EmptyState } from "@/components/widgets/state-views";
import {
  ALL_FILTER,
  DEFAULT_USER_FILTERS,
  ROLE_LABEL,
  STATUS_LABEL,
  filterUsers,
  filtersActive,
  pageOfUsers,
  type FilterOption,
  type UserFilters,
  type UserListRow,
} from "@/lib/admin-users-view";
import { plural } from "@/lib/analysis-format";
import { formatKeyTime } from "@/lib/own-keys";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "../table-region";

const MAX_QUERY_LENGTH = 200;
const FILTER_CLASS = "w-full min-w-0 md:w-auto md:min-w-44 md:flex-none";

const ROLE_OPTIONS: FilterOption[] = [
  { value: ALL_FILTER, label: "All roles" },
  ...Object.entries(ROLE_LABEL).map(([value, label]) => ({ value, label })),
];
const STATUS_OPTIONS: FilterOption[] = [
  { value: ALL_FILTER, label: "All statuses" },
  ...Object.entries(STATUS_LABEL).map(([value, label]) => ({ value, label })),
];

const isRoleFilter = (value: string): value is UserFilters["role"] =>
  ROLE_OPTIONS.some((option) => option.value === value);
const isStatusFilter = (value: string): value is UserFilters["status"] =>
  STATUS_OPTIONS.some((option) => option.value === value);

type BrowserState = { filters: UserFilters; page: number };

/**
 * Every user with a search box, enterprise, role and status filters and 25 rows per page. The
 * rows come from the server in full; filtering and paging are derived here, and a change to a
 * filter returns to the first page. Read only: deactivation and password reset stay on each
 * enterprise's page, which every row links to.
 */
export function UsersBrowser({
  rows,
  enterpriseOptions,
}: {
  rows: readonly UserListRow[];
  enterpriseOptions: readonly FilterOption[];
}) {
  const [state, setState] = React.useState<BrowserState>({
    filters: DEFAULT_USER_FILTERS,
    page: 0,
  });
  const searchId = React.useId();
  const { filters } = state;

  const matches = React.useMemo(
    () => filterUsers(rows, filters),
    [rows, filters],
  );
  const shown = pageOfUsers(matches, state.page);
  const narrowed = filtersActive(filters);

  const update = (patch: Partial<UserFilters>) =>
    setState({ filters: { ...filters, ...patch }, page: 0 });
  const goToPage = (page: number) => setState({ filters, page });

  return (
    <div className="space-y-3">
      <div
        role="search"
        aria-label="Filter users"
        className="grid grid-cols-2 items-center gap-2 md:flex md:flex-wrap"
      >
        <div className="relative col-span-2 min-w-0 md:max-w-sm md:flex-1">
          <label htmlFor={searchId} className="sr-only">
            Search users by email
          </label>
          <Search
            className="pointer-events-none absolute top-1/2 left-4 size-5 -translate-y-1/2 text-ink-muted"
            aria-hidden
          />
          <input
            id={searchId}
            type="search"
            value={filters.query}
            maxLength={MAX_QUERY_LENGTH}
            onChange={(event) => update({ query: event.target.value })}
            placeholder="Search by email…"
            className="glass-raised h-12 w-full rounded-2xl pr-4 pl-12 text-[15px] text-ink outline-none placeholder:text-ink-subtle focus-visible:ring-[3px] focus-visible:ring-brand/40"
          />
        </div>
        <FilterSelect
          caption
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
          caption
          label="Role"
          icon={ShieldCheck}
          value={filters.role}
          onValueChange={(role) => isRoleFilter(role) && update({ role })}
          options={ROLE_OPTIONS}
          className={FILTER_CLASS}
        />
        <FilterSelect
          caption
          label="Status"
          icon={CircleCheck}
          value={filters.status}
          onValueChange={(status) =>
            isStatusFilter(status) && update({ status })
          }
          options={STATUS_OPTIONS}
          className={FILTER_CLASS}
        />
      </div>

      <p role="status" className="text-sm text-ink-muted tabular-nums">
        {narrowed
          ? `${matches.length} of ${plural(rows.length, "user")} match the filters`
          : plural(rows.length, "user")}
        {matches.length > 0 && ` · showing ${shown.first} to ${shown.last}`}
      </p>

      {matches.length === 0 ? (
        <EmptyState
          title="No users match these filters"
          detail="Change the search or a filter to see more of the platform's users."
          action={
            <Button
              variant="glass"
              size="pill"
              onClick={() =>
                setState({ filters: DEFAULT_USER_FILTERS, page: 0 })
              }
            >
              Clear filters
            </Button>
          }
        />
      ) : (
        <>
          <TableRegion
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
          <nav
            aria-label="User list pages"
            className="flex flex-wrap items-center gap-2"
          >
            <span className="text-sm text-ink-muted tabular-nums">
              Page {shown.page + 1} of {shown.pageCount}
            </span>
            <Button
              variant="glass"
              size="pill"
              disabled={shown.page === 0}
              onClick={() => goToPage(shown.page - 1)}
            >
              Previous
            </Button>
            <Button
              variant="glass"
              size="pill"
              disabled={shown.page >= shown.pageCount - 1}
              onClick={() => goToPage(shown.page + 1)}
            >
              Next
            </Button>
          </nav>
        </>
      )}
    </div>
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
        {active ? (
          <StatusBadge label="Active" tone="success" icon={CircleCheck} />
        ) : (
          <StatusBadge label="Deactivated" tone="danger" icon={Ban} />
        )}
      </td>
      <td className={WRAP_CELL_CLASS}>
        <time dateTime={row.createdAt}>{formatKeyTime(row.createdAt)}</time>
      </td>
      <td className={CELL_CLASS}>
        {row.enterpriseHref ? (
          <Button asChild variant="glass" size="pill">
            <Link
              href={row.enterpriseHref}
              aria-label={`Manage ${row.email} on the enterprise page`}
            >
              Manage
            </Link>
          </Button>
        ) : (
          <span className="text-ink-muted">Platform account</span>
        )}
      </td>
    </tr>
  );
}
