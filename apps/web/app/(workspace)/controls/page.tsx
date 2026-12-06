import type { Metadata } from "next";
import { AdminPageMarker } from "@/components/shell/admin-page-marker";
import { ControlsPage } from "@/components/pages/controls/controls-page";
import { requirePageAdmin } from "@/lib/page-guards";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Controls",
  description: "Versioned manual concurrency limits for coding-agent runs",
};

export default async function Page() {
  await requirePageAdmin();
  return (
    <>
      <AdminPageMarker />
      <ControlsPage />
    </>
  );
}
