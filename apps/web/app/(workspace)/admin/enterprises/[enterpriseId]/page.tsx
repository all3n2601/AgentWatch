import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { ArrowLeft } from "lucide-react";
import {
  AdminSection,
  SectionLoading,
} from "@/components/pages/admin/admin-section";
import { EnterpriseProfileSection } from "@/components/pages/admin/enterprise-profile-section";
import { EnterpriseKeysSection } from "@/components/pages/admin/enterprise-keys-section";
import { EnterpriseRunsSection } from "@/components/pages/admin/enterprise-runs-section";
import { EnterpriseUsersSection } from "@/components/pages/admin/enterprise-users-section";
import { InviteForm } from "@/components/pages/admin/invite-form";
import { StatusControl } from "@/components/pages/admin/status-control";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { UnavailableState } from "@/components/widgets/state-views";
import { isEnterpriseId } from "@/lib/admin-data";
import { loadEnterprise } from "@/lib/admin-data-server";
import { formatKeyTime } from "@/lib/own-keys";
import { requirePageIdentityAdmin } from "@/lib/page-guards";
import { ADMIN_PATHS } from "@/lib/routes";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Enterprise",
  description: "An enterprise's status, users, SDK keys and recent runs",
};

function BackLink() {
  return (
    <Button asChild variant="glass" size="pill" className="w-fit">
      <Link href={ADMIN_PATHS.admin}>
        <ArrowLeft aria-hidden />
        All enterprises
      </Link>
    </Button>
  );
}

export default async function EnterprisePage({
  params,
}: {
  params: Promise<{ enterpriseId: string }>;
}) {
  await requirePageIdentityAdmin();
  const { enterpriseId } = await params;
  // The id is a UUID in the worker's contract; anything else cannot be an enterprise.
  if (!isEnterpriseId(enterpriseId)) notFound();
  const lookup = await loadEnterprise(enterpriseId);
  if (lookup.status === "not_found") notFound();
  if (lookup.status === "unavailable")
    return (
      <WorkspacePage>
        <div className="space-y-4">
          <BackLink />
          <UnavailableState
            title="Enterprise unavailable"
            reason={`${lookup.message} The enterprise may still exist.`}
          />
        </div>
      </WorkspacePage>
    );
  const { enterprise } = lookup;
  const id = enterprise.enterpriseId;
  return (
    <WorkspacePage>
      <div className="space-y-4">
        <BackLink />
        <PageHeader
          compact
          title={
            <span className="[overflow-wrap:anywhere]">{enterprise.name}</span>
          }
          description={
            <>
              Slug <span className="font-mono">{enterprise.slug}</span> ·
              created{" "}
              <time dateTime={enterprise.createdAt}>
                {formatKeyTime(enterprise.createdAt)}
              </time>
            </>
          }
          scope={`${enterprise.runCount} recorded runs · ${enterprise.userCount} users · ${enterprise.activeKeyCount} active keys`}
        />
        <AdminSection id="status" title="Status">
          <StatusControl
            enterpriseId={id}
            name={enterprise.name}
            status={enterprise.status}
          />
        </AdminSection>
        <AdminSection
          id="profile"
          title="Declared profile"
          description="What an admin declared about this enterprise. Declared, not measured."
        >
          <Suspense fallback={<SectionLoading label="Loading the profile" />}>
            <EnterpriseProfileSection enterpriseId={id} />
          </Suspense>
        </AdminSection>
        <AdminSection
          id="invite"
          title="Invite a member"
          description="Creates a one-time sign-up link for this enterprise."
        >
          <InviteForm
            enterpriseId={id}
            enterpriseName={enterprise.name}
            suspended={enterprise.status === "suspended"}
          />
        </AdminSection>
        <AdminSection id="users" title="Users">
          <Suspense fallback={<SectionLoading label="Loading users" />}>
            <EnterpriseUsersSection enterpriseId={id} />
          </Suspense>
        </AdminSection>
        <AdminSection
          id="keys"
          title="SDK keys"
          description="Only the visible prefix is stored and shown; a key's secret is shown once, to the member who creates it."
        >
          <Suspense fallback={<SectionLoading label="Loading SDK keys" />}>
            <EnterpriseKeysSection enterpriseId={id} />
          </Suspense>
        </AdminSection>
        <AdminSection
          id="runs"
          title="Recent runs"
          description="Live runs recorded by this enterprise, newest first."
        >
          <Suspense fallback={<SectionLoading label="Loading recent runs" />}>
            <EnterpriseRunsSection enterpriseId={id} />
          </Suspense>
        </AdminSection>
      </div>
    </WorkspacePage>
  );
}
