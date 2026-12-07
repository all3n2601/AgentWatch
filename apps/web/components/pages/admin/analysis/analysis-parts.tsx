import * as React from "react";
import {
  CalendarDays,
  Database,
  FileText,
  Gauge,
  HardDrive,
  Package,
  TrendingUp,
  type LucideIcon,
} from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { InfoTip } from "@/components/ui/info-tip";
import { cn } from "@/lib/utils";

// Building blocks shared by the Customer health and Server load pages: every view leads with
// a one-sentence answer that carries the real number and ends with a "How to read this" line.

/** The view's plain-English answer, the first thing read. */
export function Answer({ children }: { children: React.ReactNode }) {
  return (
    <p
      data-slot="analysis-answer"
      className="max-w-prose text-base leading-snug font-semibold text-ink fit:max-w-none fit:text-sm"
    >
      {children}
    </p>
  );
}

export function HowToRead({ children }: { children: React.ReactNode }) {
  return (
    <p className="mt-3 border-t border-line pt-3 text-[13px] text-ink-muted">
      <strong className="font-semibold text-ink">How to read this:</strong>{" "}
      {children}
    </p>
  );
}

/** A titled panel of one analysis view; the heading names the region. */
export function AnalysisPanel({
  id,
  title,
  description,
  answer,
  howToRead,
  actions,
  fill = false,
  quietAnswer = false,
  className,
  children,
}: {
  id: string;
  title: string;
  description?: React.ReactNode;
  /** The one-sentence answer above the chart or table. */
  answer?: React.ReactNode;
  howToRead?: React.ReactNode;
  actions?: React.ReactNode;
  /**
   * On a screen that fits the page to the window, stretch to the height of the cell and let the
   * body scroll inside the panel instead of the page scrolling.
   */
  fill?: boolean;
  /** Keep the answer for screen readers only; the chart and the page's tiles say it visually. */
  quietAnswer?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  const titleId = `${id}-title`;
  // A panel that fills the window keeps its title and answer, and moves the explanation behind
  // an "i" beside the title: it is still read by screen readers, just not taking up the room.
  const explained = fill && (description || howToRead);
  return (
    <GlassPanel
      as="section"
      aria-labelledby={titleId}
      className={cn(
        "min-w-0",
        fill && "fit:flex fit:h-full fit:min-h-0 fit:flex-col",
        className,
      )}
    >
      <PanelHeader
        compact
        title={title}
        titleId={titleId}
        description={explained ? undefined : description}
        actions={
          <>
            {actions}
            {explained && (
              <InfoTip label={`About ${title}`}>
                {description && <span className="block">{description}</span>}
                {howToRead && (
                  <span className="mt-1 block">
                    <strong className="font-semibold">How to read this:</strong>{" "}
                    {howToRead}
                  </span>
                )}
              </InfoTip>
            )}
          </>
        }
        className="fit:shrink-0"
      />
      {explained && (
        <p className="sr-only">
          {description} {howToRead}
        </p>
      )}
      {answer && (
        <p
          className={
            quietAnswer
              ? "sr-only"
              : "mb-3 max-w-prose text-sm font-medium text-ink fit:shrink-0"
          }
        >
          {answer}
        </p>
      )}
      {fill ? (
        <div
          role="group"
          aria-labelledby={titleId}
          tabIndex={0}
          className="rounded-xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:min-h-0 fit:flex-1 fit:overflow-auto"
        >
          {children}
        </div>
      ) : (
        <>
          {children}
          {howToRead && <HowToRead>{howToRead}</HowToRead>}
        </>
      )}
    </GlassPanel>
  );
}

/** The icon for a headline figure, by its id; a figure with no icon here shows none. */
const FIGURE_ICONS: Record<string, LucideIcon> = {
  reports: FileText,
  samples: Gauge,
  batches: Package,
  days: CalendarDays,
  payload: HardDrive,
  disk: Database,
  pace: TrendingUp,
};

export type Figure = {
  id: string;
  value: string;
  label: string;
  /** An estimate, labelled as one. */
  estimate?: boolean;
};

/** Headline figures: each value with the words that say what it counts. */
export function FigureGrid({
  figures,
  label,
  className,
}: {
  figures: readonly Figure[];
  label: string;
  className?: string;
}) {
  return (
    <ul
      aria-label={label}
      className={cn(
        "grid grid-cols-1 gap-2 min-[30rem]:grid-cols-2 lg:grid-cols-4",
        className,
      )}
    >
      {figures.map((figure) => {
        const Icon = FIGURE_ICONS[figure.id];
        return (
          <li
            key={figure.id}
            className={cn(
              "glass-inset flex items-center gap-2.5 rounded-xl px-3 py-2 fit:py-1.5",
              figure.estimate && "border border-dashed border-line",
            )}
          >
            {Icon && (
              <span
                aria-hidden
                className="glass-raised grid size-8 shrink-0 place-items-center rounded-lg text-brand-ink"
              >
                <Icon className="size-4" />
              </span>
            )}
            <div className="min-w-0">
              <p className="text-xl font-semibold tracking-tight text-ink tabular-nums">
                {figure.value}
              </p>
              <p className="text-[13px] leading-snug text-ink-muted">
                {figure.label}
                {figure.estimate && (
                  <span className="ml-1 rounded-full bg-bar-track px-1.5 text-[11px] font-medium text-ink">
                    estimate
                  </span>
                )}
              </p>
            </div>
          </li>
        );
      })}
    </ul>
  );
}

export type KeyItem = { id: string; label: string; swatch: React.ReactNode };

/** A colour key; each colour keeps one meaning across the admin analyses. */
export function ColorKey({
  items,
  label,
}: {
  items: readonly KeyItem[];
  label: string;
}) {
  return (
    <ul
      aria-label={label}
      className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-ink-muted"
    >
      {items.map((item) => (
        <li key={item.id} className="inline-flex items-center gap-1.5">
          {item.swatch}
          {item.label}
        </li>
      ))}
    </ul>
  );
}

export function Swatch({ className }: { className: string }) {
  return (
    <i
      aria-hidden
      className={cn("inline-block size-3 shrink-0 rounded-sm", className)}
    />
  );
}

/** The polite line that reads out the hovered or focused mark of a chart. */
export function Readout({
  id,
  text,
  idle,
}: {
  id: string;
  text: string | null;
  idle: string;
}) {
  return (
    <p id={id} aria-live="polite" className="min-h-10 text-[13px] text-ink">
      {text ?? <span className="text-ink-muted">{idle}</span>}
    </p>
  );
}

/** A details table under a chart: the same numbers, for reading row by row. */
export function ChartDetails({
  summary,
  children,
}: {
  summary: string;
  children: React.ReactNode;
}) {
  return (
    <details className="mt-3 text-[13px]">
      <summary className="cursor-pointer text-ink-muted">{summary}</summary>
      <div
        role="region"
        aria-label={`${summary}, scrolls when long`}
        tabIndex={0}
        className="glass-inset mt-2 max-h-72 overflow-auto rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
      >
        {children}
      </div>
    </details>
  );
}

/**
 * The scroll container of an `aw-stack-table`. Below 48rem the table stacks into one card per
 * row; between that and a width that fits every column, it scrolls sideways inside this
 * labelled, focusable region so the page itself never does.
 */
export function StackTableRegion({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div
      role="region"
      aria-label={`${label}, scrolls sideways when narrow`}
      tabIndex={0}
      className="overflow-x-auto rounded-lg focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
    >
      {children}
    </div>
  );
}
