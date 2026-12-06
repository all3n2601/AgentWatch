import type { Metadata } from "next";
import { Suspense } from "react";
import { SectionLoading } from "@/components/pages/admin/admin-section";
import { AdminSubnav } from "@/components/pages/admin/admin-subnav";
import { UsersBody } from "@/components/pages/admin/users/users-body";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { loadAdminUsers } from "@/lib/admin-users-server";
import { requirePageIdentityAdmin } from "@/lib/page-guards";

export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Users",
  description: "Every user of every enterprise, with their role and status",
};

/** The users and their summary; read after the page shell is sent. */
async function UsersPageBody() {
  return <UsersBody result={await loadAdminUsers()} />;
}

export default async function AdminUsersPage() {
  // The guard runs before anything streams, so a member still gets a real 404 status.
  await requirePageIdentityAdmin();
  return (
    <WorkspacePage>
      <div className="space-y-6">
        <PageHeader
          title="Users"
          description="Everyone with an account, across all enterprises"
          info="Read from the worker when the page loads. A user list it cannot answer says so instead of showing none."
        />
        <AdminSubnav current="users" />
        <Suspense fallback={<SectionLoading label="Loading users" />}>
          <UsersPageBody />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
