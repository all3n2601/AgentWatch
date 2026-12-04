import { LiveFeed } from "@/components/live-feed";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";

/**
 * Live runs: the newest runs from the live API beside the selected run's Status, Timeline,
 * Resources and Evidence tabs. `requested` is the `?liveRun=` UUID, or null to follow the
 * newest run. `enterprise` narrows the run list for a platform admin.
 */
export function LivePage({
  requested,
  enterprise,
}: {
  requested: string | null;
  /** A platform admin's validated enterprise filter; undefined for members and unfiltered. */
  enterprise?: string;
}) {
  return (
    <WorkspacePage>
      <div className="flex flex-col gap-4 fit:h-full fit:min-h-0 fit:gap-3">
        <PageHeader
          title="Live runs"
          scope="Runs reported to the live API"
          info="Read from the live API while this page is open. Polling pauses while the browser tab is hidden."
        />
        <div className="min-w-0 fit:min-h-0 fit:flex-1">
          {/* Keyed by scope so the remembered newest run never belongs to another one. */}
          <LiveFeed
            key={enterprise ?? "all"}
            requested={requested}
            enterprise={enterprise}
          />
        </div>
      </div>
    </WorkspacePage>
  );
}
