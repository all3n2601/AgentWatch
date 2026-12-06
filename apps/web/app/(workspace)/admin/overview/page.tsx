import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { OverviewBody } from "@/components/pages/admin/overview/overview-body";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { loadAdminOverview } from "@/lib/admin-data-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Platform overview",
  description:
    "The state of the whole platform: who needs help, what changed and how busy each enterprise is",
};

/** The overview sections; read after the page shell is sent. */
async function PlatformOverviewBody() {
  return <OverviewBody data={await loadAdminOverview()} />;
}

export default async function PlatformOverviewPage() {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-6">
        <PageHeader
          title="Platform overview"
          description="Is the platform fine, and what to look at first"
          info="Every figure is read from the worker. A section it cannot answer says so instead of showing zero."
        />
        <AdminSubnav current="overview" />
        <Suspense fallback={<SectionLoading label="Loading the overview" />}>
          <PlatformOverviewBody />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
