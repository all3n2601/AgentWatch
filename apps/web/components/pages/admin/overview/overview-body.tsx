import type { AdminOverviewData } from "@/lib/admin-data";
import { activityView } from "@/lib/admin-activity-view";
import { ActivityHeatmapPanel, RunOutcomesPanel } from "./activity-panels";
import { NeedsAttention } from "./needs-attention";
import { OverviewSummaryFigures } from "./overview-summary";
import { RecentActivity } from "./recent-activity";
import { SectionUnavailable } from "./section-unavailable";
import { ShareOfRuns, WeeklyRunsChart } from "./weekly-runs";

/**
 * The overview's cards in the mockup's order: one summary panel, attention beside activity (each
 * as tall as its own content), then the chart beside the shares. Each card decides for itself between its content and its
 * unavailable state, so one failed read never hides the others.
 */
export function OverviewBody({
  data,
  now,
}: {
  data: AdminOverviewData;
  /** The render time, which the activity feed measures "ago" against. */
  now: Date;
}) {
  const { health, audit } = data;
  const healthDown =
    health.status === "unavailable"
      ? (what: string) => (
          <SectionUnavailable what={what} message={health.message} />
        )
      : null;
  const auditDown =
    audit.status === "unavailable" ? (
      <SectionUnavailable
        what="The recent admin activity"
        message={audit.message}
      />
    ) : undefined;
  const view = health.status === "ok" ? health.data : null;
  return (
    <div className="space-y-4">
      {view ? (
        <OverviewSummaryFigures summary={view.summary} />
      ) : (
        healthDown?.("The platform summary")
      )}
      <div className="grid items-start gap-4 lg:grid-cols-2">
        <NeedsAttention items={view?.attention ?? null}>
          {healthDown?.("The enterprises needing attention")}
        </NeedsAttention>
        <RecentActivity
          items={audit.status === "ok" ? activityView(audit.data, now) : null}
        >
          {auditDown}
        </RecentActivity>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <WeeklyRunsChart weekly={view?.weekly ?? null}>
          {healthDown?.("The weekly run counts")}
        </WeeklyRunsChart>
        <ShareOfRuns weekly={view?.weekly ?? null}>
          {healthDown?.("The shares of runs")}
        </ShareOfRuns>
      </div>
      <div className="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
        <ActivityHeatmapPanel grid={view?.grid ?? null}>
          {healthDown?.("The activity by enterprise")}
        </ActivityHeatmapPanel>
        <RunOutcomesPanel outcomes={view?.outcomes ?? null}>
          {healthDown?.("The run outcomes")}
        </RunOutcomesPanel>
      </div>
    </div>
  );
}
