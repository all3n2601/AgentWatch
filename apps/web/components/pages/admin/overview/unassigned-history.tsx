import Link from "next/link";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import type { OverviewView } from "@/lib/admin-overview-view";
import { formatCount } from "@/lib/analysis-format";
import { UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import { routes } from "@/lib/routes";

/** History that belongs to no enterprise: the worker's run count and what that history is. */
export function UnassignedHistory({
  unassigned,
  children,
}: {
  unassigned: OverviewView["unassigned"] | null;
  /** Stands in for the count when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  return (
    <GlassPanel as="section" aria-labelledby="overview-unassigned-heading">
      <PanelHeader
        title="Unassigned history"
        titleId="overview-unassigned-heading"
        actions={
          <Link
            href={routes.runs({ enterprise: UNASSIGNED_SCOPE })}
            className="text-sm font-medium text-ink underline underline-offset-2"
          >
            View unassigned runs
          </Link>
        }
      />
      {children ??
        (unassigned && (
          <p className="text-[13px] text-ink-muted">
            <span className="text-4xl font-semibold tracking-tight text-ink tabular-nums">
              {formatCount(unassigned.totalRuns)}
            </span>{" "}
            {unassigned.totalRuns === 1 ? "run belongs" : "runs belong"} to no
            enterprise, {formatCount(unassigned.runsThisWeek)} of them this
            week. They are not counted in the figures above.
          </p>
        ))}
      <p className="mt-3 text-[13px] text-ink-muted">
        Recorded before enterprise accounts existed, or by a platform principal.
        Only platform admins can see this history. It is read-only and cannot be
        edited or reassigned.
      </p>
    </GlassPanel>
  );
}
