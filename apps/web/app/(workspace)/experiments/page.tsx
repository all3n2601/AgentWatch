import type { Metadata } from "next";
import { AdminPageMarker } from "@/components/shell/admin-page-marker";
import { ExperimentsPage } from "@/components/pages/experiments/experiments-page";
import { loadExperimentsPage } from "@/lib/experiments-page-load";
import { requirePageAdmin } from "@/lib/page-guards";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Experiments",
  description: "Replays under injected contention, against their baseline",
};

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ view?: string | string[] }>;
}) {
  await requirePageAdmin();
  const { view } = await searchParams;
  return (
    <>
      <AdminPageMarker />
      <ExperimentsPage
        state={await loadExperimentsPage()}
        initialTab={typeof view === "string" ? view : undefined}
      />
    </>
  );
}
