import Link from "next/link";
import { StatusBadge } from "@/components/ui/status-badge";
import type { RecentRunRow } from "@/lib/admin-data";
import { formatKeyTime } from "@/lib/own-keys";
import { routes } from "@/lib/routes";
import {
  CELL_CLASS,
  RowHeader,
  TableRegion,
  WRAP_CELL_CLASS,
} from "./table-region";

const stateLabel = (state: string) =>
  state.charAt(0).toUpperCase() + state.slice(1);

/** The enterprise's newest live runs, each linking to its run page. */
export function RecentRuns({ runs }: { runs: readonly RecentRunRow[] }) {
  return (
    <TableRegion
      fill
      label="Recent runs table"
      caption="Recent live runs, newest first"
    >
      <thead>
        <tr>
          <th scope="col">Run</th>
          <th scope="col">State</th>
          <th scope="col">Started</th>
          <th scope="col">Updated</th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => (
          <tr key={run.runId}>
            <RowHeader>
              <Link
                href={routes.run(run.runId)}
                className="inline-flex min-h-11 items-center font-medium text-brand-ink underline underline-offset-2"
              >
                {run.taskId}
              </Link>
              <span className="block font-mono text-xs font-normal text-ink-muted">
                {run.runId}
              </span>
            </RowHeader>
            <td className={CELL_CLASS}>
              <StatusBadge label={stateLabel(run.state)} appearance="plain" />
            </td>
            <td className={WRAP_CELL_CLASS}>
              <time dateTime={run.createdAt}>
                {formatKeyTime(run.createdAt)}
              </time>
            </td>
            <td className={WRAP_CELL_CLASS}>
              <time dateTime={run.updatedAt}>
                {formatKeyTime(run.updatedAt)}
              </time>
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
