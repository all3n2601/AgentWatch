import { Clock, Cloud, Database, Server } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { StatusBadge } from "@/components/ui/status-badge";
import type { CloudCard, CloudView } from "@/lib/cloud-stack-view";
import { cn } from "@/lib/utils";
import { BADGE_TONE, BUBBLE_TONE, IconBubble, StatusDot } from "./stack-parts";

function cardIcon(card: CloudCard) {
  if (card.id.startsWith("run-")) return Server;
  if (card.id.startsWith("sql-") || card.id === "cloud-sql") return Database;
  return Cloud;
}

function CloudCardTile({ card }: { card: CloudCard }) {
  return (
    <li
      data-slot="cloud-card"
      className={cn(
        "flex min-w-0 flex-col gap-1.5 rounded-xl p-2.5",
        card.figures.length > 0
          ? "glass-inset"
          : "border border-dashed border-line",
      )}
    >
      <div className="flex items-center gap-2.5">
        <IconBubble icon={cardIcon(card)} className={BUBBLE_TONE[card.tone]} />
        <p className="min-w-0 flex-1 text-sm font-semibold [overflow-wrap:anywhere] text-ink">
          {card.name}
        </p>
        <InfoTip label={`About ${card.name}`}>{card.detail}</InfoTip>
      </div>
      <p className="flex flex-wrap items-center gap-x-2 text-base leading-tight font-semibold text-ink">
        <StatusDot tone={card.tone} />
        {card.status}
      </p>
      {card.figures.length > 0 && (
        <dl className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1 text-xs">
          {card.figures.map((figure) => (
            <div key={figure.id} className="contents">
              <dt className="text-ink-muted">{figure.label}</dt>
              <dd
                className={cn(
                  "text-right tabular-nums",
                  figure.measured ? "font-medium text-ink" : "text-ink-muted",
                )}
              >
                {figure.value}
              </dd>
            </div>
          ))}
        </dl>
      )}
      <span className="sr-only">{card.detail}</span>
    </li>
  );
}

/**
 * The Google Cloud half of the stack page: one tile per Cloud Run service and one for Cloud SQL
 * when Cloud Monitoring was read, otherwise the two resources with the reason they are not shown.
 * The window, the statistic of each figure and the "as of" time are written on the panel; the
 * figures are not judged.
 */
export function CloudPanel({ view }: { view: CloudView }) {
  return (
    <GlassPanel as="section" aria-labelledby="stack-gcp-heading" padding="sm">
      <PanelHeader
        compact
        titleId="stack-gcp-heading"
        title="Google Cloud"
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <StatusBadge
              label={view.badge.label}
              tone={BADGE_TONE[view.badge.tone]}
            />
            {view.basis && (
              <p className="inline-flex items-center gap-1 text-xs text-ink-muted">
                <Clock className="size-3" aria-hidden />
                {view.basis}
              </p>
            )}
          </div>
        }
      />
      <ul className="grid gap-2 sm:grid-cols-2 xl:grid-cols-4">
        {view.cards.map((card) => (
          <CloudCardTile key={card.id} card={card} />
        ))}
      </ul>
    </GlassPanel>
  );
}
