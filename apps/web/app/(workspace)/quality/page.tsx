import type { Metadata } from "next";
import { AdminPageMarker } from "@/components/shell/admin-page-marker";
import {
  QualityPage,
  type QualityPageState,
} from "@/components/pages/quality/quality-page";
import { loadDatasetSnapshot } from "@/lib/dataset-load";
import { requirePageAdmin } from "@/lib/page-guards";
import { buildQualityPage } from "@/lib/quality-page";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Data quality",
  description: "Telemetry coverage, labels, splits and quality checks",
};

async function qualityState(): Promise<QualityPageState> {
  const snapshot = await loadDatasetSnapshot();
  return snapshot.status === "ready"
    ? { status: "ready", data: buildQualityPage(snapshot) }
    : { status: "unavailable", reason: snapshot.reason };
}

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
      <QualityPage
        state={await qualityState()}
        initialTab={typeof view === "string" ? view : undefined}
      />
    </>
  );
}
