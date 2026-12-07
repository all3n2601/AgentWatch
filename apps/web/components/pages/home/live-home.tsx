import Link from "next/link";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { CampusLiveScene } from "@/components/widgets/campus-live-scene";
import {
  EmptyState,
  Skeleton,
  UnavailableState,
} from "@/components/widgets/state-views";
import { UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
import {
  LIVE_CAMPUS_CAPTION,
  LIVE_CAMPUS_INTERACTIVE_CAPTION,
  LIVE_LEGEND_ITEMS,
  liveCampusLabels,
  liveCampusStages,
  liveCampusTraffic,
} from "@/lib/live-campus-status";
import { liveScopeDescription } from "@/lib/live-home-view";
import type { LiveOverviewLoad } from "@/lib/live-overview-load-core";
import { routes } from "@/lib/routes";
import { LiveHomeHeader } from "./live-home-header";
import {
  LiveDetailPanel,
  LiveEvidencePanel,
  LiveNotes,
} from "./live-home-panels";
import { LiveModelSelect } from "./live-model-select";
import { RunCallouts, RunEvidencePanel } from "./run-evidence-panel";

/**
 * Home for an enterprise's recorded live runs (a member's, or a platform admin's chosen
 * scope). Server-rendered from one load, with no polling; it never shows the research
 * dataset or its release (the member's assistant sits beside every page, in the frame, and reads
 * only their own enterprise's runs). Its 3D campus is fed by `lib/live-campus-status.ts`,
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
      <HomeFrame scopeName={scopeName} enterprise={enterprise}>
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
      <HomeFrame scopeName={scopeName} enterprise={enterprise}>
        <UnavailableState
          title="Your Home is still loading"
          reason={load.message}
        />
      </HomeFrame>
    );
  if (load.kind === "empty")
    return (
      <HomeFrame scopeName={scopeName} enterprise={enterprise}>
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
      {/* In the one-screen layout the scene fills the first screen with its callouts over it and
          the evidence panel overlapping its foot, as in the research Overview; the detail panels
          below scroll inside the page's own main column. The title block is in normal flow
          above the scene, so its scope lines (a 128-character model label included) never cover
          the scene's building chips. */}
      <div className="space-y-3 fit:flex fit:h-full fit:shrink-0 fit:flex-col fit:space-y-0 fit:gap-3">
        <LiveHomeHeader
          scopeName={scopeName}
          unassigned={enterprise === UNASSIGNED_SCOPE}
          overview={overview}
          listTruncated={load.listTruncated}
          allTime={load.allTime}
        />
        <CampusLiveScene
          className="fit:min-h-0 fit:flex-1 fit:pb-8"
          overlay={<RunCallouts overview={overview} />}
          stages={liveCampusStages(overview)}
          traffic={liveCampusTraffic(overview)}
          labels={liveCampusLabels(overview)}
          caption={LIVE_CAMPUS_CAPTION}
          interactiveCaption={LIVE_CAMPUS_INTERACTIVE_CAPTION}
          legendItems={LIVE_LEGEND_ITEMS}
          legendSize="readable"
          legendClassName="fit:max-w-[26rem]"
          topControl={
            <LiveModelSelect
              groups={overview.groups}
              selectedKey={selected.key}
              enterprise={enterprise}
            />
          }
        />
        <RunEvidencePanel
          overview={overview}
          className="fit:z-10 fit:-mt-6 fit:shrink-0"
        />
      </div>
      <div className="mt-4 space-y-4">
        <LiveEvidencePanel
          overview={overview}
          listTruncated={load.listTruncated}
        />
        <LiveDetailPanel overview={overview} />
        <LiveNotes overview={overview} readNotes={load.notes} />
      </div>
    </>
  );
}

function HomeFrame({
  scopeName,
  enterprise,
  children,
}: {
  scopeName: string;
  enterprise: string | undefined;
  children: React.ReactNode;
}) {
  return (
    <div className="space-y-4">
      <PageHeader
        title="Home"
        description={liveScopeDescription(
          scopeName,
          enterprise === UNASSIGNED_SCOPE,
        )}
      />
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
export function LiveHomeLoading({
  scopeName,
  enterprise,
}: {
  scopeName: string;
  enterprise: string | undefined;
}) {
  return (
    <HomeFrame scopeName={scopeName} enterprise={enterprise}>
      <Skeleton label="Loading recorded runs" className="h-24" />
      <Skeleton className="h-64" />
    </HomeFrame>
  );
}
