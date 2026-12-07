import Link from "next/link";
import { Ban, CircleCheck, TriangleAlert } from "lucide-react";
import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { STALE_AFTER_DAYS, type AdminKeyView } from "@/lib/admin-keys-view";
import { formatKeyTime } from "@/lib/own-keys";
import { routes } from "@/lib/routes";
import { cn } from "@/lib/utils";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "../table-region";

function KeyStatusCell({ row }: { row: AdminKeyView }) {
  if (row.revoked)
    return (
      <span className="inline-flex flex-col gap-0.5">
        <StatusBadge label="Revoked" tone="danger" icon={Ban} />
        {row.revokedAt && (
          <time dateTime={row.revokedAt} className="text-xs text-ink-muted">
            {formatKeyTime(row.revokedAt)}
          </time>
        )}
      </span>
    );
  return (
    <span className="inline-flex flex-col items-start gap-1">
      <StatusBadge label="Active" tone="success" icon={CircleCheck} />
      {row.stale && (
        <StatusBadge
          label={
            row.neverUsed
              ? "Stale: never used"
              : `Stale: ${STALE_AFTER_DAYS}+ days`
          }
          tone="warning"
          icon={TriangleAlert}
        />
      )}
    </span>
  );
}

function LastUsed({ row }: { row: AdminKeyView }) {
  if (row.lastUsedAt === null) return <>Never used</>;
  return (
    <>
      <time dateTime={row.lastUsedAt}>{formatKeyTime(row.lastUsedAt)}</time>
      {row.lastUsedAgo && (
        <span className="block text-xs text-ink-muted">{row.lastUsedAgo}</span>
      )}
    </>
  );
}

/**
 * One page of SDK keys across enterprises: visible prefix only, never a secret or hash.
 * Revoking stays on the enterprise page, which each row links to.
 */
export function AdminKeysTable({ rows }: { rows: readonly AdminKeyView[] }) {
  return (
    <TableRegion
      fill
      label="SDK keys table"
      caption="SDK keys across all enterprises, sorted by enterprise then newest first"
    >
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Prefix</th>
          <th scope="col">Enterprise</th>
          <th scope="col">Created by</th>
          <th scope="col">Created</th>
          <th scope="col">Last used</th>
          <th scope="col">Status</th>
          <th scope="col">
            <span className="sr-only">Actions</span>
          </th>
        </tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr
            key={row.keyId}
            data-revoked={row.revoked || undefined}
            className={cn(row.revoked && "text-ink-muted")}
          >
            <RowHeader>{row.name}</RowHeader>
            <td className={cn(CELL_CLASS, "font-mono")}>{row.visiblePrefix}</td>
            <td className={WRAP_CELL_CLASS}>
              <Link
                href={routes.adminEnterprise(row.enterpriseId)}
                className="inline-flex min-h-11 items-center font-medium text-brand-ink underline underline-offset-2 [overflow-wrap:anywhere]"
              >
                {row.enterpriseName}
              </Link>
            </td>
            <td className={cn(WRAP_CELL_CLASS, "[overflow-wrap:anywhere]")}>
              {row.creatorLabel}
            </td>
            <td className={WRAP_CELL_CLASS}>
              <time dateTime={row.createdAt}>
                {formatKeyTime(row.createdAt)}
              </time>
            </td>
            <td className={WRAP_CELL_CLASS}>
              <LastUsed row={row} />
            </td>
            <td className={CELL_CLASS}>
              <KeyStatusCell row={row} />
            </td>
            <td className={cn(CELL_CLASS, "min-w-0")}>
              <Button asChild variant="glass" size="pill">
                <Link
                  href={routes.adminEnterprise(row.enterpriseId)}
                  aria-label={`Manage key ${row.name} in ${row.enterpriseName}`}
                >
                  Manage
                </Link>
              </Button>
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
