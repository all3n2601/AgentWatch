import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { cn } from "@/lib/utils";

/**
 * A card around one chart. `summary` is the chart's numbers as one sentence or list, read out
 * for assistive technology; `note` is the visible line that says what the chart counts.
 */
export function ChartPanel({
  id,
  title,
  note,
  summary,
  children,
  className,
}: {
  id: string;
  title: string;
  note?: React.ReactNode;
  summary: string;
  children: React.ReactNode;
  className?: string;
}) {
  const headingId = `${id}-heading`;
  return (
    <GlassPanel
      as="section"
      aria-labelledby={headingId}
      className={cn("min-w-0", className)}
    >
      <PanelHeader compact title={title} titleId={headingId} />
      {children}
      {note && <p className="mt-2 text-[13px] text-ink-muted">{note}</p>}
      <p className="sr-only">{summary}</p>
    </GlassPanel>
  );
}

/** "Nov 8: 3, Nov 15: 0" for a chart's screen-reader summary. */
export function summaryOf(
  items: readonly { label: string; value: number }[],
): string {
  return items.map((item) => `${item.label}: ${item.value}`).join(", ");
}
