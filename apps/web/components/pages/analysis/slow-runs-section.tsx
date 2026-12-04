import Link from "next/link";
import { Gauge } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { UnavailableState } from "@/components/widgets/state-views";
import { routes } from "@/lib/routes";
import type { SlowRunsLoad } from "@/lib/run-analysis-load";
import {
  extraPartRows,
  modelQueueEstimateText,
  slowRuleText,
  slowRunRows,
  slowRunsCoverage,
  slowRunsSummary,
  smallGroupsText,
  type SlowRunRow,
} from "@/lib/run-analysis-view";
import { HowToRead } from "./how-to-read";
import { ExtraPartChart, SlowRunBar } from "./part-bar";

/** Rows shown before "Show more"; the rest of the worker's list stays one click away. */
const FIRST_ROWS = 5;

/** The anchor the page summary links to. */
export const SLOW_RUNS_ID = "slow-runs";

function SlowRunItem({ row }: { row: SlowRunRow }) {
  // The exact seconds of the parts the key adds up, kept one click away.
  const details = row.smallerParts
    ? [...row.details, row.extraLine]
    : row.details;
  return (
    <li className="grid min-w-0 gap-x-8 gap-y-3 py-5 first:pt-2 last:pb-2 lg:grid-cols-[14rem_minmax(0,1fr)]">
      <div className="flex min-w-0 items-start justify-between gap-3 lg:flex-col lg:justify-start lg:gap-0">
        <div className="min-w-0">
          <p className="font-semibold break-words text-ink tabular-nums">
            <span className="text-ink-muted">{row.rank}.</span> {row.taskId}
          </p>
          <p className="mt-0.5 flex flex-wrap gap-x-1.5 text-xs text-ink-muted">
            {row.meta.map((item, index) => (
              <span key={`${index}-${item}`} className="break-words">
                {index > 0 && <span aria-hidden>· </span>}
                {item}
              </span>
            ))}
          </p>
        </div>
        <Link
          href={routes.run(row.runId, "timeline")}
          aria-label={`Open timeline of slow run ${row.rank}`}
          className="-my-2.5 inline-flex min-h-11 shrink-0 items-center rounded-lg text-sm font-medium text-brand-ink underline-offset-4 outline-none hover:underline focus-visible:ring-[3px] focus-visible:ring-brand/40 lg:my-0"
        >
          Open timeline
        </Link>
      </div>
      <div className="min-w-0 space-y-3">
        <p>
          <span className="sr-only" data-testid="slow-run-lead">
            {row.lead}
          </span>
          <span
            aria-hidden
            className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5"
            data-testid="slow-run-headline"
          >
            <span className="text-xl font-semibold text-ink tabular-nums">
              {row.runText}
            </span>
            <span className="text-sm text-ink-muted tabular-nums">
              {row.headlineDetail}
            </span>
          </span>
        </p>
        <SlowRunBar
          normalLabel={row.normalLabel}
          extraLabel={row.extraLabel}
          runScale={row.runScale}
          segments={row.segments}
          keyParts={row.keyParts}
          smallerParts={row.smallerParts}
        />
        {details.length > 0 && (
          <details className="text-xs text-ink-muted">
            <summary className="-my-2.5 inline-flex min-h-11 cursor-pointer items-center rounded-lg font-medium outline-none hover:text-ink focus-visible:ring-[3px] focus-visible:ring-brand/40">
              Details<span className="sr-only"> of slow run {row.rank}</span>
            </summary>
            <ul className="mt-1 max-w-[90ch] space-y-1">
              {details.map((detail) => (
                <li key={detail}>{detail}</li>
              ))}
            </ul>
          </details>
        )}
      </div>
    </li>
  );
}

/**
 * "Unusually slow runs" on the Analysis page (M11): one sentence with the real numbers, a
 * directly labelled chart of where all the extra seconds went, then the slowest runs, each
 * headed by its run time and drawn against its group's normal run. Every figure comes from the
 * worker's report.
 */
export function SlowRunsPanel({ load }: { load: SlowRunsLoad }) {
  return (
    <GlassPanel
      as="section"
      aria-labelledby={`${SLOW_RUNS_ID}-title`}
      id={SLOW_RUNS_ID}
      data-testid="slow-runs"
      padding="lg"
      className="scroll-mt-4"
    >
      <PanelHeader
        titleId={`${SLOW_RUNS_ID}-title`}
        icon={Gauge}
        title="Unusually slow runs"
      />
      {load.kind === "unavailable" ? (
        <UnavailableState
          title="Unusually slow runs could not be read"
          reason={`${load.message} Nothing is shown rather than a guess; reload the page to try again.`}
        />
      ) : (
        <SlowRunsBody report={load.report} />
      )}
    </GlassPanel>
  );
}

function SlowRunsBody({
  report,
}: {
  report: Extract<SlowRunsLoad, { kind: "ready" }>["report"];
}) {
  const summary = slowRunsSummary(report);
  const rows = slowRunRows(report);
  const parts = extraPartRows(report);
  const estimate = modelQueueEstimateText(report);
  const small = smallGroupsText(report);
  const notes = slowRunsCoverage(report);
  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <p
          className="max-w-[60ch] text-lg font-semibold text-ink sm:text-xl"
          data-testid="slow-runs-lead"
        >
          {summary.lead}
        </p>
        <p className="max-w-[80ch] text-sm text-ink-muted">
          {slowRuleText(report.rule)}
        </p>
      </div>
      {summary.kind === "slow" && (
        <>
          <div className="space-y-3">
            <h3 className="text-[15px] font-semibold text-ink">
              Where the extra time went
            </h3>
            <HowToRead>
              one bar per part of the runs, longest first, in seconds of extra
              time over all slow runs; the percentage is its share of that extra
              time. Green is working, hatched amber is waiting for a runner slot
              and grey is time outside the recorded steps.
            </HowToRead>
            <ExtraPartChart rows={parts} label={summary.barDescription} />
            {summary.quicker && (
              <p className="text-sm text-ink-muted">
                Not drawn, because they saved time: over all slow runs,{" "}
                {summary.quicker}.
              </p>
            )}
            {estimate && (
              <p
                className="max-w-[80ch] text-sm text-ink-muted"
                data-testid="slow-runs-estimate"
              >
                {estimate}
              </p>
            )}
          </div>
          <div className="space-y-3">
            <h3 className="text-[15px] font-semibold text-ink">
              The slowest runs, most extra time first
            </h3>
            <HowToRead>
              each bar is one run, all on one scale. &ldquo;Normal&rdquo; is its
              task&apos;s normal (median) run: each part&apos;s median over the
              completed runs on the same model server and limit setting, added
              up. &ldquo;Extra&rdquo; is the time beyond it, coloured by part as
              above.
            </HowToRead>
            <ol className="divide-y divide-line" aria-label="The slowest runs">
              {rows.slice(0, FIRST_ROWS).map((row) => (
                <SlowRunItem key={row.runId} row={row} />
              ))}
            </ol>
            {rows.length > FIRST_ROWS && (
              <details>
                <summary className="inline-flex min-h-11 cursor-pointer items-center rounded-xl px-2 text-sm font-medium text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40">
                  Show {rows.length - FIRST_ROWS} more slow runs
                </summary>
                <ol
                  className="mt-1 divide-y divide-line"
                  start={FIRST_ROWS + 1}
                  aria-label="More slow runs"
                >
                  {rows.slice(FIRST_ROWS).map((row) => (
                    <SlowRunItem key={row.runId} row={row} />
                  ))}
                </ol>
              </details>
            )}
            {report.slow_run_count > rows.length && (
              <p className="text-xs text-ink-muted">
                The {rows.length} with the most extra time are listed, of{" "}
                {report.slow_run_count.toLocaleString("en-US")}.
              </p>
            )}
          </div>
        </>
      )}
      {(small || notes.length > 0) && (
        <ul className="max-w-[100ch] list-disc space-y-1 pl-5 text-sm break-words text-ink-muted">
          {small && <li data-testid="slow-runs-small-groups">{small}</li>}
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
