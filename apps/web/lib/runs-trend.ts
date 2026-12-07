import { MS_PER_DAY, dayLabel } from "./analysis-format";
import { stateGroup, type RunState, type StateGroup } from "./unified-runs";

// Runs per day for the Runs page's chart, from the rows it has loaded and the filters leave. A
// day is the UTC date of the time the run entered the store (`at`); a run is counted on one day
// and one state group only. Days with no run between the first and last are drawn at zero, so a
// quiet day is a visible gap, not a missing bar.

export const TREND_MAX_DAYS = 14;

export type RunsTrend = {
  /** "Oct 24" per day, oldest first. */
  days: string[];
  done: number[];
  attention: number[];
  progress: number[];
  /** Runs left out because they are older than the last `TREND_MAX_DAYS` days. */
  older: number;
};

type TrendRow = { at: string; state: RunState };

export function runsTrend(rows: readonly TrendRow[]): RunsTrend {
  const dated = rows.flatMap((row) => {
    const ms = Date.parse(row.at);
    return Number.isFinite(ms)
      ? [
          {
            dayMs: Math.floor(ms / MS_PER_DAY) * MS_PER_DAY,
            group: stateGroup(row.state),
          },
        ]
      : [];
  });
  if (dated.length === 0)
    return { days: [], done: [], attention: [], progress: [], older: 0 };
  const newest = Math.max(...dated.map((row) => row.dayMs));
  const oldestShown = newest - (TREND_MAX_DAYS - 1) * MS_PER_DAY;
  const kept = dated.filter((row) => row.dayMs >= oldestShown);
  const first = Math.min(...kept.map((row) => row.dayMs));
  const length = Math.round((newest - first) / MS_PER_DAY) + 1;
  const trend: RunsTrend = {
    days: Array.from({ length }, (_, i) =>
      dayLabel(new Date(first + i * MS_PER_DAY).toISOString()),
    ),
    done: Array.from({ length }, () => 0),
    attention: Array.from({ length }, () => 0),
    progress: Array.from({ length }, () => 0),
    older: dated.length - kept.length,
  };
  const bucket: Record<StateGroup, number[]> = {
    done: trend.done,
    needs_attention: trend.attention,
    in_progress: trend.progress,
  };
  for (const row of kept)
    bucket[row.group][Math.round((row.dayMs - first) / MS_PER_DAY)] += 1;
  return trend;
}
