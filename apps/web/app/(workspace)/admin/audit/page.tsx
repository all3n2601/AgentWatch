import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { ArrowLeft, ArrowRight } from "lucide-react";
import { AdminAlert } from "@/components/pages/admin/admin-alert";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { AuditTable } from "@/components/pages/admin/audit-table";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { EmptyState, UnavailableState } from "@/components/widgets/state-views";
import { loadAuditPage } from "@/lib/admin-data-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";
import { routes } from "@/lib/routes";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Audit log",
  description: "Who changed what in enterprise accounts, newest first",
};

/** The audit events or their unavailable/empty state; read after the page shell is sent. */
async function AuditBody({
  before,
}: {
  before: string | string[] | undefined;
}) {
  const page = await loadAuditPage(before);
  if (page.status === "unavailable")
    return (
      <UnavailableState
        title="Audit log unavailable"
        reason={`${page.message} This is not the same as an empty log.`}
      />
    );
  return (
    <div className="space-y-3">
      {page.cursorIgnored && (
        <AdminAlert tone="warning" role="status">
          The page cursor in the link was not valid, so the newest events are
          shown.
        </AdminAlert>
      )}
      {!page.actorsResolved && (
        <AdminAlert tone="warning" role="status">
          The user list could not be read, so actors are shown by id only.
        </AdminAlert>
      )}
      {page.events.length === 0 ? (
        <EmptyState
          title={
            page.before === undefined
              ? "No audit events yet"
              : "No older events"
          }
          detail={
            page.before === undefined
              ? "Events appear as admins and members change accounts, invites and keys."
              : "This is the end of the log."
          }
        />
      ) : (
        <AuditTable events={page.events} />
      )}
      <nav aria-label="Audit log pages" className="flex flex-wrap gap-2">
        {page.before !== undefined && (
          <Button asChild variant="glass" size="pill">
            <Link href={routes.adminAudit()}>
              <ArrowLeft aria-hidden />
              Newest events
            </Link>
          </Button>
        )}
        {page.nextCursor !== null && (
          <Button asChild variant="glass" size="pill">
            <Link href={routes.adminAudit(page.nextCursor)}>
              Older events
              <ArrowRight aria-hidden />
            </Link>
          </Button>
        )}
      </nav>
    </div>
  );
}

export default async function AuditPage({
  searchParams,
}: {
  searchParams: Promise<{ before?: string | string[] }>;
}) {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  const { before } = await searchParams;
  return (
    <WorkspacePage>
      <div className="space-y-6">
        <PageHeader
          title="Audit log"
          description="Account, invite, key and status changes, newest first"
          scope="Events never include secrets or tokens"
        />
        <AdminSubnav current="audit" />
        <Suspense fallback={<SectionLoading label="Loading the audit log" />}>
          <AuditBody before={before} />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
