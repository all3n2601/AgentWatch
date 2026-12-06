import { HourlyChart } from "@/components/charts/admin-charts";
import { hourlyVolume } from "@/lib/admin-chart-data";
import type { ServerLoad } from "@/lib/admin-analysis-schema";
import { formatCount, instantLabel } from "@/lib/analysis-format";
import { ChartPanel } from "../chart-panel";

/**
 * The last seven days hour by hour as one line, above the day-by-day views, which stay as they
 * are. The peak and the total are written out, since a line of 168 points cannot print its values.
 */
export function HourlyPanel({ load }: { load: ServerLoad }) {
  const volume = hourlyVolume(load);
  const peak = volume.peak
    ? `The busiest hour was ${instantLabel(new Date(volume.peak.at).toISOString())} with ${formatCount(volume.peak.records)} records.`
    : "No record was stored in these hours.";
  const sentence = `${formatCount(volume.total)} records were stored in the last ${volume.hours} hours. ${peak}`;
  return (
    <ChartPanel
      id="load-hourly-chart"
      title="Last 7 days, hour by hour"
      note={`${sentence} Hours are UTC, by the time the server received each batch; an hour with nothing is drawn at zero.`}
      summary={sentence}
    >
      <HourlyChart
        label="Records stored per hour over the last seven days"
        volume={volume}
      />
    </ChartPanel>
  );
}
