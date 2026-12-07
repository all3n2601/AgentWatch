import type { Metadata } from "next";
import Link from "next/link";
import { Plus } from "lucide-react";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { EnterpriseListSection } from "@/components/pages/admin/enterprise-list-section";
import { Button } from "@/components/ui/button";
import { FillStack } from "@/components/pages/admin/analysis/fill-layout";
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
      <FillStack
        top={
          <PageHeader
            compact
            title="Enterprises"
            description="Create enterprises and manage their members and SDK keys"
            info="Counts are read from the worker when the page loads."
            actions={
              <Button asChild>
                <Link href={ADMIN_PATHS.newEnterprise}>
                  <Plus aria-hidden />
                  New enterprise
                </Link>
              </Button>
            }
          />
        }
      >
        <Suspense fallback={<SectionLoading label="Loading enterprises" />}>
          <EnterpriseListSection />
        </Suspense>
      </FillStack>
    </WorkspacePage>
  );
}
