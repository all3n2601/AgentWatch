"use client";

import * as React from "react";
import {
  ArrowUpDown,
  ChevronLeft,
  ChevronRight,
  LayoutGrid,
  Rows3,
  Search,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { FilterSelect, type FilterOption } from "@/components/ui/filter-select";
import { GlassPanel } from "@/components/ui/glass-panel";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { PAGE_SIZES, pageSlots, type ListPage } from "@/lib/admin-list-page";
import { formatCount } from "@/lib/analysis-format";
import { cn } from "@/lib/utils";

// The controls the Enterprises, Users and SDK keys pages share: tabs with counts, a toolbar
// with search, filters, sort and quick filters, a Table / Cards switch and a pager.

export type ListView = "table" | "cards";

/** Search box. `label` names it for assistive technology; the placeholder is only a hint. */
export function SearchBox({
  label,
  placeholder,
  value,
  maxLength,
  onChange,
  className,
}: {
  label: string;
  placeholder: string;
  value: string;
  maxLength: number;
  onChange: (value: string) => void;
  className?: string;
}) {
  const id = React.useId();
  return (
    <div className={cn("relative min-w-0", className)}>
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <Search
        className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-ink-muted"
        aria-hidden
      />
      <input
        id={id}
        type="search"
        value={value}
        maxLength={maxLength}
        onChange={(event) => onChange(event.target.value)}
        placeholder={placeholder}
        className="glass-raised h-10 w-full rounded-xl pr-3 pl-9 text-sm text-ink outline-none placeholder:text-ink-subtle focus-visible:ring-[3px] focus-visible:ring-brand/40"
      />
    </div>
  );
}

export function SortSelect<T extends string>({
  value,
  options,
  onValueChange,
}: {
  value: T;
  options: readonly { value: T; label: string }[];
  onValueChange: (value: T) => void;
}) {
  const choose = (next: string) => {
    const option = options.find((candidate) => candidate.value === next);
    if (option) onValueChange(option.value);
  };
  return (
    <FilterSelect
      label="Sort by"
      compact
      icon={ArrowUpDown}
      value={value}
      onValueChange={choose}
      options={options as readonly FilterOption[]}
      className="w-full md:w-auto md:min-w-48"
    />
  );
}

export type ListTab<T extends string> = {
  value: T;
  label: string;
  count: number;
};

/**
 * Tabs that narrow one list, each with its count. The list below is the tab panel of whichever
 * tab is selected, so `children` is rendered once, for the current tab.
 */
export function ListTabs<T extends string>({
  label,
  tabs,
  value,
  onValueChange,
  children,
}: {
  label: string;
  tabs: readonly ListTab<T>[];
  value: T;
  onValueChange: (value: T) => void;
  children: React.ReactNode;
}) {
  return (
    <Tabs
      value={value}
      onValueChange={(next) => {
        const tab = tabs.find((candidate) => candidate.value === next);
        if (tab) onValueChange(tab.value);
      }}
      className="gap-3 fit:min-h-0 fit:flex-1"
    >
      <TabsList aria-label={label} variant="underline" className="fit:shrink-0">
        {tabs.map((tab) => (
          <TabsTrigger key={tab.value} value={tab.value}>
            {tab.label}
            <span className="rounded-full bg-bar-track px-1.5 text-xs font-medium text-ink-muted tabular-nums">
              {formatCount(tab.count)}
            </span>
          </TabsTrigger>
        ))}
      </TabsList>
      {/* On a fit screen the toolbar and pager keep their height and the rows between scroll. */}
      <TabsContent
        value={value}
        className="space-y-3 fit:flex fit:min-h-0 fit:flex-1 fit:flex-col fit:gap-3 fit:space-y-0"
      >
        {children}
      </TabsContent>
    </Tabs>
  );
}

/**
 * The cards view's scroll area. On a screen that fits the page to the window it takes the height
 * between the toolbar and the pager and scrolls inside; the table view scrolls through
 * `TableRegion fill` instead.
 */
export function ListBody({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      tabIndex={0}
      className="min-w-0 rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none fit:min-h-0 fit:flex-1 fit:overflow-y-auto"
    >
      {children}
    </div>
  );
}

/** A pill that switches a quick filter on and off, with the number of rows it would show. */
export function QuickFilter({
  label,
  count,
  pressed,
  onPressedChange,
}: {
  label: string;
  count: number;
  pressed: boolean;
  onPressedChange: (pressed: boolean) => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      onClick={() => onPressedChange(!pressed)}
      className={cn(
        "inline-flex h-8 items-center gap-2 rounded-full border px-3 text-[13px] text-ink-muted transition-colors outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
        pressed
          ? "border-success-line bg-brand-soft font-semibold text-ink"
          : "border-line bg-glass",
      )}
    >
      {label}
      <span className="text-xs tabular-nums">{formatCount(count)}</span>
    </button>
  );
}

const VIEW_OPTIONS: { value: ListView; label: string; icon: typeof Rows3 }[] = [
  { value: "table", label: "Table", icon: Rows3 },
  { value: "cards", label: "Cards", icon: LayoutGrid },
];

/** Switches the results between the table and the cards. */
export function ViewToggle({
  value,
  onValueChange,
}: {
  value: ListView;
  onValueChange: (value: ListView) => void;
}) {
  return (
    <div
      role="group"
      aria-label="View"
      className="inline-flex gap-1 rounded-xl border border-line bg-bar-track p-1"
    >
      {VIEW_OPTIONS.map(({ value: option, label, icon: Icon }) => (
        <button
          key={option}
          type="button"
          aria-pressed={value === option}
          onClick={() => onValueChange(option)}
          className={cn(
            "inline-flex h-8 items-center gap-1.5 rounded-lg border border-transparent px-3 text-[13px] text-ink-muted transition-colors outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
            value === option &&
              "border-success-line bg-glass-strong font-semibold text-ink shadow-glow",
          )}
        >
          <Icon className="size-4" aria-hidden />
          {label}
        </button>
      ))}
    </div>
  );
}

/**
 * The search and filter panel: the controls, then the quick filters, then a row with how many
 * rows match and the view switch. `status` is announced when the count changes.
 */
export function ListToolbar({
  label,
  controls,
  quickFilters,
  status,
  view,
}: {
  /** Names the search landmark, e.g. "Filter users". */
  label: string;
  controls: React.ReactNode;
  quickFilters?: React.ReactNode;
  status: React.ReactNode;
  view: React.ReactNode;
}) {
  return (
    <GlassPanel padding="none" className="overflow-hidden fit:shrink-0">
      <div role="search" aria-label={label} className="space-y-2.5 p-3">
        <div className="grid grid-cols-2 items-center gap-2 md:flex md:flex-wrap">
          {controls}
        </div>
        {quickFilters && (
          <div
            role="group"
            aria-label="Quick filters"
            className="flex flex-wrap gap-2"
          >
            {quickFilters}
          </div>
        )}
      </div>
      <div className="flex flex-wrap items-center justify-between gap-3 border-t border-line px-3 py-2">
        <p
          role="status"
          aria-live="polite"
          className="text-[13px] text-ink-muted tabular-nums"
        >
          {status}
        </p>
        {view}
      </div>
    </GlassPanel>
  );
}

/** Page buttons, the range shown and the rows-per-page choice. */
export function ListFooter({
  noun,
  page,
  pageSize,
  onPageChange,
  onPageSizeChange,
}: {
  /** The plural noun for the count, e.g. "users". */
  noun: string;
  page: ListPage<unknown>;
  pageSize: number;
  onPageChange: (page: number) => void;
  onPageSizeChange: (size: number) => void;
}) {
  const sizeOptions = PAGE_SIZES.map((size) => ({
    value: String(size),
    label: String(size),
  }));
  return (
    <GlassPanel padding="none" className="px-3 py-2 fit:shrink-0">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <nav aria-label={`${noun} pages`} className="flex items-center gap-1">
          <Button
            type="button"
            variant="glass"
            size="icon-round"
            className="size-9"
            aria-label="Previous page"
            disabled={page.page === 0}
            onClick={() => onPageChange(page.page - 1)}
          >
            <ChevronLeft aria-hidden />
          </Button>
          {pageSlots(page.page, page.pageCount).map((slot, index) =>
            slot === "gap" ? (
              <span
                key={`gap-${index}`}
                aria-hidden
                className="px-1 text-ink-muted"
              >
                …
              </span>
            ) : (
              <button
                key={slot}
                type="button"
                aria-label={`Page ${slot + 1}`}
                aria-current={slot === page.page ? "page" : undefined}
                onClick={() => onPageChange(slot)}
                className={cn(
                  "size-9 rounded-full text-[13px] text-ink-muted tabular-nums transition-colors outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
                  slot === page.page &&
                    "bg-brand-strong font-semibold text-white",
                )}
              >
                {slot + 1}
              </button>
            ),
          )}
          <Button
            type="button"
            variant="glass"
            size="icon-round"
            className="size-9"
            aria-label="Next page"
            disabled={page.page >= page.pageCount - 1}
            onClick={() => onPageChange(page.page + 1)}
          >
            <ChevronRight aria-hidden />
          </Button>
        </nav>
        <div className="flex flex-wrap items-center gap-4 text-[13px] text-ink-muted">
          <span className="tabular-nums">
            {page.total === 0
              ? `0 ${noun}`
              : `${formatCount(page.first)}–${formatCount(page.last)} of ${formatCount(page.total)} ${noun}`}
          </span>
          <span className="inline-flex items-center gap-2">
            Rows per page
            <FilterSelect
              label="Rows per page"
              value={String(pageSize)}
              onValueChange={(size) => onPageSizeChange(Number(size))}
              options={sizeOptions}
              compact
              className="w-20"
            />
          </span>
        </div>
      </div>
    </GlassPanel>
  );
}
