import { Plus } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { OverviewBody } from "@/components/pages/admin/overview/overview-body";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { loadAdminOverview } from "@/lib/admin-data-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";
import { ADMIN_PATHS } from "@/lib/routes";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Overview",
  description:
    "The state of the whole platform: who needs help, what changed and how busy each enterprise is",
};

/** The overview sections; read after the page shell is sent. */
async function PlatformOverviewBody() {
  return <OverviewBody data={await loadAdminOverview()} now={new Date()} />;
}

export default async function PlatformOverviewPage() {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-4">
        <PageHeader
          compact
          title="Overview"
          description="Platform at a glance · recorded runs · weeks of 7 days, UTC"
          info="Every figure is read from the worker. A section it cannot answer says so instead of showing zero."
          actions={
            <Button asChild>
              <Link href={`${ADMIN_PATHS.admin}#create-enterprise`}>
                <Plus aria-hidden />
                New enterprise
              </Link>
            </Button>
          }
        />
        <Suspense fallback={<SectionLoading label="Loading the overview" />}>
          <PlatformOverviewBody />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
