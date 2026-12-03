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
  return (
    <li className="glass-inset grid min-w-0 gap-x-6 gap-y-2 rounded-2xl p-3 sm:p-4 lg:grid-cols-[15rem_minmax(0,1fr)]">
      <div className="flex min-w-0 items-start justify-between gap-3 lg:flex-col lg:justify-start">
        <div className="min-w-0">
          <p className="font-semibold break-words text-ink tabular-nums">
            <span className="text-ink-muted">{row.rank}.</span> {row.taskId}
          </p>
          <p className="text-sm break-words text-ink-muted">{row.groupLine}</p>
        </div>
        <Link
          href={routes.run(row.runId, "timeline")}
          aria-label={`Open timeline of slow run ${row.rank}`}
          className="glass-raised inline-flex min-h-11 shrink-0 items-center rounded-xl px-3 text-sm font-medium text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40"
        >
          Open timeline
        </Link>
      </div>
      <div className="min-w-0 space-y-2 lg:pt-0.5">
        <p className="font-semibold text-ink" data-testid="slow-run-lead">
          {row.lead}
        </p>
        <SlowRunBar
          typicalMarker={row.typicalMarker}
          typicalShare={row.typicalShare}
          runScale={row.runScale}
          segments={row.segments}
          caption={row.extraLine}
        />
        {row.quicker && <p className="text-sm text-ink-muted">{row.quicker}</p>}
        {row.slowestStep && (
          <p className="text-sm text-ink-muted">{row.slowestStep}</p>
        )}
        {row.estimate && (
          <p className="text-xs text-ink-muted">{row.estimate}</p>
        )}
      </div>
    </li>
  );
}

/**
 * "Unusually slow runs" on the Analysis page (M11): one sentence with the real numbers, a
 * directly labelled chart of where all the extra seconds went, then the slowest runs, each
 * said in a sentence and drawn against its group's typical run. Every figure comes from the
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
              one bar per run, the length of its run time, all on one scale. The
              line above each bar marks its task&apos;s typical (median) time:
              the median time of each part over that task&apos;s runs on the
              same model server and limit setting, added up. The outlined start
              of the bar runs up to that time; the coloured rest is the extra
              time, in the colours above.
            </HowToRead>
            <ol className="space-y-3" aria-label="The slowest runs">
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
                  className="mt-3 space-y-3"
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
