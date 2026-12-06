import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { StatusBadge } from "@/components/ui/status-badge";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/widgets/state-views";
import { HEALTH_TONE } from "@/lib/customer-health-view";
import type { AttentionItem } from "@/lib/admin-overview-view";
import { ADMIN_PATHS } from "@/lib/routes";

/**
 * The enterprises the worker judged to need help, then those to watch. Each status is a
 * labelled badge, so no row relies on colour. Order and wording come from the view-model.
 */
export function NeedsAttention({ items }: { items: readonly AttentionItem[] }) {
  return (
    <div className="space-y-3">
      {items.length === 0 ? (
        <EmptyState
          title="Nothing needs attention"
          detail="No enterprise is judged to need help or to be worth watching."
          className="py-6"
        />
      ) : (
        <ul className="space-y-2">
          {items.map((item) => (
            <li
              key={item.id}
              className="glass-inset flex flex-col gap-1.5 rounded-xl px-3 py-2.5 sm:flex-row sm:items-start sm:gap-4"
            >
              <div className="flex min-w-0 flex-wrap items-center gap-2 sm:w-72 sm:shrink-0">
                <Link
                  href={item.href}
                  className="min-w-0 text-sm font-semibold text-ink underline-offset-2 [overflow-wrap:anywhere] hover:underline"
                >
                  {item.name}
                </Link>
                <StatusBadge
                  label={item.status}
                  tone={HEALTH_TONE[item.tone]}
                />
              </div>
              <p className="min-w-0 text-[13px] text-ink-muted [overflow-wrap:anywhere]">
                {item.why}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Button asChild variant="glass" size="pill">
        <Link href={ADMIN_PATHS.health}>
          See all customer health
          <ArrowRight aria-hidden />
        </Link>
      </Button>
    </div>
  );
}
