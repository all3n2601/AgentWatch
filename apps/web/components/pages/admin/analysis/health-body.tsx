import { TabbedView } from "@/components/shell/tabbed-view";
import { EmptyState } from "@/components/widgets/state-views";
import type { CustomerHealth } from "@/lib/admin-analysis-schema";
import { formatCount } from "@/lib/analysis-format";
import { healthView } from "@/lib/customer-health-view";
import { Answer } from "./analysis-parts";
import {
  RecordingPerWeekPanel,
  StatusMixPanel,
  TimeToFirstRunPanel,
} from "./health-charts";
import {
  ActivityTable,
  JourneyViews,
  RulesList,
  StatusTable,
} from "./health-views";

/** The Customer health tabs, led by the one-sentence answer. */
export function HealthBody({
  health,
  initialTab,
}: {
  health: CustomerHealth;
  initialTab?: string;
}) {
  const view = healthView(health);
  if (view.rows.length === 0 && view.unassigned.activity.runsThisWeek === 0)
    return (
      <EmptyState
        title="No companies yet"
        detail="Customer health appears once a platform admin creates the first company. Runs with no company are judged here too once any arrive."
      />
    );
  return (
    <TabbedView
      compact
      label="Customer health views"
      initialTab={initialTab}
      header={<Answer>{view.answer}</Answer>}
      tabs={[
        {
          id: "status",
          label: "Who needs help",
          badge: formatCount(view.counts.help),
          content: (
            <div className="space-y-4">
              <StatusMixPanel counts={view.counts} />
              <StatusTable view={view} />
            </div>
          ),
        },
        {
          id: "journey",
          label: "Journeys",
          content: (
            <div className="space-y-4">
              <TimeToFirstRunPanel health={health} />
              <JourneyViews view={view} />
            </div>
          ),
        },
        {
          id: "activity",
          label: "Activity",
          content: (
            <div className="space-y-4">
              <RecordingPerWeekPanel health={health} />
              <ActivityTable view={view} />
            </div>
          ),
        },
        {
          id: "rules",
          label: "Why this status?",
          content: <RulesList view={view} />,
        },
      ]}
    />
  );
}
