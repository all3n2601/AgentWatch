import { ChartLine, Clock, Database, Send } from "lucide-react";
import { TabbedView } from "@/components/shell/tabbed-view";
import { EmptyState } from "@/components/widgets/state-views";
import type { ServerLoad } from "@/lib/admin-analysis-schema";
import { plural } from "@/lib/analysis-format";
import { serverLoadView } from "@/lib/server-load-view";
import { LoadStory } from "../stack/load-story";
import { HourlyPanel } from "../stack/hourly-panel";
import { OverTime, SendersAndBursts, Storage, TimeOfDay } from "./load-views";

/** The Server load tabs, led by the one-sentence answer and the volume-not-strain caveat. */
export function LoadBody({
  load,
  initialTab,
}: {
  load: ServerLoad;
  initialTab?: string;
}) {
  const view = serverLoadView(load);
  if (view.empty && view.storedBytes === 0)
    return (
      <EmptyState
        title="No reports received yet"
        detail={`The server stored no reports in the last ${plural(load.window.days, "day")} and holds no report payload. Reports appear here as SDK runs send them.`}
      />
    );
  return (
    <TabbedView
      compact
      fill
      label="Server load views"
      initialTab={initialTab}
      header={<LoadStory view={view} windowDays={load.window.days} />}
      tabs={[
        {
          id: "time",
          label: "Over time",
          icon: <ChartLine aria-hidden />,
          content: (
            <OverTime view={view} hourly={<HourlyPanel load={load} />} />
          ),
        },
        {
          id: "heat",
          label: "Time of day",
          icon: <Clock aria-hidden />,
          content: <TimeOfDay view={view} />,
        },
        {
          id: "senders",
          label: "Senders and bursts",
          icon: <Send aria-hidden />,
          content: <SendersAndBursts view={view} />,
        },
        {
          id: "storage",
          label: "Storage",
          icon: <Database aria-hidden />,
          // The chart measures its own width, so it mounts only while shown.
          lazy: true,
          content: <Storage view={view} asOf={load.as_of} />,
        },
      ]}
    />
  );
}
