"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { formatCount } from "@/lib/analysis-format";

/**
 * Which rows of a table are ticked. Only ids that are still shown count: a row hidden by the
 * search or a filter is never acted on, so "3 selected" always means three rows in front of you.
 */
export function useSelection(shownIds: readonly string[]) {
  const [ticked, setTicked] = React.useState<ReadonlySet<string>>(new Set());
  const selectedIds = React.useMemo(
    () => shownIds.filter((id) => ticked.has(id)),
    [shownIds, ticked],
  );
  return {
    selectedIds,
    isSelected: (id: string) => ticked.has(id),
    toggle: (id: string) =>
      setTicked((current) => {
        const next = new Set(current);
        if (next.has(id)) next.delete(id);
        else next.add(id);
        return next;
      }),
    setAll: (ids: readonly string[], on: boolean) =>
      setTicked((current) => {
        const next = new Set(current);
        for (const id of ids) {
          if (on) next.add(id);
          else next.delete(id);
        }
        return next;
      }),
    clear: () => setTicked(new Set()),
    /** "none", "some" or "all" of `ids` ticked, for a header checkbox. */
    stateOf: (ids: readonly string[]): "none" | "some" | "all" => {
      const count = ids.filter((id) => ticked.has(id)).length;
      return count === 0 ? "none" : count === ids.length ? "all" : "some";
    },
  };
}

/** A tick box in a table cell, with a 32 px hit area and a name that says what it selects. */
export function RowCheckbox({
  label,
  checked,
  indeterminate = false,
  onChange,
}: {
  label: string;
  checked: boolean;
  indeterminate?: boolean;
  onChange: (checked: boolean) => void;
}) {
  const ref = React.useRef<HTMLInputElement>(null);
  React.useEffect(() => {
    if (ref.current) ref.current.indeterminate = indeterminate;
  }, [indeterminate]);
  return (
    <label className="grid size-8 cursor-pointer place-items-center rounded-lg has-[:focus-visible]:ring-[3px] has-[:focus-visible]:ring-brand/40">
      <input
        ref={ref}
        type="checkbox"
        aria-label={label}
        checked={checked}
        onChange={(event) => onChange(event.target.checked)}
        className="size-4 accent-brand-strong outline-none"
      />
    </label>
  );
}

/** The bar that appears while rows are ticked: how many, the actions, and a way to clear. */
export function BulkBar({
  count,
  noun,
  onClear,
  children,
}: {
  count: number;
  noun: { one: string; many: string };
  onClear: () => void;
  children: React.ReactNode;
}) {
  return (
    <div
      role="group"
      aria-label={`Actions for the selected ${noun.many}`}
      className="glass-inset flex flex-wrap items-center gap-2 rounded-xl px-3 py-2 fit:shrink-0"
    >
      <p aria-live="polite" className="mr-1 text-sm font-semibold text-ink">
        {formatCount(count)} {count === 1 ? noun.one : noun.many} selected
      </p>
      {children}
      <Button
        type="button"
        variant="ghost"
        size="pill"
        className="ml-auto"
        onClick={onClear}
      >
        Clear selection
      </Button>
    </div>
  );
}
