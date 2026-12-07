import Link from "next/link";
import { Button } from "@/components/ui/button";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadEnterpriseRuns } from "@/lib/admin-data-server";
import { routes } from "@/lib/routes";
import { RecentRuns } from "./recent-runs";

/**
 * The enterprise's newest live runs (the worker filters by `enterprise`), with a link to the
 * scoped Runs view for the rest. Reads on the server.
 */
export async function EnterpriseRunsSection({
  enterpriseId,
}: {
  enterpriseId: string;
}) {
  const result = await loadEnterpriseRuns(enterpriseId);
  if (result.status === "unavailable")
    return (
      <UnavailableState
        title="Recent runs unavailable"
        reason={`${result.message} This is not the same as having no runs.`}
      />
    );
  const { runs, hasMore } = result.data;
  if (runs.length === 0)
    return (
      <EmptyState
        title="No live runs recorded"
        detail="This enterprise's SDKs have not recorded a live run yet."
      />
    );
  return (
    <div className="flex flex-col gap-3 fit:h-full fit:min-h-0">
      <RecentRuns runs={runs} />
      <Button asChild variant="glass" size="pill" className="fit:shrink-0">
        <Link href={routes.runs({ enterprise: enterpriseId })}>
          {hasMore
            ? "View all of this enterprise's runs"
            : "Open in the Runs view"}
        </Link>
      </Button>
    </div>
  );
}
