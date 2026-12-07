"use client";

import * as React from "react";
import { Button } from "@/components/ui/button";
import { revokeKeyAsAdminAction } from "@/lib/admin-actions";
import { bulkOutcome, runBulk } from "@/lib/bulk-run";
import { formatKeyTime, type KeyRow } from "@/lib/own-keys";
import { cn } from "@/lib/utils";
import { KeyStatus } from "../settings/key-list";
import { BulkBar, RowCheckbox, useSelection } from "./bulk-select";
import { ConfirmSheet } from "./confirm-sheet";
import { QuickFilter, SearchBox } from "./list/list-controls";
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
type KeyFilter = "all" | "active" | "revoked";

const KEY_NOUN = { one: "key", many: "keys" };
const MAX_QUERY_LENGTH = 80;

export function KeyTable({ keys }: { keys: readonly KeyRow[] }) {
  const flow = useConfirmFlow<KeyRow>();
  const bulk = useConfirmFlow<KeyRow[]>();
  const [query, setQuery] = React.useState("");
  const [filter, setFilter] = React.useState<KeyFilter>("all");
  const needle = query.trim().toLowerCase();
  const shown = React.useMemo(
    () =>
      keys.filter(
        (row) =>
          (filter === "all" || (filter === "revoked") === row.revoked) &&
          (needle === "" ||
            row.name.toLowerCase().includes(needle) ||
            row.visiblePrefix.toLowerCase().includes(needle)),
      ),
    [keys, filter, needle],
  );
  // Only an active key can be revoked, so only an active key can be ticked.
  const selectable = shown
    .filter((row) => !row.revoked)
    .map((row) => row.keyId);
  const selection = useSelection(selectable);
  const chosen = shown.filter((row) =>
    selection.selectedIds.includes(row.keyId),
  );
  const activeCount = keys.filter((row) => !row.revoked).length;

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
    <div className="flex flex-col gap-3 fit:h-full fit:min-h-0">
      <div className="flex flex-wrap items-center gap-2 fit:shrink-0">
        <SearchBox
          label="Search this enterprise's SDK keys"
          placeholder="Search by name or prefix…"
          value={query}
          maxLength={MAX_QUERY_LENGTH}
          onChange={setQuery}
          className="min-w-48 flex-1 md:max-w-xs"
        />
        <div
          role="group"
          aria-label="Filter keys by status"
          className="flex gap-2"
        >
          <QuickFilter
            label="Active"
            count={activeCount}
            pressed={filter === "active"}
            onPressedChange={(on) => setFilter(on ? "active" : "all")}
          />
          <QuickFilter
            label="Revoked"
            count={keys.length - activeCount}
            pressed={filter === "revoked"}
            onPressedChange={(on) => setFilter(on ? "revoked" : "all")}
          />
        </div>
      </div>
      {chosen.length > 0 && (
        <BulkBar
          count={chosen.length}
          noun={KEY_NOUN}
          onClear={selection.clear}
        >
          <Button
            type="button"
            variant="glass"
            size="pill"
            onClick={(event) => bulk.ask(chosen, event.currentTarget)}
          >
            Revoke {chosen.length}
          </Button>
        </BulkBar>
      )}
      <StatusLine notice={flow.notice} statusRef={flow.statusRef} />
      <StatusLine notice={bulk.notice} statusRef={bulk.statusRef} />
      {shown.length === 0 && (
        <p className="glass-inset rounded-xl px-4 py-6 text-center text-sm text-ink-muted">
          No key matches. Change the search or the filter.
        </p>
      )}
      <TableRegion fill label="SDK key table" caption="SDK keys, active first">
        <thead>
          <tr>
            <th scope="col" className="w-10">
              <RowCheckbox
                label="Select all shown active keys"
                checked={
                  selectable.length > 0 &&
                  selection.stateOf(selectable) === "all"
                }
                indeterminate={selection.stateOf(selectable) === "some"}
                onChange={(on) => selection.setAll(selectable, on)}
              />
            </th>
            <th scope="col">Name</th>
            <th scope="col">Status</th>
            <th scope="col">Prefix</th>
            <th scope="col">Created</th>
            <th scope="col">Last used</th>
          </tr>
        </thead>
        <tbody>
          {shown.map((row) => (
            <tr
              key={row.keyId}
              data-revoked={row.revoked || undefined}
              className={cn(row.revoked && "text-ink-muted")}
            >
              <td className="w-10">
                {!row.revoked && (
                  <RowCheckbox
                    label={`Select key ${row.name}`}
                    checked={selection.isSelected(row.keyId)}
                    onChange={() => selection.toggle(row.keyId)}
                  />
                )}
              </td>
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
      <ConfirmSheet
        open={bulk.open}
        title={`Revoke ${bulk.target?.length} ${bulk.target?.length === 1 ? "key" : "keys"}?`}
        description={
          <>
            Every SDK or service using one of these keys stops being accepted as
            soon as it is revoked. This cannot be undone; the keys stay in the
            list as revoked. They are revoked one after another, and the result
            names any that could not be.
          </>
        }
        confirmLabel="Revoke selected"
        pendingLabel="Revoking"
        run={async () => {
          if (!bulk.target) throw new Error("No keys are selected.");
          const result = await runBulk(
            bulk.target,
            (row) => revokeKeyAsAdminAction(row.keyId),
            (row) => row.name,
          );
          return bulkOutcome("revoked", KEY_NOUN, result);
        }}
        onSuccess={(result) => {
          selection.clear();
          bulk.succeed(result.message ?? "Done.");
        }}
        onClose={bulk.close}
        onCloseFocus={bulk.onCloseFocus}
      />
    </div>
  );
}
