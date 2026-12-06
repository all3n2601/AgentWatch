import type { Metadata } from "next";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "New enterprise",
  description: "Onboard an enterprise step by step",
};

export default async function NewEnterprisePage() {
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <PageHeader compact title="New enterprise" />
    </WorkspacePage>
  );
}
