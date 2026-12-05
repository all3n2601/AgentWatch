import { PageHeader } from "@/components/shell/page-header";
import {
  allTimeText,
  listedWindowText,
  liveScopeDescription,
  stepCoverageText,
  UNAVAILABLE_PREFIX,
} from "@/lib/live-home-view";
import type { AllTimeCounts } from "@/lib/live-overview-load-core";
import type { LiveOverview } from "@/lib/live-overview";
import { cn } from "@/lib/utils";

/**
 * The Home's title and what its figures cover, directly under the title: the listed page and
 * its recorded dates (what the run figures count), every run in the scope from the worker's
 * own count (so a newest-50 page is never read as the whole history), and the runs the step
 * figures come from. In normal flow above the scene, so no length of text covers a building.
 */
export function LiveHomeHeader({
  scopeName,
  unassigned,
  overview,
  listTruncated,
  allTime,
}: {
  scopeName: string;
  unassigned: boolean;
  overview: LiveOverview;
  listTruncated: boolean;
  allTime: AllTimeCounts;
}) {
  const { scope, selected } = overview;
  const total = allTimeText(allTime);
  return (
    <div className="min-w-0">
      <PageHeader
        title="Home"
        description={liveScopeDescription(scopeName, unassigned)}
      />
      <dl
        data-testid="live-home-scope"
        className="mt-2 grid gap-x-3 gap-y-0.5 text-sm sm:grid-cols-[auto_minmax(0,1fr)] sm:gap-y-1"
      >
        <Row term="Run figures">
          {listedWindowText(scope, listTruncated)}
          {listTruncated && "; older runs are not in these figures"}
        </Row>
        <Row term="All time" unavailable={!total.available}>
          {total.available ? total.text : `${UNAVAILABLE_PREFIX}${total.text}`}
        </Row>
        <Row term="Step figures">
          {stepCoverageText(
            scope,
            selected.label === null ? null : selected.displayName,
          )}
        </Row>
      </dl>
    </div>
  );
}

function Row({
  term,
  unavailable = false,
  children,
}: {
  term: string;
  unavailable?: boolean;
  children: React.ReactNode;
}) {
  return (
    <>
      <dt className="font-medium text-ink">{term}</dt>
      {/* A 128-character model label wraps here rather than widening the page. */}
      <dd
        className={cn(
          "min-w-0 wrap-anywhere text-ink-muted",
          !unavailable && "tabular-nums",
          "mb-1 sm:mb-0",
        )}
      >
        {children}
      </dd>
    </>
  );
}
