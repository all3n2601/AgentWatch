import type { Metadata } from "next";
import { AnalysisPage } from "@/components/pages/analysis/analysis-page";
import { loadEnterpriseChoices } from "@/lib/enterprise-options";
import { enterpriseScopeFor, UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import { analysisScopeText } from "@/lib/home-audience";
import { requirePageSession } from "@/lib/page-guards";
import { runPathsQuery } from "@/lib/run-analysis-load";
import { webAuthMode } from "@/lib/web-auth";
export const dynamic = "force-dynamic";

export const metadata: Metadata = {
  title: "Analysis",
  description:
    "Unusually slow runs and how failed runs' steps differ from passed ones",
};

type Params = Record<string, string | string[] | undefined>;

export default async function Page({
  searchParams,
}: {
  searchParams: Promise<Params>;
}) {
  const session = await requirePageSession();
  const params = await searchParams;
  // The role is the verified session's: a member's `?enterprise=` is never sent (the worker
  // pins members to their own enterprise anyway).
  const enterprise = enterpriseScopeFor(session.user.role, params.enterprise);
  // The enterprise list is a worker admin route, unreadable with web auth off; the scope is
  // then named by its id. `unassigned` has no name to look up.
  const namesEnterprise =
    enterprise !== undefined &&
    enterprise !== UNASSIGNED_SCOPE &&
    webAuthMode() === "required";
  const scopeText = analysisScopeText({
    role: session.user.role,
    enterprise,
    memberEnterpriseName: session.enterprise?.name,
    choices: namesEnterprise ? await loadEnterpriseChoices() : null,
  });
  return (
    <AnalysisPage
      query={{ enterprise, ...runPathsQuery(params) }}
      scopeText={scopeText}
    />
  );
}
