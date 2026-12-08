import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { HealthSections } from "@/components/pages/admin/health-sections";
import { LoadBody } from "@/components/pages/admin/analysis/load-body";
import { StackStatus } from "@/components/pages/admin/stack/stack-status";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { UnavailableState } from "@/components/widgets/state-views";
import { loadStackHealth } from "@/lib/admin-stack-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Health: our stack",
  description:
    "Whether the ingestion API and its database answer, and what reports arrive, when, from whom, and what they weigh",
};

/**
 * The stack checks, then the server-load analysis or its unavailable state; read after the page
 * shell is sent. The checks still show when the load cannot be read.
 */
async function OurStackBody({ initialTab }: { initialTab?: string }) {
  const { view, load } = await loadStackHealth();
  return (
    <div className="flex flex-col gap-4 fit:h-full fit:min-h-0">
      <StackStatus view={view} />
      <div className="min-w-0 fit:min-h-0 fit:flex-1">
        {load.status === "unavailable" ? (
          <UnavailableState
            title="Server load unavailable"
            reason={`${load.message} This is not the same as no reports.`}
          />
        ) : (
          <LoadBody load={load.data} initialTab={initialTab} />
        )}
      </div>
    </div>
  );
}

export default async function ServerLoadPage({
  searchParams,
}: {
  searchParams: Promise<{ view?: string | string[] }>;
}) {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  const { view } = await searchParams;
  return (
    <WorkspacePage>
      <div className="flex flex-col gap-4 fit:h-full fit:min-h-0">
        <div className="shrink-0 space-y-4">
          <PageHeader
            compact
            title="Health"
            description="How our customers are doing, and how our own stack is running"
            info="Service checks are probed from the web server when the page loads. Report counts are of stored reports by the time the server received them, in UTC: volume, not strain. Google Cloud metrics are read from Cloud Monitoring over the last 15 minutes when the server runs on Cloud Run, and are not connected anywhere else."
          />
          <HealthSections current="stack" />
        </div>
        <div className="min-w-0 fit:min-h-0 fit:flex-1">
          <Suspense fallback={<SectionLoading label="Loading our stack" />}>
            <OurStackBody
              initialTab={typeof view === "string" ? view : undefined}
            />
          </Suspense>
        </div>
      </div>
    </WorkspacePage>
  );
}
