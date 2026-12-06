import { AdminSection } from "../admin-section";
import { AdminAlert } from "../admin-alert";
import { FigureGrid, type Figure } from "../analysis/analysis-parts";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import type { Loaded } from "@/lib/admin-data";
import type { AdminUsersData } from "@/lib/admin-users-data";
import { usersView, type UsersTotals } from "@/lib/admin-users-view";
import { formatCount } from "@/lib/analysis-format";
import { UsersBrowser } from "./users-browser";

export function userFigures(totals: UsersTotals): Figure[] {
  return [
    {
      id: "total",
      value: formatCount(totals.total),
      label: "users, platform admins included",
    },
    { id: "active", value: formatCount(totals.active), label: "active" },
    {
      id: "deactivated",
      value: formatCount(totals.deactivated),
      label: "deactivated",
    },
    {
      id: "platform-admins",
      value: formatCount(totals.platformAdmins),
      label: "platform admins",
    },
  ];
}

/**
 * The Users page's sections. A failed users read says so and shows no table; a failed names
 * read still lists the users and says their enterprises could not be named.
 */
export function UsersBody({ result }: { result: Loaded<AdminUsersData> }) {
  if (result.status === "unavailable")
    return (
      <AdminSection id="users-list" title="All users">
        <UnavailableState
          title="Users unavailable"
          reason={`${result.message} This is not the same as having no users.`}
        />
      </AdminSection>
    );
  const view = usersView(result.data);
  if (view.rows.length === 0)
    return (
      <AdminSection id="users-list" title="All users">
        <EmptyState
          title="No users yet"
          detail="Invite someone from an enterprise's page; they appear here once they accept."
        />
      </AdminSection>
    );
  return (
    <div className="space-y-6">
      <AdminSection id="users-summary" title="Summary">
        <FigureGrid figures={userFigures(view.totals)} label="User totals" />
      </AdminSection>
      <AdminSection
        id="users-list"
        title="All users"
        description="Deactivate a user or reset a password from the enterprise's page."
      >
        <div className="space-y-3">
          {result.data.namesMessage && (
            <AdminAlert tone="warning" role="status">
              {result.data.namesMessage} Users are still listed, and their
              enterprises show as “Unknown enterprise”.
            </AdminAlert>
          )}
          <UsersBrowser
            rows={view.rows}
            enterpriseOptions={view.enterpriseOptions}
          />
        </div>
      </AdminSection>
    </div>
  );
}
