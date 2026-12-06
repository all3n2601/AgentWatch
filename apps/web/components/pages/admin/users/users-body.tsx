import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import type { Loaded } from "@/lib/admin-data";
import type { AdminUsersData } from "@/lib/admin-users-data";
import { usersView, type UsersTotals } from "@/lib/admin-users-view";
import {
  labelled,
  usersPerEnterprise,
  weekEndingLabels,
} from "@/lib/admin-chart-data";
import { NEW_WEEKS, weeklyCounts } from "@/lib/admin-weekly-counts";
import { BarsChart } from "@/components/charts/admin-charts";
import { ChartPanel, summaryOf } from "../chart-panel";
import { formatCount } from "@/lib/analysis-format";
import { AdminAlert } from "../admin-alert";
import { AdminSection } from "../admin-section";
import {
  BigFigure,
  Legend,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "../list/summary-parts";
import { UsersBrowser } from "./users-browser";

function UsersSummary({
  totals,
  created,
}: {
  totals: UsersTotals;
  created: ReturnType<typeof weeklyCounts>;
}) {
  const roles = [
    { label: "Members", value: totals.members, swatch: "bg-brand-strong" },
    {
      label: "Platform admins",
      value: totals.platformAdmins,
      swatch: "bg-info-solid",
    },
  ];
  const status = [
    { label: "Active", value: totals.active, swatch: "bg-brand-strong" },
    {
      label: "Deactivated",
      value: totals.deactivated,
      swatch: "bg-danger-solid",
    },
  ];
  return (
    <SummaryPanel label="User summary" columns={3} density="compact">
      <SummaryCell
        title="Users"
        aside={`${formatCount(totals.total)} in total`}
      >
        <SplitBar segments={roles} />
        <Legend items={roles} />
      </SummaryCell>
      <SummaryCell title="Status" aside="every account">
        <SplitBar segments={status} />
        <Legend items={status} />
      </SummaryCell>
      <SummaryCell title="New users" aside={`last ${NEW_WEEKS} weeks`}>
        <div className="flex items-center justify-between gap-3">
          <BigFigure value={formatCount(created.total)} caption="joined" />
        </div>
      </SummaryCell>
    </SummaryPanel>
  );
}

/**
 * The Users page's body. A failed users read says so and shows no table; a failed names read
 * still lists the users and says their enterprises could not be named. `asOf` ends the weekly
 * counts, so the server and the browser agree on them.
 */
export function UsersBody({
  result,
  asOf,
}: {
  result: Loaded<AdminUsersData>;
  asOf: string;
}) {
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
  const created = weeklyCounts(
    view.rows.map((row) => row.createdAt),
    asOf,
  );
  const perWeek = labelled(weekEndingLabels(asOf, NEW_WEEKS), created.weeks);
  const perEnterprise = usersPerEnterprise(view.rows);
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
    <div className="space-y-4">
      <UsersSummary totals={view.totals} created={created} />
      <div className="grid gap-4 md:grid-cols-2">
        <ChartPanel
          id="users-new-chart"
          title="New users per week"
          note="Accounts created in each of the last 12 weeks, the newest on the right."
          summary={`New users per week, oldest first, by week ending: ${summaryOf(perWeek)}.`}
        >
          <BarsChart label="New users per week" items={perWeek} height={86} />
        </ChartPanel>
        <ChartPanel
          id="users-per-enterprise-chart"
          delay={90}
          title="Users per enterprise"
          note={
            perEnterprise.length === 0
              ? "No enterprise has a user yet."
              : "The enterprises with the most users; platform admins belong to none."
          }
          summary={`Users per enterprise: ${summaryOf(perEnterprise)}.`}
        >
          <BarsChart
            label="Users per enterprise"
            items={perEnterprise}
            horizontal
            height={Math.min(150, Math.max(86, perEnterprise.length * 22 + 14))}
          />
        </ChartPanel>
      </div>
      {result.data.namesMessage && (
        <AdminAlert tone="warning" role="status">
          {result.data.namesMessage} Users are still listed, and their
          enterprises show as “Unknown enterprise”.
        </AdminAlert>
      )}
      <UsersBrowser
        rows={view.rows}
        totals={view.totals}
        enterpriseOptions={view.enterpriseOptions}
      />
    </div>
  );
}
