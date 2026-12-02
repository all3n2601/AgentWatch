"use client";

import * as React from "react";

/**
 * State shared by the admin tables' confirm sheets: which row is being confirmed, the status
 * line that announces the result, and where focus goes when the sheet closes. The sheet has
 * no trigger element, so Radix cannot return focus itself.
 */
export function useConfirmFlow<T>() {
  const [target, setTarget] = React.useState<T | null>(null);
  const [open, setOpen] = React.useState(false);
  const [notice, setNotice] = React.useState<string | null>(null);
  const statusRef = React.useRef<HTMLParagraphElement>(null);
  const openerRef = React.useRef<HTMLElement | null>(null);
  const afterClose = React.useRef<"opener" | "status" | "none">("opener");

  return {
    /** Kept after the sheet closes so its title does not blank while it slides out. */
    target,
    open,
    notice,
    statusRef,
    ask(next: T, opener: HTMLElement) {
      openerRef.current = opener;
      afterClose.current = "opener";
      setNotice(null);
      setTarget(next);
      setOpen(true);
    },
    close() {
      setOpen(false);
    },
    /** The action worked: announce `message` and move focus to the status line. */
    succeed(message: string) {
      afterClose.current = "status";
      setNotice(message);
    },
    /** The action worked and something else (a one-time link notice) takes focus. */
    handOffFocus() {
      afterClose.current = "none";
    },
    /** Announce a result without a sheet (a one-click action). */
    announce(message: string | null) {
      setNotice(message);
    },
    /** Pass to the sheet's `onCloseAutoFocus`. */
    onCloseFocus(event: Event) {
      event.preventDefault();
      const next = afterClose.current;
      afterClose.current = "opener";
      if (next === "status") statusRef.current?.focus();
      else if (next === "opener") openerRef.current?.focus();
    },
  };
}
