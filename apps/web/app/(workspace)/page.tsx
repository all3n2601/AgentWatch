import type { Metadata } from "next";
import { Suspense } from "react";
import {
  ModelOverviewPage,
  type ModelOverviewState,
} from "@/components/model-overview";
import { HomeAnalyses } from "@/components/pages/home/home-analyses";
import {
  LiveHome,
  LiveHomeLayout,
  LiveHomeLoading,
} from "@/components/pages/home/live-home";
import { loadDatasetSnapshot } from "@/lib/dataset-load";
import { loadEnterpriseChoices } from "@/lib/enterprise-options";
import { ENTERPRISE_PARAM, UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import {
  homeAudience,
  liveHomeQuery,
  liveScopeName,
} from "@/lib/home-audience";
import { loadImportMap } from "@/lib/import-map";
import { insightConfig } from "@/lib/insights";
import { loadLiveOverview } from "@/lib/live-overview-load";
import { buildModelOverview } from "@/lib/model-overview";
import { requirePageSession } from "@/lib/page-guards";
import { runPathsQuery } from "@/lib/run-analysis-load";
import { getSession, type Session } from "@/lib/session";
import { webAuthMode } from "@/lib/web-auth";
export const dynamic = "force-dynamic";

const DATASET_METADATA: Metadata = {
  // The root layout's title template only applies to nested routes.
  title: { absolute: "Overview · AgentWatch" },
  description:
    "One agent model's runs: outcomes, waiting by stage and the largest observed slowdown",
};

const LIVE_METADATA: Metadata = {
  title: { absolute: "Home · AgentWatch" },
  description: "Recorded runs by model, with what they cannot show",
};

type Params = Record<string, string | string[] | undefined>;

/**
 * The tab title follows the page that renders. A session that cannot be read here is left to
 * the page and layout, which report it; the title then stays the default.
 */
export async function generateMetadata({
  searchParams,
}: {
  searchParams: Promise<Params>;
}): Promise<Metadata> {
  let session: Session | null;
  try {
    session = await getSession();
  } catch {
    return DATASET_METADATA;
  }
  if (!session) return DATASET_METADATA;
  const { [ENTERPRISE_PARAM]: enterprise } = await searchParams;
  return homeAudience(session.user.role, enterprise).kind === "live"
    ? LIVE_METADATA
    : DATASET_METADATA;
}

async function overviewState(model?: string): Promise<ModelOverviewState> {
  const snapshot = await loadDatasetSnapshot();
  if (snapshot.status !== "ready")
    return { status: "unavailable", reason: snapshot.reason };
  const overview = buildModelOverview(snapshot, await loadImportMap(), model);
  return overview
    ? { status: "ready", overview }
    : { status: "no-models", release: snapshot.manifest.dataset_version };
}

/** Reads the live Home's runs and names the scope; the enterprise list is read only for an admin. */
async function LiveHomeData({
  userId,
  enterprise,
  memberEnterpriseName,
  params,
}: {
  userId: string;
  enterprise: string | undefined;
  memberEnterpriseName: string | undefined;
  params: Params;
}) {
  // The enterprise list is a worker admin route: with web auth off there is no admin identity
  // to read it with, so the scope is then named by its id. `unassigned` has no name to look up.
  const namesEnterprise =
    enterprise !== undefined &&
    enterprise !== UNASSIGNED_SCOPE &&
    webAuthMode() === "required";
  const [load, choices] = await Promise.all([
    loadLiveOverview(userId, enterprise, liveHomeQuery(params)),
    namesEnterprise ? loadEnterpriseChoices() : null,
  ]);
  return (
    <LiveHome
      load={load}
      scopeName={liveScopeName({ enterprise, memberEnterpriseName, choices })}
      enterprise={enterprise}
    />
  );
}

export default async function Home({
  searchParams,
}: {
  searchParams: Promise<Params>;
}) {
  const session = await requirePageSession();
  const params = await searchParams;
  // The role is the verified session's; a member's `?enterprise=` and `?model=` are never
  // trusted for scope (the worker pins members to their enterprise).
  const audience = homeAudience(session.user.role, params[ENTERPRISE_PARAM]);
  if (audience.kind === "live") {
    const query = liveHomeQuery(params);
    const paths = runPathsQuery(params);
    const memberEnterpriseName = session.enterprise?.name;
    return (
      <LiveHomeLayout>
        <Suspense
          key={`${audience.enterprise}:${query.model}:${query.unlabelled}`}
          fallback={
            <LiveHomeLoading
              scopeName={liveScopeName({
                enterprise: audience.enterprise,
                memberEnterpriseName,
                choices: null,
              })}
              enterprise={audience.enterprise}
            />
          }
        >
          <LiveHomeData
            userId={session.user.user_id}
            enterprise={audience.enterprise}
            memberEnterpriseName={memberEnterpriseName}
            params={params}
          />
        </Suspense>
        <HomeAnalyses
          links={{
            model: query.model,
            unlabelled: query.unlabelled,
            enterprise: audience.enterprise,
          }}
          task={paths.task}
          server={paths.server}
        />
      </LiveHomeLayout>
    );
  }
  return (
    <ModelOverviewPage
      state={await overviewState(
        typeof params.model === "string" ? params.model : undefined,
      )}
      chatEnabled={insightConfig(process.env) !== null}
    />
  );
}
