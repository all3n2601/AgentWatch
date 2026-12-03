import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { LoadBody } from "@/components/pages/admin/analysis/load-body";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { UnavailableState } from "@/components/widgets/state-views";
import { loadServerLoad } from "@/lib/admin-data-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Server load",
  description: "What reports arrive, when, from whom, and what they weigh",
};

/** The analysis or its unavailable state; read after the page shell is sent. */
async function ServerLoadBody({ initialTab }: { initialTab?: string }) {
  const load = await loadServerLoad();
  if (load.status === "unavailable")
    return (
      <UnavailableState
        title="Server load unavailable"
        reason={`${load.message} This is not the same as no reports.`}
      />
    );
  return <LoadBody load={load.data} initialTab={initialTab} />;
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
            title="Server load"
            description="What reports arrive, when, from whom, and what they weigh"
            info="Counts of stored reports by the time the server received them, in UTC. Volume, not strain."
          />
          <AdminSubnav current="load" />
        </div>
        <div className="min-w-0 fit:min-h-0 fit:flex-1">
          <Suspense fallback={<SectionLoading label="Loading server load" />}>
            <ServerLoadBody
              initialTab={typeof view === "string" ? view : undefined}
            />
          </Suspense>
        </div>
      </div>
    </WorkspacePage>
  );
}
