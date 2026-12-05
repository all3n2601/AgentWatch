import Link from "next/link";
import { formatQuantity } from "@/lib/measurement-format";
import type { LiveModelGroup } from "@/lib/live-overview";
import { routes } from "@/lib/routes";
import { cn } from "@/lib/utils";

/**
 * One link per model group, with the unlabelled group on its own `unlabelled=1` flag so no
 * label value is reserved. Links keep an admin's enterprise scope.
 */
export function LiveModelSwitcher({
  groups,
  selectedKey,
  enterprise,
}: {
  groups: readonly LiveModelGroup[];
  selectedKey: string;
  enterprise?: string;
}) {
  if (groups.length < 2) return null;
  return (
    <nav aria-label="Model" className="flex max-w-full min-w-0 flex-wrap gap-2">
      {groups.map((group) => {
        const current = group.key === selectedKey;
        const runs = formatQuantity(group.runs, "count");
        return (
          <Link
            key={group.key}
            href={routes.liveOverview({
              model: group.label ?? undefined,
              unlabelled: group.label === null,
              enterprise,
            })}
            aria-current={current ? "page" : undefined}
            title={group.label ?? undefined}
            className={cn(
              "glass-raised inline-flex min-h-11 max-w-full min-w-0 items-center rounded-2xl px-4 py-2 text-sm font-medium wrap-anywhere text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
              current &&
                "border-success-line bg-brand-soft font-semibold shadow-glow ring-2 ring-brand/40",
            )}
          >
            {group.displayName} · {runs} {group.runs === 1 ? "run" : "runs"}
          </Link>
        );
      })}
    </nav>
  );
}
