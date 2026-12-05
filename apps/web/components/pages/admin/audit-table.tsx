import type { AuditRow } from "@/lib/admin-data";
import { formatKeyTime } from "@/lib/own-keys";
import { CELL_CLASS, TableRegion, WRAP_CELL_CLASS } from "./table-region";

/**
 * One page of audit events, newest first. Every value is plain text that React escapes; the
 * detail is already a hidden-secrets text line (lib/admin-data.ts `formatAuditDetail`).
 */
export function AuditTable({ events }: { events: readonly AuditRow[] }) {
  return (
    <TableRegion
      label="Audit events table"
      caption="Audit events, newest first"
    >
      <thead>
        <tr>
          <th scope="col">Time</th>
          <th scope="col">Actor</th>
          <th scope="col">Action</th>
          <th scope="col">Target</th>
          <th scope="col">Detail</th>
        </tr>
      </thead>
      <tbody>
        {events.map((event) => (
          <tr key={event.eventId} className="align-top">
            <td className={WRAP_CELL_CLASS}>
              <time dateTime={event.at}>{formatKeyTime(event.at)}</time>
            </td>
            <td
              className={`${WRAP_CELL_CLASS} min-w-36 [overflow-wrap:anywhere]`}
            >
              {event.actor ? (
                event.actor.email ? (
                  <>
                    {event.actor.email}
                    <span className="block font-mono text-xs text-ink-muted">
                      {event.actor.userId}
                    </span>
                  </>
                ) : (
                  <span className="font-mono">{event.actor.userId}</span>
                )
              ) : (
                <span className="text-ink-muted">no signed-in user</span>
              )}
            </td>
            <td className={`${CELL_CLASS} font-mono`}>{event.action}</td>
            <td
              className={`${WRAP_CELL_CLASS} min-w-36 font-mono [overflow-wrap:anywhere]`}
            >
              {event.target ?? <span className="text-ink-muted">none</span>}
            </td>
            <td
              className={`${WRAP_CELL_CLASS} min-w-56 [overflow-wrap:anywhere]`}
            >
              {event.detail || <span className="text-ink-muted">none</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </TableRegion>
  );
}
