import type { OverviewSummary } from "@/lib/admin-overview-view";
import { formatCount, formatDecimal, plural } from "@/lib/analysis-format";
import type { HealthTone } from "@/lib/admin-analysis-schema";
import { HEALTH_TONES } from "@/lib/admin-analysis-schema";
import { FigureGrid, type Figure } from "../analysis/analysis-parts";

/** Short words for each tone in a sentence; the full labels live in the Customer health view. */
const TONE_WORDS: Record<HealthTone, string> = {
  help: "need help",
  watch: "to watch",
  ok: "healthy",
  wait: "waiting",
};

/** Percent change in words, so the direction is never carried by a sign or colour alone. */
function changeWords(percent: number | null, lastWeek: number): string {
  if (percent === null) return "No baseline: no runs last week";
  if (percent === 0) return `same as last week (${formatCount(lastWeek)})`;
  const magnitude = Math.abs(percent);
  const text = formatDecimal(magnitude, magnitude < 10 ? 1 : 0);
  return `${percent > 0 ? "up" : "down"} ${text}% on last week (${formatCount(lastWeek)})`;
}

export function summaryFigures(summary: OverviewSummary): Figure[] {
  const toneWords = HEALTH_TONES.map(
    (tone) => `${formatCount(summary.tones[tone])} ${TONE_WORDS[tone]}`,
  ).join(", ");
  return [
    {
      id: "runs",
      value: formatCount(summary.runsThisWeek),
      label: `runs this week, ${changeWords(summary.runsChangePercent, summary.runsLastWeek)}`,
    },
    {
      id: "enterprises",
      value: formatCount(summary.enterpriseCount),
      label: `enterprises: ${toneWords}; ${formatCount(summary.suspended)} suspended`,
    },
    {
      id: "people",
      value: formatCount(summary.activeUsers),
      label: `active users, ${plural(summary.openInvites, "open invite")}`,
    },
    {
      id: "help",
      value: formatCount(summary.needHelp),
      label:
        summary.needHelp === 1
          ? "enterprise needs help"
          : "enterprises need help",
    },
  ];
}

/** Four headline figures, then the unassigned producers' runs on a line of their own. */
export function OverviewSummaryFigures({
  summary,
}: {
  summary: OverviewSummary;
}) {
  return (
    <div className="space-y-2">
      <FigureGrid figures={summaryFigures(summary)} label="Platform summary" />
      <p className="text-[13px] text-ink-muted">
        Unassigned producers recorded{" "}
        {plural(summary.unassignedRunsThisWeek, "run")} this week. They belong
        to no enterprise and are not counted in the figures above.
      </p>
    </div>
  );
}
