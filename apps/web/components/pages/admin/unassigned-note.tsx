import Link from "next/link";
import { History } from "lucide-react";
import { Button } from "@/components/ui/button";
import { UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import { routes } from "@/lib/routes";

/**
 * Explains the history that belongs to no enterprise. It is shown for every admin, whether or
 * not any exists, and has no controls: unassigned runs cannot be edited or handed to an
 * enterprise from here.
 */
export function UnassignedNote() {
  return (
    <div className="glass-inset flex flex-wrap items-center justify-between gap-3 rounded-xl p-4">
      <div className="flex min-w-0 flex-1 gap-3">
        <History
          className="mt-0.5 size-5 shrink-0 text-ink-subtle"
          aria-hidden
        />
        <p className="min-w-0 text-sm text-ink-muted">
          <strong className="text-ink">
            Unassigned (recorded by platform principals or before accounts)
          </strong>
          . Runs recorded before enterprise accounts existed, or by a platform
          principal, belong to no enterprise. Only platform admins can see this
          history. It is read-only here and cannot be edited or reassigned.
        </p>
      </div>
      <Button asChild variant="glass" size="pill">
        <Link href={routes.runs({ enterprise: UNASSIGNED_SCOPE })}>
          View unassigned runs
        </Link>
      </Button>
    </div>
  );
}
