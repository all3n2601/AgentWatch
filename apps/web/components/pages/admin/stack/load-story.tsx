import { Database, FileText, Send, Zap, type LucideIcon } from "lucide-react";
import { InfoTip } from "@/components/ui/info-tip";
import { bytesWords, formatCount } from "@/lib/analysis-format";
import type { LoadView } from "@/lib/server-load-view";
import { cn } from "@/lib/utils";
import { Sparkbars } from "../list/summary-parts";

// The load story as four tiles, each a number and a small picture of it, above the detailed
// views. Every figure is one the views below already hold (reports the server stored, by the
// time it received them); nothing here is new telemetry. The sentences the tiles replace stay
// in the page for screen readers.

function StoryTile({
  icon: Icon,
  label,
  value,
  sub,
  aside,
  children,
}: {
  icon: LucideIcon;
  label: string;
  value: string;
  sub: string;
  /** A small picture beside the number. */
  aside?: React.ReactNode;
  /** A bar under the text, the width of the tile. */
  children?: React.ReactNode;
}) {
  return (
    <li className="glass-inset flex min-w-0 flex-col gap-0.5 rounded-xl p-2.5">
      <div className="flex items-center gap-2 text-[13px] text-ink-muted">
        <span
          aria-hidden
          className="glass-raised grid size-7 place-items-center rounded-lg text-brand-ink"
        >
          <Icon className="size-4" />
        </span>
        {label}
      </div>
      <div className="flex items-end justify-between gap-3">
        <p className="text-2xl leading-tight font-semibold tracking-tight text-ink tabular-nums">
          {value}
        </p>
        {aside && <div aria-hidden>{aside}</div>}
      </div>
      <p className="truncate text-xs text-ink-muted">{sub}</p>
      {children && (
        <div aria-hidden className="mt-1">
          {children}
        </div>
      )}
    </li>
  );
}

/** Two thin bars on one scale: the busiest minute and a typical busy one. */
function PeakBars({ peak, typical }: { peak: number; typical: number | null }) {
  const typicalWidth =
    typical !== null && peak > 0 ? Math.max((typical / peak) * 100, 2) : 0;
  return (
    <div className="space-y-1.5 pt-1">
      <div className="h-2 rounded-full bg-series-volume" />
      <div className="h-2 rounded-full bg-bar-track">
        <div
          className="h-2 rounded-full bg-series-sample"
          style={{ width: `${typicalWidth}%` }}
        />
      </div>
    </div>
  );
}

function ShareBar({
  percent,
  className,
}: {
  percent: number;
  className: string;
}) {
  return (
    <div className="h-2 rounded-full bg-bar-track">
      <div
        className={cn("h-2 rounded-full", className)}
        style={{ width: `${Math.min(Math.max(percent, 0), 100)}%` }}
      />
    </div>
  );
}

const percentOf = (text: string | undefined) => {
  const parsed = Number.parseFloat(text ?? "");
  return Number.isFinite(parsed) ? parsed : 0;
};

export function LoadStory({
  view,
  windowDays,
}: {
  view: LoadView;
  windowDays: number;
}) {
  const reports = view.figures.find((figure) => figure.id === "reports");
  const activeDays = view.figures.find((figure) => figure.id === "days");
  const sampleShare = view.storageFigures.find(
    (figure) => figure.id === "sample-bytes",
  );
  const peak = view.minutes[0];
  const top = view.senders[0];
  return (
    <section aria-label="What the server stored" className="space-y-2">
      <p data-slot="analysis-answer" className="sr-only">
        {view.answer}
      </p>
      <p className="sr-only">
        This is volume, not strain: the server records how many reports it
        stored and when, but not how long requests took, rejected requests, CPU
        or memory, so nothing here says it was slow.
      </p>
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-semibold text-ink">
          What the server stored
          <span className="ml-2 font-normal text-ink-muted">
            last {windowDays} days
          </span>
        </h2>
        <span className="inline-flex items-center gap-0.5 text-xs text-ink-muted">
          Volume, not strain
          <InfoTip label="About volume, not strain">
            The server records how many reports it stored and when, but not how
            long requests took, rejected requests, CPU or memory, so nothing
            here says it was slow.
          </InfoTip>
        </span>
      </div>
      <ul className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <StoryTile
          icon={FileText}
          label="Reports"
          value={reports?.value ?? "0"}
          sub={`on ${activeDays?.value ?? "0"} days`}
          aside={
            <Sparkbars
              values={view.days.map((day) => day.total)}
              label="Reports per day, oldest first"
            />
          }
        />
        <StoryTile
          icon={Zap}
          label="Busiest minute"
          value={peak ? formatCount(peak.records) : "–"}
          sub={peak ? (peak.timesTypical ?? "no typical minute") : "no reports"}
        >
          {peak && (
            <PeakBars peak={peak.records} typical={view.typicalMinute} />
          )}
        </StoryTile>
        <StoryTile
          icon={Send}
          label="Top sender"
          value={top ? top.share : "–"}
          sub={top ? top.name : "no reports"}
        >
          {top && (
            <ShareBar
              percent={percentOf(top.share)}
              className="bg-series-volume"
            />
          )}
        </StoryTile>
        <StoryTile
          icon={Database}
          label="Stored"
          value={bytesWords(view.storedBytes)}
          sub={
            sampleShare && percentOf(sampleShare.value) > 0
              ? `${sampleShare.value} resource samples`
              : "of report payloads"
          }
        >
          {sampleShare && percentOf(sampleShare.value) > 0 && (
            <div className="h-2 rounded-full bg-series-step">
              <div
                className="h-2 rounded-full bg-series-sample"
                style={{ width: `${percentOf(sampleShare.value)}%` }}
              />
            </div>
          )}
        </StoryTile>
      </ul>
    </section>
  );
}
