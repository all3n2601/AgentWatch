import Link from "next/link";
import { ArrowRight } from "lucide-react";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/widgets/state-views";
import { RECENT_AUDIT_LIMIT, type AuditRow } from "@/lib/admin-data";
import { ADMIN_PATHS } from "@/lib/routes";
import { AuditTable } from "../audit-table";

/** The newest audit events through the Audit log's own table, so redaction is not repeated. */
export function RecentActivity({ events }: { events: readonly AuditRow[] }) {
  return (
    <div className="space-y-3">
      {events.length === 0 ? (
        <EmptyState
          title="No audit events yet"
          detail="Events appear as admins and members change accounts, invites and keys."
          className="py-6"
        />
      ) : (
        <AuditTable events={events.slice(0, RECENT_AUDIT_LIMIT)} />
      )}
      <Button asChild variant="glass" size="pill">
        <Link href={ADMIN_PATHS.audit}>
          Open the audit log
          <ArrowRight aria-hidden />
        </Link>
      </Button>
    </div>
  );
}
