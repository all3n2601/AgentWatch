import { cache, Suspense } from "react";
import { WorkspacePage } from "@/components/shell/app-shell";
import { PageHeader } from "@/components/shell/page-header";
import { GlassPanel } from "@/components/ui/glass-panel";
import { Skeleton } from "@/components/widgets/state-views";
import { serverAnalysisApi } from "@/lib/experiments";
import {
  loadRunPaths,
  loadSlowRuns,
  type RunPathsLoad,
  type SlowRunsLoad,
} from "@/lib/run-analysis-load";
import {
  pathsDigest,
  slowRunsDigest,
  type AnalysisDigest,
} from "@/lib/run-analysis-view";
import { RUN_PATHS_ID, RunPathsPanel } from "./run-paths-section";
import { SLOW_RUNS_ID, SlowRunsPanel } from "./slow-runs-section";

// Each analysis is read once per request: the summary and its section await the same read.
// The session is forwarded on every read, so the worker decides the scope (a member's own
// enterprise whatever `?enterprise=` says).
const slowRunsFor = cache(
  (enterprise: string | undefined): Promise<SlowRunsLoad> =>
    loadSlowRuns(serverAnalysisApi(enterprise)),
);
const runPathsFor = cache(
  (
    enterprise: string | undefined,
    task: string | undefined,
    server: string | undefined,
  ): Promise<RunPathsLoad> =>
    loadRunPaths(serverAnalysisApi(enterprise), { task, server }),
);

export type AnalysisQuery = {
  /** A platform admin's validated scope; undefined for members and for every enterprise. */
  enterprise: string | undefined;
  task: string | undefined;
  server: string | undefined;
};

function DigestCard({
  question,
  digest,
  target,
  linkText,
  testId,
}: {
  question: string;
  digest: AnalysisDigest | { unavailable: string };
  target: string;
  linkText: string;
  testId: string;
}) {
  return (
    <GlassPanel
      as="article"
      aria-labelledby={`${testId}-question`}
      data-testid={testId}
      padding="sm"
      className="flex flex-col gap-1.5"
    >
      <h2
        id={`${testId}-question`}
        className="text-sm font-medium text-ink-muted"
      >
        {question}
      </h2>
      {"unavailable" in digest ? (
        <>
          <p className="text-xl font-semibold text-ink">Could not be read</p>
          <p className="text-sm text-ink-muted">{digest.unavailable}</p>
        </>
      ) : (
        <>
          <p className="text-lg leading-snug font-semibold text-balance text-ink">
            {digest.headline}
          </p>
          <p className="line-clamp-2 text-[13px] text-ink-muted">
            {digest.detail}
          </p>
        </>
      )}
      {/* An in-page anchor, not a route: a plain link keeps the browser's own jump. */}
      <a
        href={`#${target}`}
        className="mt-auto inline-flex min-h-11 w-fit items-center rounded-xl text-sm font-medium text-brand-ink underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-brand/40"
      >
        {"charted" in digest && digest.charted ? linkText : "See the details"}
      </a>
    </GlassPanel>
  );
}

async function SlowRunsDigest({ enterprise }: { enterprise?: string }) {
  const load = await slowRunsFor(enterprise);
  return (
    <DigestCard
      question="Which runs were unusually slow?"
      digest={
        load.kind === "ready"
          ? slowRunsDigest(load.report)
          : { unavailable: load.message }
      }
      target={SLOW_RUNS_ID}
      linkText="See where the extra time went"
      testId="slow-runs-digest"
    />
  );
}

async function RunPathsDigest({ enterprise, task, server }: AnalysisQuery) {
  const load = await runPathsFor(enterprise, task, server);
  return (
    <DigestCard
      question="How do failed runs differ from passed ones?"
      digest={
        load.kind === "ready"
          ? pathsDigest(load.report, load.comparableTasks.length)
          : { unavailable: load.message }
      }
      target={RUN_PATHS_ID}
      linkText="See the steps side by side"
      testId="run-paths-digest"
    />
  );
}

async function SlowRunsData({ enterprise }: { enterprise?: string }) {
  return <SlowRunsPanel load={await slowRunsFor(enterprise)} />;
}

async function RunPathsData({ enterprise, task, server }: AnalysisQuery) {
  return (
    <RunPathsPanel
      load={await runPathsFor(enterprise, task, server)}
      enterprise={enterprise}
    />
  );
}

/**
 * The Analysis page: a two-answer summary, then "Unusually slow runs" and "Passed vs failed
 * paths". Each analysis is read under its own Suspense boundaries, so a slow or failed one
 * never holds back or replaces the other; the header renders at once.
 */
export function AnalysisPage({
  query,
  scopeText,
}: {
  query: AnalysisQuery;
  /** Whose runs these are, in words ("Acme Research's runs", "every enterprise's runs"). */
  scopeText: string;
}) {
  const { enterprise, task, server } = query;
  const pathsKey = `${enterprise}:${task}:${server}`;
  return (
    <WorkspacePage focusable>
      <div className="space-y-5 pb-2">
        <PageHeader
          title="Analysis"
          description={`Unusually slow runs and passed vs failed paths in ${scopeText}`}
          info="Read from the recorded runs when the page loads, over the newest 10,000 completed and failed runs of this scope (cancelled runs are left out) (each section says when it was cut). Times are measured from each run's own step timings; the vLLM queue time is the one estimate, and it is labelled as one. Reload to read again."
        />
        <div className="grid gap-4 lg:grid-cols-2">
          <Suspense
            key={`slow-digest:${enterprise}`}
            fallback={
              <Skeleton label="Loading the slow-run summary" className="h-32" />
            }
          >
            <SlowRunsDigest enterprise={enterprise} />
          </Suspense>
          <Suspense
            key={`paths-digest:${pathsKey}`}
            fallback={
              <Skeleton label="Loading the paths summary" className="h-32" />
            }
          >
            <RunPathsDigest {...query} />
          </Suspense>
        </div>
        <Suspense
          key={`slow:${enterprise}`}
          fallback={
            <Skeleton label="Loading unusually slow runs" className="h-72" />
          }
        >
          <SlowRunsData enterprise={enterprise} />
        </Suspense>
        <Suspense
          key={`paths:${pathsKey}`}
          fallback={
            <Skeleton
              label="Loading passed and failed paths"
              className="h-72"
            />
          }
        >
          <RunPathsData {...query} />
        </Suspense>
      </div>
    </WorkspacePage>
  );
}
