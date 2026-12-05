"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { revokeKeyAsAdminAction } from "@/lib/admin-actions";
import { formatKeyTime, type KeyRow } from "@/lib/own-keys";
import { cn } from "@/lib/utils";
import { KeyStatus } from "../settings/key-list";
import { ConfirmSheet } from "./confirm-sheet";
import { StatusLine } from "./status-line";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "./table-region";
import { useConfirmFlow } from "./use-confirm-flow";

/**
 * An enterprise's SDK keys as a platform admin sees them: prefix only, never the secret.
 * Revoking asks for confirmation; revoked keys stay listed but muted.
 */
export function KeyTable({ keys }: { keys: readonly KeyRow[] }) {
  const flow = useConfirmFlow<KeyRow>();

  if (keys.length === 0)
    return (
      <p className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted">
        No SDK keys
        <span className="mt-1 block">
          The enterprise&apos;s members create keys from their Settings page.
        </span>
      </p>
    );

  return (
    <div className="space-y-3">
      <StatusLine notice={flow.notice} statusRef={flow.statusRef} />
      <TableRegion label="SDK key table" caption="SDK keys, active first">
        <thead>
          <tr>
            <th scope="col">Name</th>
            <th scope="col">Status</th>
            <th scope="col">Prefix</th>
            <th scope="col">Created</th>
            <th scope="col">Last used</th>
          </tr>
        </thead>
        <tbody>
          {keys.map((row) => (
            <tr
              key={row.keyId}
              data-revoked={row.revoked || undefined}
              className={cn(row.revoked && "text-ink-muted")}
            >
              <RowHeader>{row.name}</RowHeader>
              <td className={CELL_CLASS}>
                <div className="flex flex-col items-start gap-2">
                  <KeyStatus row={row} />
                  {!row.revoked && (
                    <Button
                      type="button"
                      variant="glass"
                      size="pill"
                      aria-label={`Revoke key ${row.name}`}
                      onClick={(event) => flow.ask(row, event.currentTarget)}
                    >
                      Revoke
                    </Button>
                  )}
                </div>
              </td>
              <td className={cn(CELL_CLASS, "font-mono")}>
                {row.visiblePrefix}
              </td>
              <td className={WRAP_CELL_CLASS}>
                <time dateTime={row.createdAt}>
                  {formatKeyTime(row.createdAt)}
                </time>
              </td>
              <td className={WRAP_CELL_CLASS}>
                {row.lastUsedAt ? (
                  <time dateTime={row.lastUsedAt}>
                    {formatKeyTime(row.lastUsedAt)}
                  </time>
                ) : (
                  "never"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </TableRegion>
      <ConfirmSheet
        open={flow.open}
        title={`Revoke “${flow.target?.name}”?`}
        description={
          <>
            Any SDK or service using this key (
            <span className="font-mono">{flow.target?.visiblePrefix}</span>)
            stops being accepted as soon as it is revoked. This cannot be
            undone; the key stays in the list as revoked.
          </>
        }
        confirmLabel="Revoke key"
        pendingLabel="Revoking"
        run={async () => {
          if (!flow.target) throw new Error("No key is selected.");
          return revokeKeyAsAdminAction(flow.target.keyId);
        }}
        onSuccess={(result) =>
          flow.succeed(result.message ?? "The key was revoked.")
        }
        onClose={flow.close}
        onCloseFocus={flow.onCloseFocus}
      />
    </div>
  );
}
