import * as React from "react";
import { cn } from "@/lib/utils";

/**
 * A table's scroll container. A wide table scrolls inside this labelled, focusable region so
 * the page itself never scrolls sideways, and keyboard users can scroll it with the arrow keys.
 */
export function TableRegion({
  label,
  caption,
  children,
}: {
  /** Names the region for assistive technology, e.g. "Users table". */
  label: string;
  /** Screen-reader caption for the table. */
  caption: string;
  children: React.ReactNode;
}) {
  return (
    <div
      role="region"
      aria-label={`${label}, scrolls sideways when narrow`}
      tabIndex={0}
      className="glass-inset relative overflow-x-auto rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
    >
      <table className="aw-table aw-dense">
        <caption className="sr-only">{caption}</caption>
        {children}
      </table>
    </div>
  );
}

/** A row's identifying cell: wraps long values instead of widening the table. */
export const ROW_HEADER_CLASS =
  "max-w-56 min-w-40 border-b border-[var(--table-row-border)] !text-[13px] !font-medium !tracking-normal whitespace-normal text-inherit [overflow-wrap:anywhere]";
/** A data cell that may wrap. */
export const WRAP_CELL_CLASS = "min-w-28 !text-[13px] whitespace-normal";
/** A data cell that stays on one line. */
export const CELL_CLASS = "!text-[13px]";

export function RowHeader({ className, ...props }: React.ComponentProps<"th">) {
  return (
    <th scope="row" className={cn(ROW_HEADER_CLASS, className)} {...props} />
  );
}
