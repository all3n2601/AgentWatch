import Link from "next/link";
import { Info } from "lucide-react";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { Button } from "@/components/ui/button";
import { GlassPanel } from "@/components/ui/glass-panel";
import {
  EmptyState,
  Skeleton,
  UnavailableState,
} from "@/components/widgets/state-views";
import { UNASSIGNED_SCOPE } from "@/lib/enterprise-scope";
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
 * dataset, its release or the assistant, and no 3D campus scene (see the PR notes: that scene
 * draws stage health from dataset counts and has no way to say "unavailable").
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
    <HomeFrame
      scopeName={scopeName}
      actions={
        <LiveModelSwitcher
          groups={overview.groups}
          selectedKey={selected.key}
          enterprise={enterprise}
        />
      }
    >
      <GlassPanel padding="sm" className="rounded-2xl">
        <p className="flex items-start gap-2 text-sm text-ink-muted">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden />
          <span data-testid="live-home-scope" className="min-w-0 break-words">
            {liveScopeLine({
              scopeName,
              unassigned: enterprise === UNASSIGNED_SCOPE,
              scope: overview.scope,
              modelLabel: selected.label === null ? null : selected.displayName,
              listTruncated: load.listTruncated,
            })}
          </span>
        </p>
      </GlassPanel>
      <LiveCallouts overview={overview} />
      <LiveEvidencePanel overview={overview} />
      <LiveDetailPanel overview={overview} />
      <LiveNotes overview={overview} readNotes={load.notes} />
    </HomeFrame>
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
