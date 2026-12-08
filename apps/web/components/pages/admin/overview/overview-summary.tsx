import { ArrowDown, ArrowUp, Minus } from "lucide-react";
import type { OverviewSummary } from "@/lib/admin-overview-view";
import { formatCount, formatDecimal, plural } from "@/lib/analysis-format";
import {
  Legend,
  Sparkbars,
  SplitBar,
  SummaryCell,
  SummaryPanel,
} from "../list/summary-parts";
import { HEALTH_TONES, type HealthTone } from "@/lib/admin-analysis-schema";
import { TONE_DOT } from "@/components/ui/status-badge";
import { HEALTH_TONE } from "@/lib/customer-health-view";

/** Short words for each tone in a sentence; the full labels live in the Customer health view. */
const TONE_WORDS: Record<HealthTone, string> = {
  help: "Need help",
  watch: "To watch",
  ok: "Healthy",
  wait: "Waiting",
};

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

/** One glass panel, three cells: runs, enterprises and people. What needs attention is listed below it. */
export function OverviewSummaryFigures({
  summary,
}: {
  summary: OverviewSummary;
}) {
  const recordingShare =
    summary.enterpriseCount === 0
      ? null
      : summary.recordingThisWeek / summary.enterpriseCount;
  // Only the states that have an enterprise in them: a row of zeros is noise, and the total
  // above already says how many enterprises there are.
  const toneChips = [
    ...HEALTH_TONES.filter((tone) => summary.tones[tone] > 0).map((tone) => ({
      label: TONE_WORDS[tone],
      value: summary.tones[tone],
      swatch: TONE_DOT[HEALTH_TONE[tone]],
    })),
    ...(summary.suspended > 0
      ? [{ label: "Suspended", value: summary.suspended, swatch: "bg-line" }]
      : []),
  ];
  return (
    <SummaryPanel label="Platform summary" columns={3} density="compact">
      <SummaryCell title="Runs recorded" aside="this week">
        <div className="flex items-center gap-3">
          <span className="text-3xl font-semibold tracking-tight text-ink tabular-nums">
            {formatCount(summary.runsThisWeek)}
          </span>
          <ChangeChip
            percent={summary.runsChangePercent}
            lastWeek={summary.runsLastWeek}
          />
          <Sparkbars
            values={summary.weeklyTotals}
            label="Runs per week, oldest first"
          />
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
        <Legend items={toneChips} />
      </SummaryCell>
      <SummaryCell
        title="People"
        aside={plural(summary.activeUsers, "active user")}
      >
        <SplitBar
          segments={[
            { value: summary.activeUsers, swatch: "bg-brand-strong" },
            { value: summary.openInvites, swatch: "bg-warning-solid" },
          ]}
        />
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
    </SummaryPanel>
  );
}
