import { AdminSection } from "../admin-section";
import type { AdminOverviewData } from "@/lib/admin-data";
import { ATTENTION_LIMIT } from "@/lib/admin-overview-view";
import { NeedsAttention } from "./needs-attention";
import { OverviewSummaryFigures } from "./overview-summary";
import { RecentActivity } from "./recent-activity";
import { SectionUnavailable } from "./section-unavailable";
import { UnassignedHistory } from "./unassigned-history";
import { WeeklyRunsChart } from "./weekly-runs";

/**
 * The overview's sections in reading order. Each decides for itself between its content and
 * its unavailable state, so one failed read never hides the others.
 */
export function OverviewBody({ data }: { data: AdminOverviewData }) {
  const { health, audit } = data;
  return (
    <div className="space-y-6">
      <AdminSection id="overview-summary" title="This week at a glance">
        {health.status === "ok" ? (
          <OverviewSummaryFigures summary={health.data.summary} />
        ) : (
          <SectionUnavailable
            what="The platform summary"
            message={health.message}
          />
        )}
      </AdminSection>
      <AdminSection
        id="overview-attention"
        title="Needs attention"
        description={`Up to ${ATTENTION_LIMIT} enterprises, those needing help first, as the Customer health analysis judged them`}
      >
        {health.status === "ok" ? (
          <NeedsAttention items={health.data.attention} />
        ) : (
          <SectionUnavailable
            what="The enterprises needing attention"
            message={health.message}
          />
        )}
      </AdminSection>
      <AdminSection
        id="overview-activity"
        title="Recent admin activity"
        description="The newest account, invite, key and status changes"
      >
        {audit.status === "ok" ? (
          <RecentActivity events={audit.data} />
        ) : (
          <SectionUnavailable
            what="The recent admin activity"
            message={audit.message}
          />
        )}
      </AdminSection>
      <AdminSection
        id="overview-weekly"
        title="Runs per week by enterprise"
        description="The busiest enterprises, with the rest grouped as Other"
      >
        {health.status === "ok" ? (
          <WeeklyRunsChart weekly={health.data.weekly} />
        ) : (
          <SectionUnavailable
            what="The weekly run counts"
            message={health.message}
          />
        )}
      </AdminSection>
      <AdminSection id="overview-unassigned" title="Unassigned history">
        <UnassignedHistory
          unassigned={health.status === "ok" ? health.data.unassigned : null}
        />
        {health.status === "unavailable" && (
          <SectionUnavailable
            what="The unassigned run count"
            message={health.message}
          />
        )}
      </AdminSection>
    </div>
  );
}
