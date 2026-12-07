import Link from "next/link";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { EmptyState } from "@/components/widgets/state-views";
import type { ActivityItem } from "@/lib/admin-activity-view";
import { ADMIN_PATHS } from "@/lib/routes";
import { formatKeyTime } from "@/lib/own-keys";

/** The newest audit events as sentences; the Audit log keeps the raw codes, ids and times. */
export function RecentActivity({
  items,
  children,
}: {
  items: readonly ActivityItem[] | null;
  /** Stands in for the feed when the audit log could not be read. */
  children?: React.ReactNode;
}) {
  return (
    <GlassPanel as="section" aria-labelledby="overview-activity-heading">
      <PanelHeader
        compact
        title="Recent admin activity"
        titleId="overview-activity-heading"
        actions={
          <Link
            href={ADMIN_PATHS.audit}
            className="text-sm font-medium text-ink underline underline-offset-2"
          >
            Audit log
          </Link>
        }
      />
      {children ??
        (items && items.length === 0 ? (
          <EmptyState
            title="No audit events yet"
            detail="Events appear as admins and members change accounts, invites and keys."
            className="py-6"
          />
        ) : (
          <ul className="divide-y divide-line">
            {items?.map((item) => (
              <li key={item.id} className="flex gap-3 py-2.5 first:pt-0">
                <span
                  aria-hidden
                  className="glass-raised flex size-8 shrink-0 items-center justify-center rounded-full text-[11px] font-semibold text-ink"
                >
                  {item.initials}
                </span>
                <div className="min-w-0">
                  <p className="text-sm font-medium text-ink">
                    {item.sentence}
                  </p>
                  <p className="text-[13px] text-ink-muted [overflow-wrap:anywhere]">
                    {item.actor} ·{" "}
                    <time dateTime={item.at} title={formatKeyTime(item.at)}>
                      {item.ago}
                    </time>
                  </p>
                  {item.detail && (
                    <p className="text-[13px] text-ink-muted [overflow-wrap:anywhere]">
                      {item.detail}
                    </p>
                  )}
                </div>
              </li>
            ))}
          </ul>
        ))}
    </GlassPanel>
  );
}
