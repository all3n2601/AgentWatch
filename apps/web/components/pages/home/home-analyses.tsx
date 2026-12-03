import { Suspense } from "react";
import { Skeleton } from "@/components/widgets/state-views";
import { serverAnalysisApi } from "@/lib/experiments";
import { loadRunPaths, loadSlowRuns } from "@/lib/run-analysis-load";
import { RunPathsPanel, type HomeLinkState } from "./run-paths-section";
import { SlowRunsPanel } from "./slow-runs-section";

async function SlowRunsData({ enterprise }: { enterprise?: string }) {
  return (
    <SlowRunsPanel load={await loadSlowRuns(serverAnalysisApi(enterprise))} />
  );
}

async function RunPathsData({
  links,
  task,
  server,
}: {
  links: HomeLinkState;
  task?: string;
  server?: string;
}) {
  const load = await loadRunPaths(serverAnalysisApi(links.enterprise), {
    task,
    server,
  });
  return <RunPathsPanel load={load} links={links} />;
}

/**
 * The Home's two run analyses, each read on its own under its own Suspense boundary, so a
 * slow or failed analysis never holds back or replaces the rest of the Home. The session is
 * forwarded on every read: the worker decides the scope (a member's own enterprise).
 */
export function HomeAnalyses({
  links,
  task,
  server,
}: {
  links: HomeLinkState;
  task?: string;
  server?: string;
}) {
  return (
    <div className="mt-4 space-y-4">
      <Suspense
        key={`slow:${links.enterprise}`}
        fallback={
          <Skeleton label="Loading unusually slow runs" className="h-40" />
        }
      >
        <SlowRunsData enterprise={links.enterprise} />
      </Suspense>
      <Suspense
        key={`paths:${links.enterprise}:${task}:${server}`}
        fallback={
          <Skeleton label="Loading passed and failed paths" className="h-40" />
        }
      >
        <RunPathsData links={links} task={task} server={server} />
      </Suspense>
    </div>
  );
}
