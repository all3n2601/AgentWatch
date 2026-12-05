import type { Metadata } from "next";
import { LivePage } from "@/components/pages/live/live-page";
import { enterpriseScopeFor } from "@/lib/enterprise-scope";
import { requirePageSession } from "@/lib/page-guards";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Live runs",
  description: "Active steps, failures and feed status for runs in progress",
};

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<{ liveRun?: string; enterprise?: string | string[] }>;
}) {
  const session = await requirePageSession();
  const { liveRun, enterprise } = await searchParams;
  return (
    <LivePage
      requested={liveRun ?? null}
      enterprise={enterpriseScopeFor(session.user.role, enterprise)}
    />
  );
}
