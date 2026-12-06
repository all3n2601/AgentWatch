import { ArrowRight } from "lucide-react";
import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { HealthBody } from "@/components/pages/admin/analysis/health-body";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { UnavailableState } from "@/components/widgets/state-views";
import { loadCustomerHealth } from "@/lib/admin-data-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";
import { ADMIN_PATHS } from "@/lib/routes";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Customer health",
  description:
    "Where each company is in its journey and how its runs compare with its own usual",
};

/** The analysis or its unavailable state; read after the page shell is sent. */
async function CustomerHealthBody({ initialTab }: { initialTab?: string }) {
  const health = await loadCustomerHealth();
  if (health.status === "unavailable")
    return (
      <UnavailableState
        title="Customer health unavailable"
        reason={`${health.message} This is not the same as having no companies.`}
      />
    );
  return <HealthBody health={health.data} initialTab={initialTab} />;
}

export default async function CustomerHealthPage({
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
            title="Customer health"
            description="Who needs help, and where each company is in its journey"
            actions={
              <Button asChild variant="glass" size="pill">
                <Link href={ADMIN_PATHS.load}>
                  See server load
                  <ArrowRight aria-hidden />
                </Link>
              </Button>
            }
            info="Judged on the real calendar by fixed rules, listed under Why this status?. Runs record neither the person nor the key that sent them."
          />
        </div>
        <div className="min-w-0 fit:min-h-0 fit:flex-1">
          <Suspense
            fallback={<SectionLoading label="Loading customer health" />}
          >
            <CustomerHealthBody
              initialTab={typeof view === "string" ? view : undefined}
            />
          </Suspense>
        </div>
      </div>
    </WorkspacePage>
  );
}
