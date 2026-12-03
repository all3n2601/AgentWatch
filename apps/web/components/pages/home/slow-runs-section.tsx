import Link from "next/link";
import { Gauge } from "lucide-react";
import { GlassPanel, PanelHeader } from "@/components/ui/glass-panel";
import { UnavailableState } from "@/components/widgets/state-views";
import { routes } from "@/lib/routes";
import type { SlowRunsLoad } from "@/lib/run-analysis-load";
import {
  modelQueueEstimateText,
  slowRuleText,
  slowRunRows,
  slowRunsCoverage,
  slowRunsSummary,
  smallGroupsText,
  type SlowRunRow,
} from "@/lib/run-analysis-view";
import { PartBar } from "./analysis-bar";

/** Rows shown before "Show more"; the rest of the worker's list stays one click away. */
const FIRST_ROWS = 5;

function SlowRunItem({ row }: { row: SlowRunRow }) {
  return (
    <li className="glass-inset min-w-0 space-y-2 rounded-2xl p-3 sm:p-4">
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-1">
        <div className="min-w-0">
          <p className="font-semibold text-ink tabular-nums">
            <span className="text-ink-muted">{row.rank}.</span> {row.heading}
          </p>
          <p className="text-sm break-words text-ink-muted">{row.groupLine}</p>
        </div>
        <Link
          href={routes.run(row.runId, "timeline")}
          aria-label={`Open the timeline of slow run ${row.rank}`}
          className="glass-raised inline-flex min-h-11 shrink-0 items-center rounded-xl px-3 text-sm font-medium text-ink outline-none focus-visible:ring-[3px] focus-visible:ring-brand/40"
        >
          Open timeline
        </Link>
      </div>
      <PartBar
        segments={row.segments}
        description={row.description}
        scale={row.scale}
        size="small"
      />
      {row.slowestStep && <p className="text-sm text-ink">{row.slowestStep}</p>}
      {row.quicker && (
        <p className="text-xs text-ink-muted">
          Quicker than typical: {row.quicker}.
        </p>
      )}
      {row.estimate && <p className="text-xs text-ink-muted">{row.estimate}</p>}
    </li>
  );
}

/**
 * "Unusually slow runs" on the enterprise Home (M11): one sentence with the real numbers, one
 * bar of where all the extra seconds went, then the slowest runs, each against its group's
 * typical run. Every figure comes from the worker's report; nothing is computed from a page.
 */
export function SlowRunsPanel({ load }: { load: SlowRunsLoad }) {
  return (
    <GlassPanel
      as="section"
      aria-labelledby="slow-runs"
      data-testid="slow-runs"
    >
      <PanelHeader
        titleId="slow-runs"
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
  const estimate = modelQueueEstimateText(report);
  const small = smallGroupsText(report);
  const notes = slowRunsCoverage(report);
  return (
    <div className="space-y-4">
      <p
        className="text-base font-semibold text-ink sm:text-lg"
        data-testid="slow-runs-lead"
      >
        {summary.lead}
      </p>
      <p className="text-sm text-ink-muted">
        <span className="font-medium text-ink">How to read this:</span>{" "}
        {slowRuleText(report.rule)} Each slow run&apos;s extra time is split
        into the parts measured from its own step timings; grey is the typical
        time, hatched amber is waiting, green is working.
      </p>
      {summary.kind === "slow" && (
        <>
          <PartBar
            segments={summary.segments}
            description={summary.barDescription}
          />
          {summary.quicker && (
            <p className="text-xs text-ink-muted">
              Over all slow runs, {summary.quicker}.
            </p>
          )}
          {estimate && (
            <p
              className="text-sm text-ink-muted"
              data-testid="slow-runs-estimate"
            >
              {estimate}
            </p>
          )}
          <div>
            <h3 className="mb-2 text-[15px] font-semibold text-ink">
              The slowest runs, most extra time first
            </h3>
            <ol className="space-y-3" aria-label="The slowest runs">
              {rows.slice(0, FIRST_ROWS).map((row) => (
                <SlowRunItem key={row.runId} row={row} />
              ))}
            </ol>
            {rows.length > FIRST_ROWS && (
              <details className="mt-3">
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
              <p className="mt-2 text-xs text-ink-muted">
                The {rows.length} with the most extra time are listed, of{" "}
                {report.slow_run_count.toLocaleString("en-US")}.
              </p>
            )}
          </div>
        </>
      )}
      {(small || notes.length > 0) && (
        <ul className="list-disc space-y-1 pl-5 text-sm break-words text-ink-muted">
          {small && <li data-testid="slow-runs-small-groups">{small}</li>}
          {notes.map((note) => (
            <li key={note}>{note}</li>
          ))}
        </ul>
      )}
    </div>
  );
}
