"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { AdminAlert } from "./admin-alert";

/** What a confirmed action returns: the admin Server Actions' result shape. */
export type Outcome =
  { status: "ok"; message?: string } | { status: "error"; message: string };

/** A second action offered beside the confirm button, such as signing a user out now. */
export type AlternateAction<R extends Outcome> = {
  label: string;
  pendingLabel: string;
  run: () => Promise<R>;
};

/**
 * Confirms a destructive or security-sensitive action before it is sent. The sheet cannot be
 * dismissed while the call is in flight and every action button is disabled then, so a double
 * tap sends one request. A failure is shown inside the sheet, which stays open. `children`
 * (such as an option the action takes) render below the description; `alternate` adds a second
 * action button beside the confirm button.
 */
export function ConfirmSheet<R extends Outcome>({
  open,
  title,
  description,
  confirmLabel,
  pendingLabel,
  destructive = true,
  run,
  alternate,
  children,
  onSuccess,
  onClose,
  onCloseFocus,
}: {
  open: boolean;
  title: React.ReactNode;
  description: React.ReactNode;
  confirmLabel: string;
  pendingLabel: string;
  destructive?: boolean;
  /** Sends the action for the row being confirmed. */
  run: () => Promise<R>;
  alternate?: AlternateAction<R>;
  children?: React.ReactNode;
  onSuccess: (result: Extract<R, { status: "ok" }>) => void;
  onClose: () => void;
  /** Runs as the sheet returns focus; the caller takes over with `preventDefault`. */
  onCloseFocus: (event: Event) => void;
}) {
  const [pending, startAction] = React.useTransition();
  const [running, setRunning] = React.useState<"confirm" | "alternate">(
    "confirm",
  );
  const [error, setError] = React.useState<string | null>(null);

  function send(which: "confirm" | "alternate", call: () => Promise<R>) {
    setError(null);
    setRunning(which);
    startAction(async () => {
      const result = await call();
      if (result.status === "ok") {
        onSuccess(result as Extract<R, { status: "ok" }>);
        onClose();
      } else setError(result.message);
    });
  }

  function cancel() {
    setError(null);
    onClose();
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(next) => {
        if (!next && !pending) cancel();
      }}
    >
      <SheetContent
        side="bottom"
        showCloseButton={false}
        className="mx-auto max-w-lg rounded-t-2xl border-line"
        onCloseAutoFocus={onCloseFocus}
        onEscapeKeyDown={(event) => pending && event.preventDefault()}
        onInteractOutside={(event) => pending && event.preventDefault()}
      >
        <SheetHeader>
          <SheetTitle className="text-lg [overflow-wrap:anywhere]">
            {title}
          </SheetTitle>
          <SheetDescription asChild>
            <div className="[overflow-wrap:anywhere]">{description}</div>
          </SheetDescription>
        </SheetHeader>
        {children && <div className="px-4">{children}</div>}
        <div aria-live="polite" className="px-4">
          {error && <AdminAlert role="alert">{error}</AdminAlert>}
        </div>
        <SheetFooter className="sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="glass"
            size="pill"
            disabled={pending}
            onClick={cancel}
          >
            Cancel
          </Button>
          {alternate && (
            <Button
              type="button"
              variant="glass"
              size="pill"
              disabled={pending}
              aria-busy={pending && running === "alternate"}
              onClick={() => send("alternate", alternate.run)}
            >
              {pending && running === "alternate"
                ? alternate.pendingLabel
                : alternate.label}
            </Button>
          )}
          <Button
            type="button"
            variant={destructive ? "destructive" : "brand"}
            size="pill"
            disabled={pending}
            aria-busy={pending && running === "confirm"}
            onClick={() => send("confirm", run)}
          >
            {pending && running === "confirm" ? pendingLabel : confirmLabel}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}
