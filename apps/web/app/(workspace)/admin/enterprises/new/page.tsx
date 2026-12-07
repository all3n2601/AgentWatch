import type { Metadata } from "next";
import { EnterpriseWizardLoader } from "@/components/pages/admin/onboarding/enterprise-wizard-loader";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "New enterprise",
  description: "Onboard an enterprise one chapter at a time",
};

export default async function NewEnterprisePage() {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-4">
        <PageHeader
          compact
          title="New enterprise"
          description="Six short chapters. Only the name and slug are required; the rest can be added later."
          info="Everything you enter about the company, people, infrastructure, workloads and limits is declared by you, not measured. Your draft is kept in this browser until you create the enterprise."
        />
        <EnterpriseWizardLoader />
      </div>
    </WorkspacePage>
  );
}
