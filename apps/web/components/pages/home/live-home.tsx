import Link from "next/link";
import { Info } from "lucide-react";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { GlassPanel } from "@/components/ui/glass-panel";
import { CampusLiveScene } from "@/components/widgets/campus-live-scene";
import {
  EmptyState,
  Skeleton,
  UnavailableState,
} from "@/components/widgets/state-views";
import { UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import {
  LIVE_CAMPUS_CAPTION,
  LIVE_LEGEND_ITEMS,
  liveCampusLabels,
  liveCampusStages,
  liveCampusTraffic,
} from "@/lib/live-campus-status";
import { liveScopeLine } from "@/lib/live-home-view";
import type { LiveOverviewLoad } from "@/lib/live-overview-load-core";
import { routes } from "@/lib/routes";
import {
  LiveCallouts,
  LiveDetailPanel,
  LiveEvidencePanel,
  LiveNotes,
} from "./live-home-panels";
import { LiveModelSwitcher } from "./live-model-switcher";

/**
 * Home for an enterprise's recorded live runs (a member's, or a platform admin's chosen
 * scope). Server-rendered from one load, with no polling; it never shows the research
 * dataset, its release or the assistant. Its 3D campus is fed by `lib/live-campus-status.ts`,
 * not the dataset's `campus-status.ts`: live runs have no clean-replay baseline, so no stage
 * is judged by excess wait and the scene says so (tone null, "Not judged"/"Unavailable").
 * Loading, empty, busy and unavailable loads draw no scene: there is nothing to draw.
 */
export function LiveHome({
  load,
  scopeName,
  enterprise,
}: {
  load: LiveOverviewLoad;
  /** Whose runs these are: the member's enterprise, or the admin's chosen scope. */
  scopeName: string;
  /** A platform admin's validated scope, kept on the switcher's links. */
  enterprise?: string;
}) {
  if (load.kind === "unavailable")
    return (
      <HomeFrame scopeName={scopeName}>
        <UnavailableState
          title={
            enterprise === undefined
              ? "Your recorded runs could not be read"
              : "The recorded runs for this scope could not be read"
          }
          reason={
            <>
              {load.message} Nothing is shown rather than a guess; reload the
              page to try again.
            </>
          }
        />
      </HomeFrame>
    );
  if (load.kind === "busy")
    return (
      <HomeFrame scopeName={scopeName}>
        <UnavailableState
          title="Your Home is still loading"
          reason={load.message}
        />
      </HomeFrame>
    );
  if (load.kind === "empty")
    return (
      <HomeFrame scopeName={scopeName}>
        <EmptyState
          title="No runs recorded yet"
          detail={
            enterprise === undefined
              ? "Runs appear here once the SDK records one with a key from your enterprise. Create a key, then install the SDK and record a first run."
              : "No run has been recorded in this scope."
          }
          action={
            // SDK keys and the SDK tab are a member's settings; an admin's scope has neither.
            enterprise === undefined ? (
              <div className="flex flex-wrap justify-center gap-2">
                <Button asChild variant="brand-soft" size="pill">
                  <Link href={routes.settings("keys")}>Open SDK keys</Link>
                </Button>
                <Button asChild variant="glass" size="pill">
                  <Link href={routes.settings("sdk")}>Open the SDK</Link>
                </Button>
              </div>
            ) : undefined
          }
        />
      </HomeFrame>
    );

  const { overview } = load;
  const { selected } = overview;
  return (
    <>
      {/* In the one-screen layout the scene fills the first screen, less a strip that shows the
          evidence panel below it (the panels scroll inside the page's own main column). */}
      <div className="fit:h-[calc(100%-4rem)] fit:shrink-0">
        <CampusLiveScene
          header={<PageHeader title="Home" description={scopeName} />}
          stages={liveCampusStages(overview)}
          traffic={liveCampusTraffic(overview)}
          labels={liveCampusLabels(overview)}
          caption={LIVE_CAMPUS_CAPTION}
          legendItems={LIVE_LEGEND_ITEMS}
          legendClassName="fit:max-w-[22rem]"
        />
      </div>
      <div className="mt-4 space-y-4">
        {/* Below the scene, not floating over it: a long scope sentence (a 128-character model
            label) and any number of model groups wrap here without covering the scene's
            building chips. */}
        <GlassPanel padding="sm" className="rounded-2xl">
          <p className="flex items-start gap-2 text-sm text-ink-muted">
            <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span data-testid="live-home-scope" className="min-w-0 break-words">
              {liveScopeLine({
                scopeName,
                unassigned: enterprise === UNASSIGNED_SCOPE,
                scope: overview.scope,
                modelLabel:
                  selected.label === null ? null : selected.displayName,
                listTruncated: load.listTruncated,
              })}
            </span>
          </p>
        </GlassPanel>
        <LiveModelSwitcher
          groups={overview.groups}
          selectedKey={selected.key}
          enterprise={enterprise}
        />
        <LiveEvidencePanel overview={overview} />
        <LiveCallouts overview={overview} />
        <LiveDetailPanel overview={overview} />
        <LiveNotes overview={overview} readNotes={load.notes} />
      </div>
    </>
  );
}

function HomeFrame({
  scopeName,
  actions,
  children,
}: {
  scopeName: string;
  actions?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-4">
      <PageHeader title="Home" description={scopeName} actions={actions} />
      {children}
    </div>
  );
}

/**
 * The page's one `<main>`, rendered outside the Suspense boundary so that the loading state
 * and the loaded page share it instead of nesting a second landmark.
 */
export function LiveHomeLayout({ children }: { children: React.ReactNode }) {
  return <WorkspacePage focusable>{children}</WorkspacePage>;
}

/** Shown while the runs are read; announces once. */
export function LiveHomeLoading({ scopeName }: { scopeName: string }) {
  return (
    <HomeFrame scopeName={scopeName}>
      <Skeleton label="Loading recorded runs" className="h-24" />
      <Skeleton className="h-64" />
    </HomeFrame>
  );
}
