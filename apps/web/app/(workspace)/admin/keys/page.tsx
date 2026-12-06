import type { Metadata } from "next";
import { Suspense } from "react";
import { AdminKeysBody } from "@/components/pages/admin/keys/admin-keys-body";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "SDK keys",
  description:
    "Every SDK key on the platform: which enterprise owns it, who made it and whether it is still used",
};

export default async function AdminKeysPage() {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-6">
        <PageHeader
          title="SDK keys"
          description="Every key across all enterprises, and which ones nobody uses"
          info="Keys are read from the worker once per enterprise. An enterprise whose keys cannot be read is named and left out of the figures, never counted as having none."
        />
        <AdminSubnav current="keys" />
        <Suspense fallback={<SectionLoading label="Loading SDK keys" />}>
          <AdminKeysBody />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
