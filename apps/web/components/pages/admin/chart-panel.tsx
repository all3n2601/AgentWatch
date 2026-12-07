import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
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
  delay = 0,
  fill = false,
  visibleNote = false,
  compact = false,
  children,
  className,
}: {
  id: string;
  title: string;
  note?: React.ReactNode;
  summary: string;
  /** Milliseconds before the card rises into place, so cards in a row arrive one by one. */
  delay?: number;
  /**
   * On a screen that fits the page to the window, stretch to the height of the cell and give the
   * chart the room that is left. The chart inside must be drawn with `height="fill"`.
   */
  fill?: boolean;
  /**
   * Keep the note on the page. By default it sits behind an "i" beside the title (and is also
   * written for screen readers), so a chart's card is as short as the chart; use this when the
   * note carries figures that a sighted reader should not have to open anything to see.
   */
  visibleNote?: boolean;
  /** Tighter padding, for a card that shares a row with others and holds a short chart. */
  compact?: boolean;
  children: React.ReactNode;
  className?: string;
}) {
  const headingId = `${id}-heading`;
  const footer = (
    <>
      {note && visibleNote && (
        <p className="mt-2 text-[13px] text-ink-muted">{note}</p>
      )}
      {note && !visibleNote && <p className="sr-only">{note}</p>}
      <p className="sr-only">{summary}</p>
    </>
  );
  return (
    <GlassPanel
      as="section"
      aria-labelledby={headingId}
      padding={compact ? "sm" : "default"}
      className={cn(
        "aw-rise min-w-0",
        fill && "fit:flex fit:h-full fit:min-h-0 fit:flex-col",
        className,
      )}
      style={{ "--aw-rise-delay": `${delay}ms` } as React.CSSProperties}
    >
      <PanelHeader
        compact
        title={title}
        titleId={headingId}
        className="fit:shrink-0"
        actions={
          note && !visibleNote ? (
            <InfoTip label={`About ${title}`}>{note}</InfoTip>
          ) : undefined
        }
      />
      {fill ? (
        // The body scrolls inside the panel when the window is too short for the chart and its
        // note, and is a tab stop so the keyboard can scroll it.
        <div
          role="group"
          aria-labelledby={headingId}
          tabIndex={0}
          className="flex min-h-0 flex-1 flex-col rounded-xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:overflow-auto"
        >
          <div className="h-44 min-h-0 fit:h-auto fit:min-h-36 fit:flex-1">
            {children}
          </div>
          {footer}
        </div>
      ) : (
        <>
          {children}
          {footer}
        </>
      )}
    </GlassPanel>
  );
}

/** "Nov 8: 3, Nov 15: 0" for a chart's screen-reader summary. */
export function summaryOf(
  items: readonly { label: string; value: number }[],
): string {
  return items.map((item) => `${item.label}: ${item.value}`).join(", ");
}
