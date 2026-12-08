import Link from "next/link";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import {
  StatusBadge,
  TONE_ICONS,
  TONE_SURFACE,
} from "@/components/ui/status-badge";
import { EmptyState } from "@/components/widgets/state-views";
import type { AttentionItem } from "@/lib/admin-overview-view";
import { HEALTH_TONE } from "@/lib/customer-health-view";
import { ADMIN_PATHS } from "@/lib/routes";
import { cn } from "@/lib/utils";

/**
 * The enterprises the worker judged to need help, then those to watch. Each status is a
 * labelled badge and an icon, so no row relies on colour. Order and wording come from the
 * view-model.
 */
export function NeedsAttention({
  items,
  children,
}: {
  items: readonly AttentionItem[] | null;
  /** Stands in for the list when the analysis could not be read. */
  children?: React.ReactNode;
}) {
  return (
    <GlassPanel as="section" aria-labelledby="overview-attention-heading">
      <PanelHeader
        compact
        title="Needs attention"
        titleId="overview-attention-heading"
        actions={
          <span className="flex items-baseline gap-3">
            {items && items.length > 0 && (
              <span className="text-sm text-ink-muted tabular-nums">
                {items.length} open
              </span>
            )}
            <Link
              href={ADMIN_PATHS.health}
              className="text-sm font-medium text-ink underline underline-offset-2"
            >
              See all customer health
            </Link>
          </span>
        }
      />
      {children ??
        (items && items.length === 0 ? (
          <EmptyState
            title="Nothing needs attention"
            detail="No enterprise is judged to need help or to be worth watching."
            className="py-6"
          />
        ) : (
          <ul className="space-y-3">
            {items?.map((item) => {
              const tone = HEALTH_TONE[item.tone];
              const Icon = TONE_ICONS[tone];
              return (
                <li key={item.id} className="flex gap-3">
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-8 shrink-0 items-center justify-center rounded-full border",
                      TONE_SURFACE[tone],
                    )}
                  >
                    <Icon className="size-4" />
                  </span>
                  <div className="min-w-0 space-y-0.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold text-ink [overflow-wrap:anywhere]">
                        {item.name}
                      </span>
                      <StatusBadge label={item.status} tone={tone} />
                    </div>
                    <p className="text-[13px] text-ink-muted [overflow-wrap:anywhere]">
                      {item.why}
                    </p>
                    <Link
                      href={item.href}
                      className="text-[13px] font-medium text-ink underline underline-offset-2"
                    >
                      Open enterprise
                      <span className="sr-only"> {item.name}</span>
                    </Link>
                  </div>
                </li>
              );
            })}
          </ul>
        ))}
    </GlassPanel>
  );
}
