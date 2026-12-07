import * as React from "react";
import { bytesWords, formatCount, plural } from "@/lib/analysis-format";
import type { LoadView } from "@/lib/server-load-view";
import { AnalysisPanel, ColorKey, FigureGrid, Swatch } from "./analysis-parts";
import { FillColumns } from "./fill-layout";
import { DailyChart, HeatGrid, SeriesKey, StorageChart } from "./load-charts";

// The three Server load views. Every figure counts records the server stored; the storage
// projection is the only estimate and is drawn dotted and labelled as one.

/** The figures, then the last seven days hour by hour beside the days of the whole period. */
export function OverTime({
  view,
  hourly,
}: {
  view: LoadView;
  /** The hour-by-hour panel, which reads the raw analysis and so is built by the caller. */
  hourly: React.ReactNode;
}) {
  return (
    <FillColumns
      top={
        // The story tiles above the tabs carry these figures; they stay for screen readers.
        <div className="sr-only">
          <FigureGrid figures={view.figures} label="Reports in this period" />
        </div>
      }
    >
      {hourly}
      <AnalysisPanel
        fill
        id="load-daily"
        title="Reports received per day"
        description="Days in UTC, by the time the server received each batch."
        quietAnswer
        answer={view.dailyAnswer}
        actions={<SeriesKey />}
        howToRead="each column is one day; teal is resource samples, violet on top is step events. Days with no column had no reports."
      >
        <DailyChart days={view.days} />
      </AnalysisPanel>
    </FillColumns>
  );
}

/** Which hours of the day reports arrive in, a day to a row. */
export function TimeOfDay({ view }: { view: LoadView }) {
  return (
    <AnalysisPanel
      fill
      id="load-heat"
      title="When in the day it arrives"
      description="Hours from midnight UTC."
      quietAnswer
      answer={view.heatAnswer}
      howToRead="rows are days that had reports, columns are hours from midnight UTC. A darker cell had more reports in that hour."
    >
      <HeatGrid rows={view.heat} />
    </AnalysisPanel>
  );
}

function BarTrack({
  width,
  className = "bg-series-volume",
}: {
  width: number;
  className?: string;
}) {
  return (
    <div aria-hidden className="h-3 w-full rounded-full bg-bar-track">
      <div
        className={`h-3 rounded-full ${className}`}
        style={{ width: `${width > 0 ? Math.max(width * 100, 1) : 0}%` }}
      />
    </div>
  );
}

export function SendersAndBursts({ view }: { view: LoadView }) {
  return (
    <FillColumns>
      <AnalysisPanel
        fill
        id="load-senders"
        title="Who sends it"
        description="Reports per company in this period, joined through each report's run."
        quietAnswer
        answer={view.sendersAnswer}
        howToRead="bar length is the number of reports; the line under the number is the share of all reports and the stored payload size. Payload size is the sum of each payload's stored size, an approximation of disk use."
      >
        <ul className="space-y-3">
          {view.senders.map((sender) => (
            <li
              key={sender.id}
              className="grid grid-cols-[minmax(0,9rem)_minmax(0,1fr)] items-center gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[minmax(0,10rem)_minmax(0,1fr)_auto]"
            >
              <div>
                <p className="font-semibold text-ink">{sender.name}</p>
                <p className="text-[12px] text-ink-muted">{sender.runs}</p>
              </div>
              <BarTrack width={sender.width} />
              <p className="col-span-2 text-right sm:col-span-1">
                <span className="font-semibold text-ink tabular-nums">
                  {sender.records > 0
                    ? plural(sender.records, "report")
                    : "none received"}
                </span>
                {sender.records > 0 && (
                  <span className="block text-[12px] text-ink-muted">
                    {sender.share} · {sender.bytes}
                  </span>
                )}
              </p>
              <span className="sr-only">{sender.description}</span>
            </li>
          ))}
        </ul>
      </AnalysisPanel>
      <AnalysisPanel
        fill
        id="load-minutes"
        title="Bursts: the busiest minutes"
        description="Minutes in UTC; a typical busy minute is the middle minute of those with any reports."
        quietAnswer
        answer={view.minutesAnswer}
        howToRead="each bar is one minute, on one scale; its caption names the runs that caused it. The black tick marks a typical busy minute."
      >
        {view.minutes.length === 0 ? (
          <p className="text-[13px] text-ink-muted">
            No minute had any reports in this period.
          </p>
        ) : (
          <ol className="space-y-3">
            {view.minutes.map((minute) => {
              const tick =
                view.typicalMinute !== null && view.minutes[0].records > 0
                  ? view.typicalMinute / view.minutes[0].records
                  : null;
              return (
                <li
                  key={minute.id}
                  className="grid grid-cols-[minmax(0,1fr)_auto] gap-x-3 gap-y-1 text-[13px] sm:grid-cols-[minmax(0,12rem)_minmax(0,1fr)_auto] sm:items-center"
                >
                  <div className="col-span-2 sm:col-span-1">
                    <p className="font-semibold text-ink">{minute.label}</p>
                    <p className="text-[12px] text-ink-muted">{minute.cause}</p>
                  </div>
                  <div aria-hidden className="relative">
                    <BarTrack width={minute.width} />
                    {tick !== null && (
                      <span
                        className="absolute -top-0.5 h-4 w-0.5 bg-ink"
                        style={{ left: `${Math.min(tick, 1) * 100}%` }}
                      />
                    )}
                  </div>
                  <p className="text-right">
                    <span className="font-semibold text-ink tabular-nums">
                      {plural(minute.records, "report")}
                    </span>
                    <span className="block text-[12px] text-ink-muted">
                      {minute.timesTypical ?? "no typical minute"} ·{" "}
                      {minute.batches}
                    </span>
                  </p>
                  <span className="sr-only">{minute.description}</span>
                </li>
              );
            })}
          </ol>
        )}
      </AnalysisPanel>
    </FillColumns>
  );
}

export function Storage({ view, asOf }: { view: LoadView; asOf: string }) {
  return (
    <FillColumns
      top={
        <div className="space-y-3">
          <p className="sr-only">{view.storageAnswer}</p>
          {/* The story tiles above the tabs already show the stored size and the sample share;
              they stay here for screen readers. */}
          <div className="sr-only">
            <FigureGrid
              figures={view.storageFigures.filter(
                (figure) =>
                  figure.id === "payload" || figure.id === "sample-bytes",
              )}
              label="Stored size and sample share"
            />
          </div>
          <FigureGrid
            figures={view.storageFigures.filter(
              (figure) => figure.id === "disk" || figure.id === "pace",
            )}
            label="Storage figures"
            className="lg:grid-cols-2"
          />
        </div>
      }
    >
      <AnalysisPanel
        fill
        id="load-weight"
        title="Weight of a typical finished run"
        description="The middle run of each group of completed or failed runs, grouped by the sampling interval the run declared when it registered."
        actions={<SeriesKey />}
        howToRead="each bar is one typical run: teal is its resource samples, violet its step events, both in stored payload size. A shorter sampling interval means more samples, so a heavier run."
      >
        {view.weight.length === 0 ? (
          <p className="text-[13px] text-ink-muted">
            No run has finished yet, so there is no typical run to weigh.
          </p>
        ) : (
          <ul className="space-y-3">
            {view.weight.map((group) => (
              <li key={group.id} className="space-y-1 text-[13px]">
                <div className="flex flex-wrap items-baseline justify-between gap-2">
                  <p className="font-semibold text-ink">
                    {group.name}
                    <span className="ml-1 font-normal text-ink-muted">
                      ({plural(group.runs, "run")})
                    </span>
                  </p>
                  <p className="font-semibold text-ink tabular-nums">
                    {bytesWords(group.total)}
                  </p>
                </div>
                <div
                  aria-hidden
                  className="flex h-3 w-full overflow-hidden rounded-full bg-bar-track"
                >
                  <span
                    className="h-3 bg-series-sample"
                    style={{ width: `${group.sampleWidth * 100}%` }}
                  />
                  <span
                    className="h-3 bg-series-step"
                    style={{ width: `${group.stepWidth * 100}%` }}
                  />
                </div>
                <p className="text-[12px] text-ink-muted">
                  samples {bytesWords(group.sampleBytes)} · step events{" "}
                  {bytesWords(group.stepBytes)}
                </p>
                <span className="sr-only">{group.description}</span>
              </li>
            ))}
          </ul>
        )}
      </AnalysisPanel>
      <AnalysisPanel
        fill
        id="load-storage"
        title="Stored payload over time"
        description={
          view.projection
            ? `Measured by week, then an estimate for the next ${plural(view.projection.horizonWeeks, "week")} that repeats the pace of the last ${plural(view.projection.weeks, "complete week")}.`
            : "Measured by week. There is no complete week of history yet, so no estimate is drawn."
        }
        actions={
          <ColorKey
            label="Line styles"
            items={[
              {
                id: "measured",
                label: "measured",
                swatch: (
                  <Swatch className="h-0.5 w-4 rounded-none bg-series-volume" />
                ),
              },
              ...(view.projection
                ? [
                    {
                      id: "estimate",
                      label: "estimate",
                      swatch: (
                        <Swatch className="h-0 w-4 rounded-none border-t-2 border-dashed border-series-volume" />
                      ),
                    },
                  ]
                : []),
            ]}
          />
        }
        howToRead={
          view.projection
            ? `the solid line is what is stored, stepping up at the end of each week. The dotted fan is an estimate, not a forecast: its low, typical and high edges repeat the quietest, average and busiest of the last ${plural(view.projection.weeks, "complete week")} (${formatCount(Math.round(view.projection.lowWeekly / 1e6))}, ${formatCount(Math.round(view.projection.typicalWeekly / 1e6))} and ${formatCount(Math.round(view.projection.highWeekly / 1e6))} megabytes a week).`
            : "the solid line is what is stored, stepping up at the end of each week."
        }
      >
        {view.storagePoints.length === 0 ? (
          <p className="text-[13px] text-ink-muted">Nothing is stored yet.</p>
        ) : (
          <StorageChart
            points={view.storagePoints}
            earlierBytes={view.earlierBytes}
            projection={view.projection}
            asOf={asOf}
          />
        )}
      </AnalysisPanel>
    </FillColumns>
  );
}
