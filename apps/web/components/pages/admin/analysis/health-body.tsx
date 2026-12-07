import { Activity, CircleHelp, HeartPulse, Route } from "lucide-react";
import { TabbedView } from "@/components/shell/tabbed-view";
import { EmptyState } from "@/components/widgets/state-views";
import type { CustomerHealth } from "@/lib/admin-analysis-schema";
import { formatCount } from "@/lib/analysis-format";
import { healthView } from "@/lib/customer-health-view";
import { Answer } from "./analysis-parts";
import { FillColumns, FillStack } from "./fill-layout";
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
      fill
      label="Customer health views"
      initialTab={initialTab}
      header={<Answer>{view.answer}</Answer>}
      tabs={[
        {
          id: "status",
          label: "Who needs help",
          icon: <HeartPulse aria-hidden />,
          badge: formatCount(view.counts.help),
          content: (
            <FillColumns sidebar={<StatusMixPanel counts={view.counts} fill />}>
              <StatusTable view={view} fill />
            </FillColumns>
          ),
        },
        {
          id: "journey",
          label: "Journeys",
          icon: <Route aria-hidden />,
          content: (
            <FillStack top={<TimeToFirstRunPanel health={health} />}>
              <JourneyViews view={view} fill />
            </FillStack>
          ),
        },
        {
          id: "activity",
          label: "Activity",
          icon: <Activity aria-hidden />,
          content: (
            <FillStack top={<RecordingPerWeekPanel health={health} />}>
              <ActivityTable view={view} fill />
            </FillStack>
          ),
        },
        {
          id: "rules",
          label: "Why this status?",
          icon: <CircleHelp aria-hidden />,
          content: <RulesList view={view} fill />,
        },
      ]}
    />
  );
}
