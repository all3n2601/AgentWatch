"use client";

import * as React from "react";
import { Info } from "lucide-react";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";

/**
 * A round "i" button that explains how something works, for detail that would otherwise take
 * a second subtitle line. It opens on hover and keyboard focus like any tooltip, and also on
 * click or tap, because touch screens have no hover; Escape or a press elsewhere closes it.
 * While open, the explanation is the button's accessible description.
 */
export function InfoTip({
  label,
  children,
  className,
}: {
  /** The button's accessible name, e.g. "About this page". */
  label: string;
  children: React.ReactNode;
  className?: string;
}) {
  const [open, setOpen] = React.useState(false);
  return (
    <Tooltip open={open} onOpenChange={setOpen}>
      <TooltipTrigger asChild>
        <button
          type="button"
          aria-label={label}
          // Radix closes a tooltip on click; a click here opens it instead.
          onClick={(event) => {
            event.preventDefault();
            setOpen(true);
          }}
          className={cn(
            // 44 px target; the negative margin keeps it from heightening the text line.
            "-my-3 inline-flex size-11 shrink-0 items-center justify-center rounded-full align-middle text-ink-muted transition-colors outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40",
            className,
          )}
        >
          <Info className="size-4" aria-hidden />
        </button>
      </TooltipTrigger>
      <TooltipContent
        side="bottom"
        sideOffset={4}
        collisionPadding={12}
        className="max-w-xs text-left text-sm leading-snug"
      >
        {children}
      </TooltipContent>
    </Tooltip>
  );
}
