import * as React from "react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { cn } from "@/lib/utils";

// Building blocks shared by the Customer health and Server load pages: every view leads with
// a one-sentence answer that carries the real number and ends with a "How to read this" line.

/** The view's plain-English answer, the first thing read. */
export function Answer({ children }: { children: React.ReactNode }) {
  return (
    <p
      data-slot="analysis-answer"
      className="max-w-prose text-base leading-snug font-semibold text-ink"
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
  className?: string;
  children: React.ReactNode;
}) {
  const titleId = `${id}-title`;
  return (
    <GlassPanel
      as="section"
      aria-labelledby={titleId}
      className={cn("min-w-0", className)}
    >
      <PanelHeader
        compact
        title={title}
        titleId={titleId}
        description={description}
        actions={actions}
      />
      {answer && (
        <p className="mb-3 max-w-prose text-sm font-medium text-ink">
          {answer}
        </p>
      )}
      {children}
      {howToRead && <HowToRead>{howToRead}</HowToRead>}
    </GlassPanel>
  );
}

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
}: {
  figures: readonly Figure[];
  label: string;
}) {
  return (
    <ul
      aria-label={label}
      className="grid grid-cols-1 gap-2 min-[30rem]:grid-cols-2 lg:grid-cols-4"
    >
      {figures.map((figure) => (
        <li
          key={figure.id}
          className={cn(
            "glass-inset rounded-xl px-3 py-2",
            figure.estimate && "border border-dashed border-line",
          )}
        >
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
        </li>
      ))}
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
