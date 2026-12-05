import type { Metadata } from "next";
import { Suspense } from "react";
import {
  AdminSection,
  SectionLoading,
} from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { CreateEnterpriseForm } from "@/components/pages/admin/create-enterprise-form";
import { EnterpriseListSection } from "@/components/pages/admin/enterprise-list-section";
import { UnassignedNote } from "@/components/pages/admin/unassigned-note";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Admin",
  description: "Enterprises, their people and their SDK keys",
};

export default async function AdminPage() {
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-6">
        <PageHeader
          title="Platform admin"
          description="Enterprises, their members and their SDK keys"
          info="Counts are read from the worker when the page loads."
        />
        <AdminSubnav current="enterprises" />
        <AdminSection id="enterprises" title="Enterprises">
          <Suspense fallback={<SectionLoading label="Loading enterprises" />}>
            <EnterpriseListSection />
          </Suspense>
        </AdminSection>
        <AdminSection id="unassigned" title="Unassigned history">
          <UnassignedNote />
        </AdminSection>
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
