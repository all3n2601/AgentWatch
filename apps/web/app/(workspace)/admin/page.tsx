import type { Metadata } from "next";
import Link from "next/link";
import { Plus } from "lucide-react";
import { Suspense } from "react";
import {
  AdminSection,
  SectionLoading,
} from "@/components/pages/admin/admin-section";
import { CreateEnterpriseForm } from "@/components/pages/admin/create-enterprise-form";
import { EnterpriseListSection } from "@/components/pages/admin/enterprise-list-section";
import { Button } from "@/components/ui/button";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { requirePageIdentityAdmin } from "@/lib/page-guards";
import { ADMIN_PATHS } from "@/lib/routes";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Admin",
  description: "Enterprises, their people and their SDK keys",
};

export default async function AdminPage() {
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-4">
        <PageHeader
          compact
          title="Enterprises"
          description="Create enterprises and manage their members and SDK keys"
          info="Counts are read from the worker when the page loads."
          actions={
            <Button asChild>
              <Link href={`${ADMIN_PATHS.admin}#create-enterprise`}>
                <Plus aria-hidden />
                New enterprise
              </Link>
            </Button>
          }
        />
        <Suspense fallback={<SectionLoading label="Loading enterprises" />}>
          <EnterpriseListSection />
        </Suspense>
        <AdminSection
          id="create-enterprise"
          title="Create an enterprise"
          description="Then open it to invite its first member."
        >
          <CreateEnterpriseForm />
        </AdminSection>
      </div>
    </WorkspacePage>
  );
}
