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
  Legend,
  ListTopRow,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "../list/summary-parts";
import { UsersBrowser } from "./users-browser";

function UsersSummary({ totals }: { totals: UsersTotals }) {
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
    <SummaryPanel label="User summary" columns={1} density="compact">
      <SummaryCell
        stacked
        title="Users"
        aside={`${formatCount(totals.total)} in total`}
      >
        <SplitBar segments={roles} />
        <Legend items={roles} />
      </SummaryCell>
      <SummaryCell stacked title="Status" aside="every account">
        <SplitBar segments={status} />
        <Legend items={status} />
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
    <div className="space-y-3 fit:flex fit:h-full fit:min-h-0 fit:flex-col fit:gap-3 fit:space-y-0">
      <ListTopRow
        chartCount={2}
        summary={<UsersSummary totals={view.totals} />}
      >
        <ChartPanel
          compact
          id="users-new-chart"
          title="New users per week"
          note={`${formatCount(created.total)} joined in the last ${NEW_WEEKS} weeks, the newest week on the right.`}
          summary={`New users per week, oldest first, by week ending: ${summaryOf(perWeek)}.`}
        >
          <BarsChart
            compact
            label="New users per week"
            items={perWeek}
            height={96}
          />
        </ChartPanel>
        <ChartPanel
          compact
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
          {perEnterprise.length === 0 ? (
            <p className="py-8 text-center text-[13px] text-ink-muted">
              No enterprise has a user yet.
            </p>
          ) : (
            <BarsChart
              compact
              label="Users per enterprise"
              items={perEnterprise}
              horizontal
              height={Math.min(
                110,
                Math.max(96, perEnterprise.length * 20 + 12),
              )}
            />
          )}
        </ChartPanel>
      </ListTopRow>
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
