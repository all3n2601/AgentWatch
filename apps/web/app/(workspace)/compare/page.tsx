import type { Metadata } from "next";
import { ComparePageView } from "@/components/pages/compare/compare-page";
import { buildComparePage, compareTab } from "@/lib/compare-page";
import { loadRequestedRuns } from "@/lib/experiments";
import { loadLiveComparePage } from "@/lib/live-compare-load";
import { requirePageSession } from "@/lib/page-guards";
import { canReadSavedHistory } from "@/lib/saved-history-access";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Compare runs",
  description: "Timing differences between recorded workloads",
};

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const session = await requirePageSession();
  const query = await searchParams;
  // A repeated query key is ambiguous, so it selects nothing rather than a guess.
  const single = (value: string | string[] | undefined) =>
    typeof value === "string" ? value : undefined;
  const requested = {
    run: single(query.run),
    baseline: single(query.baseline),
  };
  // Saved runs are platform research data, so a member compares their enterprise's own live
  // runs instead; the worker scopes both reads to their enterprise.
  const model = canReadSavedHistory(session.user.role)
    ? buildComparePage(
        await loadRequestedRuns([requested.run, requested.baseline]),
        requested,
      )
    : await loadLiveComparePage(requested);
  return (
    <ComparePageView
      model={model}
      initialTab={compareTab(single(query.view))}
    />
  );
}
