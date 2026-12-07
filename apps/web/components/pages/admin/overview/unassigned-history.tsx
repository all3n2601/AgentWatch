import { formatCount, plural } from "@/lib/analysis-format";
import type { OverviewView } from "@/lib/admin-overview-view";
import { UnassignedNote } from "../unassigned-note";

/** The existing note on history that belongs to no enterprise, with its run count when known. */
export function UnassignedHistory({
  unassigned,
}: {
  unassigned: OverviewView["unassigned"] | null;
}) {
  return (
    <div className="space-y-2">
      <UnassignedNote />
      {unassigned && (
        <p className="text-[13px] text-ink-muted">
          <strong className="font-semibold text-ink">
            {plural(unassigned.totalRuns, "unassigned run")}
          </strong>{" "}
          recorded in all, {formatCount(unassigned.runsThisWeek)} of them this
          week.
        </p>
      )}
    </div>
  );
}
