import type { Route } from "next";
import type { AdminUsersData } from "./admin-users-data";
import type { Role } from "./identity-api";
import { routes } from "./routes";

// The Users page's view model, kept pure so the sorting, totals and filters are tested without
// rendering. Rows carry plain serializable fields: the table is a client component.

export const USERS_PAGE_SIZE = 25;
export const PLATFORM_GROUP = "Platform";
export const UNKNOWN_ENTERPRISE = "Unknown enterprise";

/** Filter value for the platform admins, who belong to no enterprise. */
export const PLATFORM_FILTER = "platform";
export const ALL_FILTER = "all";

export const ROLE_LABEL: Record<Role, string> = {
  platform_admin: "Platform admin",
  enterprise_member: "Member",
};
export type UserStatus = "active" | "deactivated";
export const STATUS_LABEL: Record<UserStatus, string> = {
  active: "Active",
  deactivated: "Deactivated",
};

export type UserListRow = {
  userId: string;
  email: string;
  role: Role;
  roleLabel: string;
  status: UserStatus;
  statusLabel: string;
  createdAt: string;
  /** Null for a platform admin. */
  enterpriseId: string | null;
  /** The enterprise's name, "Platform" for a platform admin or "Unknown enterprise". */
  enterpriseName: string;
  /** The enterprise's admin page; null for a platform admin, who has no such page. */
  enterpriseHref: Route | null;
};

export type UsersTotals = {
  total: number;
  active: number;
  deactivated: number;
  platformAdmins: number;
  members: number;
};

export type FilterOption = { value: string; label: string };

export type UsersView = {
  rows: UserListRow[];
  totals: UsersTotals;
  enterpriseOptions: FilterOption[];
};

const byText = (a: string, b: string) =>
  a.localeCompare(b, "en", { sensitivity: "base" });

const isPlatform = (row: UserListRow) => row.enterpriseId === null;

/** Platform admins first, then enterprises by name; within one, by email. Fully ordered. */
function compareRows(a: UserListRow, b: UserListRow): number {
  if (isPlatform(a) !== isPlatform(b)) return isPlatform(a) ? -1 : 1;
  return (
    byText(a.enterpriseName, b.enterpriseName) ||
    (a.enterpriseId ?? "").localeCompare(b.enterpriseId ?? "") ||
    byText(a.email, b.email) ||
    a.userId.localeCompare(b.userId)
  );
}

export function usersView(data: AdminUsersData): UsersView {
  const names = new Map(
    (data.enterprises ?? []).map((enterprise) => [
      enterprise.enterpriseId,
      enterprise.name,
    ]),
  );
  const rows = data.users
    .map((user): UserListRow => {
      const enterpriseId = user.enterprise_id;
      return {
        userId: user.user_id,
        email: user.email,
        role: user.role,
        roleLabel: ROLE_LABEL[user.role],
        status: user.status,
        statusLabel: STATUS_LABEL[user.status],
        createdAt: user.created_at,
        enterpriseId,
        enterpriseName:
          enterpriseId === null
            ? PLATFORM_GROUP
            : (names.get(enterpriseId) ?? UNKNOWN_ENTERPRISE),
        enterpriseHref:
          enterpriseId === null ? null : routes.adminEnterprise(enterpriseId),
      };
    })
    .sort(compareRows);

  const totals: UsersTotals = {
    total: rows.length,
    active: rows.filter((row) => row.status === "active").length,
    deactivated: rows.filter((row) => row.status === "deactivated").length,
    platformAdmins: rows.filter((row) => row.role === "platform_admin").length,
    members: rows.filter((row) => row.role === "enterprise_member").length,
  };

  // Only enterprises that have users: a filter that always matches nothing is no help. Two
  // unnamed enterprises would read the same, so an unnamed one carries its id's start.
  const options = new Map<string, string>();
  for (const row of rows) {
    const key = row.enterpriseId ?? PLATFORM_FILTER;
    if (options.has(key)) continue;
    options.set(
      key,
      row.enterpriseId !== null && row.enterpriseName === UNKNOWN_ENTERPRISE
        ? `${UNKNOWN_ENTERPRISE} ${row.enterpriseId.slice(0, 8)}`
        : row.enterpriseName,
    );
  }
  return {
    rows,
    totals,
    enterpriseOptions: [...options].map(([value, label]) => ({ value, label })),
  };
}

export type UserSort = "enterprise" | "email" | "newest";

export const USER_SORT_LABEL: Record<UserSort, string> = {
  enterprise: "Enterprise, then email",
  email: "Email A to Z",
  newest: "Newest first",
};

/** `rows` in the chosen order. "enterprise" is the order `usersView` already returns. */
export function sortUsers(
  rows: readonly UserListRow[],
  sort: UserSort,
): UserListRow[] {
  const ordered = [...rows];
  if (sort === "email")
    return ordered.sort(
      (a, b) => byText(a.email, b.email) || a.userId.localeCompare(b.userId),
    );
  if (sort === "newest")
    return ordered.sort(
      (a, b) =>
        Date.parse(b.createdAt) - Date.parse(a.createdAt) || compareRows(a, b),
    );
  return ordered.sort(compareRows);
}

export type UserFilters = {
  /** Matched anywhere in the email, ignoring case and surrounding spaces. */
  query: string;
  /** An enterprise id, PLATFORM_FILTER or ALL_FILTER. */
  enterprise: string;
  role: Role | typeof ALL_FILTER;
  status: UserStatus | typeof ALL_FILTER;
};

export const DEFAULT_USER_FILTERS: UserFilters = {
  query: "",
  enterprise: ALL_FILTER,
  role: ALL_FILTER,
  status: ALL_FILTER,
};

export const filtersActive = (filters: UserFilters) =>
  filters.query.trim() !== "" ||
  filters.enterprise !== ALL_FILTER ||
  filters.role !== ALL_FILTER ||
  filters.status !== ALL_FILTER;

export function filterUsers(
  rows: readonly UserListRow[],
  filters: UserFilters,
): UserListRow[] {
  const query = filters.query.trim().toLowerCase();
  return rows.filter((row) => {
    if (query !== "" && !row.email.toLowerCase().includes(query)) return false;
    if (filters.enterprise !== ALL_FILTER) {
      const key = row.enterpriseId ?? PLATFORM_FILTER;
      if (key !== filters.enterprise) return false;
    }
    if (filters.role !== ALL_FILTER && row.role !== filters.role) return false;
    return filters.status === ALL_FILTER || row.status === filters.status;
  });
}

export type UsersPage = {
  rows: UserListRow[];
  /** The zero-based page shown, clamped into range. */
  page: number;
  pageCount: number;
  /** One-based position of the first and last row shown; both 0 when there are none. */
  first: number;
  last: number;
};

/** One page of `rows`; a page past the end (after a filter shrank the list) shows the last. */
export function pageOfUsers(
  rows: readonly UserListRow[],
  requestedPage: number,
  pageSize = USERS_PAGE_SIZE,
): UsersPage {
  const pageCount = Math.max(1, Math.ceil(rows.length / pageSize));
  const page = Math.min(Math.max(0, Math.trunc(requestedPage)), pageCount - 1);
  const start = page * pageSize;
  const shown = rows.slice(start, start + pageSize);
  return {
    rows: shown,
    page,
    pageCount,
    first: shown.length === 0 ? 0 : start + 1,
    last: start + shown.length,
  };
}
