import Link from "next/link";
import { CircleCheck, PauseCircle } from "lucide-react";
import { StatusBadge } from "@/components/ui/status-badge";
import type { EnterpriseRow } from "@/lib/admin-data";
import { formatKeyTime } from "@/lib/own-keys";
import { routes } from "@/lib/routes";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "./table-region";

const NUMBER_CELL_CLASS = `${CELL_CLASS} text-right`;

/**
 * Every enterprise with its recorded totals. A count of 0 is a measured zero; "none recorded"
 * means the enterprise has no run to date a last-recorded time from.
 */
export function EnterpriseTable({
  enterprises,
}: {
  enterprises: readonly EnterpriseRow[];
}) {
  return (
    <TableRegion
      fill
      label="Enterprises table"
      caption="Enterprises and their totals"
    >
      <thead>
        <tr>
          <th scope="col">Name</th>
          <th scope="col">Slug</th>
          <th scope="col">Status</th>
          <th scope="col" className="text-right">
            Runs
          </th>
          <th scope="col">Last recorded</th>
          <th scope="col" className="text-right">
            Users
          </th>
          <th scope="col" className="text-right">
            Active keys
          </th>
          <th scope="col" className="text-right">
            Declared GPUs
          </th>
        </tr>
      </thead>
      <tbody>
        {enterprises.map((row) => (
          <tr key={row.enterpriseId}>
            <RowHeader>
              <Link
                href={routes.adminEnterprise(row.enterpriseId)}
                className="inline-flex min-h-11 items-center font-medium text-brand-ink underline underline-offset-2"
              >
                {row.name}
              </Link>
            </RowHeader>
            <td className={`${CELL_CLASS} font-mono`}>{row.slug}</td>
            <td className={CELL_CLASS}>
              {row.status === "active" ? (
                <StatusBadge label="Active" tone="success" icon={CircleCheck} />
              ) : (
                <StatusBadge
                  label="Suspended"
                  tone="warning"
                  icon={PauseCircle}
                />
              )}
            </td>
            <td className={NUMBER_CELL_CLASS}>{row.runCount}</td>
            <td className={WRAP_CELL_CLASS}>
              {row.lastRunAt ? (
                <time dateTime={row.lastRunAt}>
                  {formatKeyTime(row.lastRunAt)}
                </time>
              ) : (
                "none recorded"
              )}
            </td>
            <td className={NUMBER_CELL_CLASS}>{row.userCount}</td>
            <td className={NUMBER_CELL_CLASS}>{row.activeKeyCount}</td>
            <td className={NUMBER_CELL_CLASS}>
              {row.declaredGpuCount === null
                ? "not declared"
                : row.declaredGpuCount}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
