import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { ArrowLeft, Activity, IdCard, KeyRound, Users } from "lucide-react";
import { FillStack } from "@/components/pages/admin/analysis/fill-layout";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { EnterpriseProfileSection } from "@/components/pages/admin/enterprise-profile-section";
import { EnterpriseKeysSection } from "@/components/pages/admin/enterprise-keys-section";
import { EnterpriseRunsSection } from "@/components/pages/admin/enterprise-runs-section";
import { EnterpriseUsersSection } from "@/components/pages/admin/enterprise-users-section";
import { EnterpriseKpis } from "@/components/pages/admin/enterprise-detail/kpi-row";
import { ProfileCard } from "@/components/pages/admin/enterprise-detail/profile-card";
import { InviteForm } from "@/components/pages/admin/invite-form";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { TabbedView } from "@/components/shell/tabbed-view";
import { Button } from "@/components/ui/button";
import { CopyChip } from "@/components/ui/copy-chip";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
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
  searchParams,
}: {
  params: Promise<{ enterpriseId: string }>;
  searchParams: Promise<{ view?: string | string[] }>;
}) {
  await requirePageIdentityAdmin();
  const { enterpriseId } = await params;
  const { view } = await searchParams;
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
      <FillStack
        top={
          <PageHeader
            compact
            title={
              <span className="[overflow-wrap:anywhere]">
                {enterprise.name}
              </span>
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
            actions={
              <>
                <CopyChip value={id} label="Enterprise ID" />
                <BackLink />
              </>
            }
          />
        }
      >
        <div className="grid min-w-0 gap-3 fit:h-full fit:min-h-0 xl:grid-cols-[minmax(0,1fr)_22rem]">
          <div className="min-w-0 fit:min-h-0">
            <TabbedView
              compact
              fill
              label="Enterprise views"
              initialTab={typeof view === "string" ? view : undefined}
              header={<EnterpriseKpis enterprise={enterprise} />}
              tabs={[
                {
                  id: "users",
                  label: "Users",
                  icon: <Users aria-hidden />,
                  badge: enterprise.userCount,
                  content: (
                    <Suspense
                      fallback={<SectionLoading label="Loading users" />}
                    >
                      <EnterpriseUsersSection enterpriseId={id} />
                    </Suspense>
                  ),
                },
                {
                  id: "keys",
                  label: "SDK keys",
                  icon: <KeyRound aria-hidden />,
                  badge: enterprise.activeKeyCount,
                  content: (
                    <Suspense
                      fallback={<SectionLoading label="Loading SDK keys" />}
                    >
                      <EnterpriseKeysSection enterpriseId={id} />
                    </Suspense>
                  ),
                },
                {
                  id: "runs",
                  label: "Recent runs",
                  icon: <Activity aria-hidden />,
                  badge: enterprise.runCount,
                  content: (
                    <Suspense
                      fallback={<SectionLoading label="Loading recent runs" />}
                    >
                      <EnterpriseRunsSection enterpriseId={id} />
                    </Suspense>
                  ),
                },
                {
                  id: "profile",
                  label: "Declared profile",
                  icon: <IdCard aria-hidden />,
                  content: (
                    <div
                      role="group"
                      aria-label="The whole declared profile, scrolls"
                      tabIndex={0}
                      className="rounded-xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:overflow-y-auto"
                    >
                      <Suspense
                        fallback={
                          <SectionLoading label="Loading the profile" />
                        }
                      >
                        <EnterpriseProfileSection enterpriseId={id} />
                      </Suspense>
                    </div>
                  ),
                },
              ]}
            />
          </div>
          <div
            role="group"
            aria-label="Profile and invitations"
            tabIndex={0}
            className="flex min-w-0 flex-col gap-3 rounded-xl outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40 fit:min-h-0 fit:overflow-y-auto"
          >
            <Suspense fallback={<SectionLoading label="Loading the profile" />}>
              <ProfileCard enterpriseId={id} name={enterprise.name} />
            </Suspense>
            <GlassPanel
              as="section"
              aria-labelledby="invite-heading"
              padding="sm"
              className="min-w-0 space-y-3"
            >
              <PanelHeader
                compact
                title="Invite a member"
                titleId="invite-heading"
                description="Creates a one-time sign-up link for this enterprise."
              />
              <InviteForm
                enterpriseId={id}
                enterpriseName={enterprise.name}
                suspended={enterprise.status === "suspended"}
              />
            </GlassPanel>
          </div>
        </div>
      </FillStack>
    </WorkspacePage>
  );
}
