import { ArrowDown, ArrowUp, Minus } from "lucide-react";
import type { ReactNode } from "react";
import { GlassPanel } from "@/components/ui/glass-panel";
import type { OverviewSummary } from "@/lib/admin-overview-view";
import { formatCount, formatDecimal, plural } from "@/lib/analysis-format";
import { cn } from "@/lib/utils";
import { HEALTH_TONES, type HealthTone } from "@/lib/admin-analysis-schema";

/** Short words for each tone in a sentence; the full labels live in the Customer health view. */
const TONE_WORDS: Record<HealthTone, string> = {
  help: "Need help",
  watch: "To watch",
  ok: "Healthy",
  wait: "Waiting",
};
const SPARK_HEIGHT_PX = 36;

function SummaryCell({
  title,
  aside,
  children,
}: {
  title: string;
  aside: string;
  children: ReactNode;
}) {
  return (
    <div className="min-w-0 space-y-2 px-1 py-3 lg:px-5 lg:py-1">
      <div className="flex items-baseline justify-between gap-2">
        <h2 className="text-base font-semibold text-ink">{title}</h2>
        <span className="text-xs text-ink-muted">{aside}</span>
      </div>
      {children}
    </div>
  );
}

/** Direction by icon and words as well as by number, so colour never carries it alone. */
function ChangeChip({
  percent,
  lastWeek,
}: {
  percent: number | null;
  lastWeek: number;
}) {
  if (percent === null)
    return (
      <span className="glass-inset rounded-full px-2 py-0.5 text-xs font-semibold text-ink-muted">
        No baseline
      </span>
    );
  const Icon = percent === 0 ? Minus : percent > 0 ? ArrowUp : ArrowDown;
  const magnitude = Math.abs(percent);
  return (
    <span className="glass-inset inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-semibold text-ink tabular-nums">
      <Icon className="size-3" aria-hidden />
      <span className="sr-only">
        {percent === 0 ? "same as" : percent > 0 ? "up on" : "down on"} last
        week ({formatCount(lastWeek)}):
      </span>
      {percent === 0
        ? "same"
        : `${formatDecimal(magnitude, magnitude < 10 ? 1 : 0)}%`}
    </span>
  );
}

function WeekBars({ weeks }: { weeks: readonly number[] }) {
  const busiest = Math.max(1, ...weeks);
  return (
    <>
      <span
        aria-hidden
        className="flex items-end gap-1"
        style={{ height: SPARK_HEIGHT_PX }}
      >
        {weeks.map((runs, index) => (
          <i
            key={index}
            className="block w-1.5 rounded-sm bg-brand-strong"
            style={{
              height: `${Math.max(2, (runs / busiest) * SPARK_HEIGHT_PX)}px`,
            }}
          />
        ))}
      </span>
      <span className="sr-only">
        Runs per week, oldest first: {weeks.map(formatCount).join(", ")}.
      </span>
    </>
  );
}

function Legend({
  items,
}: {
  items: { label: string; value: number; swatch: string }[];
}) {
  return (
    <ul className="flex flex-wrap gap-x-4 gap-y-1 text-[13px] text-ink-muted">
      {items.map((item) => (
        <li key={item.label} className="inline-flex items-center gap-1.5">
          <i aria-hidden className={cn("size-2.5 rounded-full", item.swatch)} />
          {item.label}{" "}
          <strong className="font-semibold text-ink tabular-nums">
            {formatCount(item.value)}
          </strong>
        </li>
      ))}
    </ul>
  );
}

/** One glass panel, four cells: runs, enterprises, people and what needs attention. */
export function OverviewSummaryFigures({
  summary,
}: {
  summary: OverviewSummary;
}) {
  const recordingShare =
    summary.enterpriseCount === 0
      ? null
      : summary.recordingThisWeek / summary.enterpriseCount;
  const people = summary.activeUsers + summary.openInvites;
  const toReview = summary.tones.help + summary.tones.watch;
  return (
    <GlassPanel
      as="section"
      aria-label="Platform summary"
      padding="sm"
      className="grid gap-0 divide-y divide-line lg:grid-cols-4 lg:divide-x lg:divide-y-0"
    >
      <SummaryCell title="Runs recorded" aside="this week">
        <div className="flex items-center gap-3">
          <span className="text-3xl font-semibold tracking-tight text-ink tabular-nums">
            {formatCount(summary.runsThisWeek)}
          </span>
          <ChangeChip
            percent={summary.runsChangePercent}
            lastWeek={summary.runsLastWeek}
          />
          <WeekBars weeks={summary.weeklyTotals} />
        </div>
        <p className="text-[13px] text-ink-muted">
          {formatCount(summary.runsLastWeek)} the week before
        </p>
      </SummaryCell>
      <SummaryCell
        title="Enterprises"
        aside={`${formatCount(summary.enterpriseCount)} in total`}
      >
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-semibold tracking-tight text-ink tabular-nums">
            {recordingShare === null
              ? "None"
              : `${formatDecimal(recordingShare * 100, 0)}%`}
          </span>
          <span className="text-[13px] text-ink-muted">
            recording this week
          </span>
        </div>
        <div aria-hidden className="h-1.5 rounded-full bg-line">
          <div
            className="h-full rounded-full bg-brand-strong"
            style={{ width: `${(recordingShare ?? 0) * 100}%` }}
          />
        </div>
        <p className="text-[13px] text-ink-muted">
          {HEALTH_TONES.map(
            (tone) => `${TONE_WORDS[tone]} ${formatCount(summary.tones[tone])}`,
          ).join(" · ")}
          {` · Suspended ${formatCount(summary.suspended)}`}
        </p>
      </SummaryCell>
      <SummaryCell
        title="People"
        aside={plural(summary.activeUsers, "active user")}
      >
        <div
          aria-hidden
          className="mt-2 flex h-2.5 overflow-hidden rounded-full bg-line"
        >
          <div
            className="bg-brand-strong"
            style={{
              width: `${people === 0 ? 0 : (summary.activeUsers / people) * 100}%`,
            }}
          />
          <div className="flex-1 bg-warning-solid" />
        </div>
        <Legend
          items={[
            {
              label: "Active users",
              value: summary.activeUsers,
              swatch: "bg-brand-strong",
            },
            {
              label: "Open invites",
              value: summary.openInvites,
              swatch: "bg-warning-solid",
            },
          ]}
        />
      </SummaryCell>
      <SummaryCell title="Needs attention" aside="open items">
        <div className="flex items-baseline gap-2">
          <span className="text-3xl font-semibold tracking-tight text-ink tabular-nums">
            {formatCount(toReview)}
          </span>
          <span className="text-[13px] text-ink-muted">
            {toReview === 1 ? "enterprise to review" : "enterprises to review"}
          </span>
        </div>
        <p className="text-[13px] text-ink-muted">
          Listed below, with a link to each one.
        </p>
      </SummaryCell>
    </GlassPanel>
  );
}
