"use client";

import * as React from "react";
import type { LucideIcon } from "lucide-react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { cn } from "@/lib/utils";

export interface FilterOption {
  value: string;
  label: string;
}

/**
 * Glass filter trigger over the existing Radix select. `caption` renders the
 * two-line form ("Task / All tasks"); without it the label is the trigger text
 * until a value is chosen, and stays the accessible name either way.
 */
function FilterSelect({
  label,
  caption = false,
  compact = false,
  icon: Icon,
  value,
  onValueChange,
  options,
  placeholder,
  onOpenChange,
  onClosed,
  className,
}: {
  label: string;
  caption?: boolean;
  /** A 40px single-line trigger, for dense toolbars. */
  compact?: boolean;
  icon?: LucideIcon;
  value: string | undefined;
  onValueChange: (value: string) => void;
  options: readonly FilterOption[];
  placeholder?: string;
  /**
   * The option list opened or started to close. A value can also change while the list is
   * closed (typing on the focused trigger selects by typeahead), and no close follows that.
   */
  onOpenChange?: (open: boolean) => void;
  /**
   * Called once the option list has closed and left the page (after its exit animation), for
   * work that must not start while the list is still on screen.
   */
  onClosed?: () => void;
  className?: string;
}) {
  return (
    <Select
      value={value}
      onValueChange={onValueChange}
      onOpenChange={onOpenChange}
    >
      <SelectTrigger
        aria-label={label}
        className={cn(
          "glass-raised h-12! min-w-0 gap-3 rounded-2xl border-line px-4 text-[15px] text-ink dark:bg-glass-strong dark:hover:bg-glass",
          caption && "h-14! min-w-48 justify-between",
          compact && "h-10! gap-2 px-3 text-sm",
          className,
        )}
      >
        {Icon && (
          <Icon
            className={cn("text-ink!", compact ? "size-4" : "size-5")}
            aria-hidden
          />
        )}
        {caption ? (
          <span className="flex min-w-0 flex-1 flex-col items-start leading-tight">
            <span className="text-xs text-ink-muted">{label}</span>
            <SelectValue
              placeholder={placeholder ?? `All ${label.toLowerCase()}`}
            />
          </span>
        ) : (
          <SelectValue placeholder={placeholder ?? label} />
        )}
      </SelectTrigger>
      <SelectContent
        className="rounded-xl border-line bg-glass-strong backdrop-blur-xl"
        onCloseAutoFocus={onClosed}
      >
        {options.map((option) => (
          <SelectItem key={option.value} value={option.value}>
            {option.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/**
 * Handlers for a FilterSelect whose choice navigates. A choice made in the open list waits
 * until the list has left the page: navigating at once let the new page's render hold the
 * closing list on screen until it finished loading. A choice made by typing on the closed
 * trigger has no list to wait for and is passed on at once. Escape chooses nothing.
 */
function useNavigatingChoice(onChoose: (value: string) => void) {
  const chosen = React.useRef<string | null>(null);
  const listOpen = React.useRef(false);
  return {
    onValueChange: (value: string) => {
      if (listOpen.current) chosen.current = value;
      else onChoose(value);
    },
    onOpenChange: (open: boolean) => {
      listOpen.current = open;
      // A new list starts with no choice; Escape then leaves the value as it is.
      if (open) chosen.current = null;
    },
    onClosed: () => {
      const value = chosen.current;
      chosen.current = null;
      if (value !== null) onChoose(value);
    },
  };
}

export { FilterSelect, useNavigatingChoice };
