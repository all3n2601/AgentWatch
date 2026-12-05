"use client";

import * as React from "react";
import { Ban, CircleCheck, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetFooter,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { StatusBadge, TONE_SURFACE } from "@/components/ui/status-badge";
import { revokeKeyAction } from "@/lib/key-actions";
import { formatKeyTime, type KeyRow } from "@/lib/own-keys";
import { cn } from "@/lib/utils";

export function KeyStatus({ row }: { row: KeyRow }) {
  return row.revoked ? (
    <span className="inline-flex flex-col gap-0.5">
      <StatusBadge label="Revoked" tone="danger" icon={Ban} />
      {row.revokedAt && (
        <time dateTime={row.revokedAt} className="text-xs text-ink-muted">
          {formatKeyTime(row.revokedAt)}
        </time>
      )}
    </span>
  ) : (
    <StatusBadge label="Active" tone="success" icon={CircleCheck} />
  );
}

/**
 * Confirms a revoke before it is sent. The sheet cannot be dismissed while the call is in
 * flight, and the confirm button is disabled then, so a double tap sends one request.
 */
function RevokeSheet({
  target,
  open,
  onClose,
  onRevoked,
  onCloseFocus,
}: {
  /** Kept after `open` turns false so the title does not blank while the sheet slides out. */
  target: KeyRow | null;
  open: boolean;
  onClose: () => void;
  onRevoked: (name: string) => void;
  /** Runs as the sheet returns focus; the caller may take over with `preventDefault`. */
  onCloseFocus: (event: Event) => void;
}) {
  const [pending, startRevoke] = React.useTransition();
  const [error, setError] = React.useState<string | null>(null);

  function confirm(row: KeyRow) {
    setError(null);
    startRevoke(async () => {
      const result = await revokeKeyAction(row.keyId);
      if (result.status === "revoked") {
        onRevoked(row.name);
        onClose();
      } else setError(result.message);
    });
  }

  return (
    <Sheet
      open={open}
      onOpenChange={(open) => {
        if (!open && !pending) {
          setError(null);
          onClose();
        }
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
            Revoke {"“"}
            {target?.name}
            {"”"}?
          </SheetTitle>
          <SheetDescription>
            Any SDK or service using this key (
            <span className="font-mono">{target?.visiblePrefix}</span>) stops
            being accepted as soon as it is revoked. This cannot be undone; the
            key stays in the list as revoked.
          </SheetDescription>
        </SheetHeader>
        <div aria-live="polite" className="px-4">
          {error && (
            <p
              role="alert"
              className={cn(
                "flex items-start gap-2 rounded-xl border px-3 py-2.5 text-sm",
                TONE_SURFACE.danger,
              )}
            >
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />
              <span className="min-w-0 [overflow-wrap:anywhere]">{error}</span>
            </p>
          )}
        </div>
        <SheetFooter className="sm:flex-row sm:justify-end">
          <Button
            type="button"
            variant="glass"
            size="pill"
            disabled={pending}
            onClick={() => {
              setError(null);
              onClose();
            }}
          >
            Cancel
          </Button>
          <Button
            type="button"
            variant="destructive"
            size="pill"
            disabled={pending || target === null}
            aria-busy={pending}
            onClick={() => target && confirm(target)}
          >
            {pending ? "Revoking" : "Revoke key"}
          </Button>
        </SheetFooter>
      </SheetContent>
    </Sheet>
  );
}

/**
 * The enterprise's keys: name, visible prefix, created, last used and status. Revoked keys
 * stay listed but muted. The table scrolls inside its own labelled region so the page does
 * not scroll sideways.
 */
export function KeyList({ keys }: { keys: readonly KeyRow[] }) {
  const [target, setTarget] = React.useState<KeyRow | null>(null);
  const [open, setOpen] = React.useState(false);
  const [notice, setNotice] = React.useState<string | null>(null);
  const statusRef = React.useRef<HTMLParagraphElement>(null);
  const revokedJustNow = React.useRef(false);
  const openerRef = React.useRef<HTMLButtonElement | null>(null);

  if (keys.length === 0)
    return (
      <p className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted">
        No SDK keys yet
        <span className="mt-1 block">
          Create a key above to let an SDK send runs to AgentWatch.
        </span>
      </p>
    );

  return (
    <div className="space-y-2">
      <p
        ref={statusRef}
        tabIndex={-1}
        role="status"
        aria-live="polite"
        className={cn(
          "min-h-5 text-sm text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40",
          !notice && "sr-only",
        )}
      >
        {notice}
      </p>
      <div
        role="region"
        aria-label="SDK key table, scrolls sideways when narrow"
        tabIndex={0}
        className="glass-inset relative overflow-x-auto rounded-xl focus-visible:ring-[3px] focus-visible:ring-brand/40 focus-visible:outline-none"
      >
        <table className="aw-table aw-dense">
          <caption className="sr-only">SDK keys, active first</caption>
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Prefix</th>
              <th scope="col">Created</th>
              <th scope="col">Last used</th>
              <th scope="col">Status</th>
            </tr>
          </thead>
          <tbody>
            {keys.map((row) => (
              <tr
                key={row.keyId}
                data-revoked={row.revoked || undefined}
                className={cn(row.revoked && "text-ink-muted opacity-75")}
              >
                <th
                  scope="row"
                  className="max-w-56 min-w-40 border-b border-[var(--table-row-border)] !text-[13px] !font-medium !tracking-normal whitespace-normal text-inherit [overflow-wrap:anywhere]"
                >
                  {row.name}
                </th>
                <td className="font-mono !text-[13px]">{row.visiblePrefix}</td>
                <td className="min-w-28 !text-[13px] whitespace-normal">
                  <time dateTime={row.createdAt}>
                    {formatKeyTime(row.createdAt)}
                  </time>
                </td>
                <td className="min-w-28 !text-[13px] whitespace-normal">
                  {row.lastUsedAt ? (
                    <time dateTime={row.lastUsedAt}>
                      {formatKeyTime(row.lastUsedAt)}
                    </time>
                  ) : (
                    "never"
                  )}
                </td>
                <td className="!text-[13px]">
                  <div className="flex flex-col items-start gap-2">
                    <KeyStatus row={row} />
                    {!row.revoked && (
                      <Button
                        type="button"
                        variant="glass"
                        size="pill"
                        onClick={(event) => {
                          openerRef.current = event.currentTarget;
                          setNotice(null);
                          setTarget(row);
                          setOpen(true);
                        }}
                        aria-label={`Revoke key ${row.name}`}
                      >
                        Revoke
                      </Button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <RevokeSheet
        target={target}
        open={open}
        onClose={() => setOpen(false)}
        onRevoked={(name) => {
          revokedJustNow.current = true;
          setNotice(`Key “${name}” was revoked.`);
        }}
        onCloseFocus={(event) => {
          // The sheet has no trigger element, so Radix cannot return focus itself. After a
          // revoke the row's button is gone, so the status line says what happened; after a
          // cancel focus goes back to the button that opened the sheet.
          event.preventDefault();
          if (revokedJustNow.current) {
            revokedJustNow.current = false;
            statusRef.current?.focus();
          } else openerRef.current?.focus();
        }}
      />
    </div>
  );
}
