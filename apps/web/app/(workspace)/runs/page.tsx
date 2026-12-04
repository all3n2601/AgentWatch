import type { Metadata } from "next";
import { Suspense } from "react";
import {
  RunsData,
  RunsLoading,
  RunsPageFrame,
} from "@/components/pages/runs/runs-page";
import { ENTERPRISE_PARAM } from "@/lib/enterprise-scope";
import { insightConfig } from "@/lib/insights";
import { requirePageSession } from "@/lib/page-guards";
import {
  parseRunsQuery,
  parseRunsSelection,
  parseRunsView,
} from "@/lib/runs-page";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Runs",
  description: "Every run, live or saved, in one list",
};

const first = (value: string | string[] | undefined) =>
  typeof value === "string" ? value : undefined;

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
}) {
  const session = await requirePageSession();
  const role = session.user.role;
  const params = await searchParams;
  const query = parseRunsQuery(params);
  return (
    <RunsPageFrame
      chatEnabled={insightConfig(process.env) !== null}
      showAssistant={role === "platform_admin"}
    >
      {/* Keyed by the query so a new search or live page remounts the list
          state and shows the loading state while both stores are read. */}
      <Suspense
        key={`${query.liveBefore ?? "newest"}:${query.group}:${query.query}:${first(params[ENTERPRISE_PARAM])}`}
        fallback={<RunsLoading />}
      >
        <RunsData
          query={query}
          role={role}
          enterprise={first(params[ENTERPRISE_PARAM])}
          initialSelection={parseRunsSelection(params)}
          initialView={parseRunsView(params)}
        />
      </Suspense>
    </RunsPageFrame>
  );
}
