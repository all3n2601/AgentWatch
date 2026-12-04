import assert from "node:assert/strict";
import test from "node:test";
import {
  emptyServerLoad,
  scriptedServerLoad,
} from "../e2e/fixtures/admin-analysis";
import { serverLoadSchema } from "../lib/admin-analysis-schema";
import {
  dayColumns,
  heatRows,
  minuteBars,
  projectionOf,
  senderBars,
  serverLoadView,
  storagePoints,
  UNASSIGNED_SENDER,
  weightBars,
} from "../lib/server-load-view";

const NOW = new Date("2026-12-03T12:00:00Z");

test("the synthetic payloads match the wire schema", () => {
  assert.equal(
    serverLoadSchema.safeParse(scriptedServerLoad(NOW)).success,
    true,
  );
  assert.equal(serverLoadSchema.safeParse(emptyServerLoad(NOW)).success, true);
});

test("every day from the first report to today gets a column, silent days as zero", () => {
  const columns = dayColumns(scriptedServerLoad(NOW));
  assert.deepEqual(
    columns.map((column) => [column.day, column.total]),
    [
      ["2026-11-27", 20_000],
      ["2026-11-28", 0],
      ["2026-11-29", 0],
      ["2026-11-30", 0],
      ["2026-12-01", 90_000],
      ["2026-12-02", 0],
      ["2026-12-03", 10_000],
    ],
  );
  const busiest = columns[4];
  assert.equal(busiest.height, 1);
  assert.equal(busiest.stepShare, 0.1);
  assert.equal(busiest.labelled, true);
  assert.equal(columns[1].labelled, false);
  assert.equal(columns[3].weekStart, true, "Nov 30, 2026 is a Monday");
  assert.equal(
    columns[1].description,
    "On Nov 28 the server received no reports.",
  );
  assert.equal(
    busiest.description,
    "On Dec 1 the server received 90,000 reports from 40 runs: 81,000 resource samples and 9,000 step events.",
  );
  assert.deepEqual(dayColumns(emptyServerLoad(NOW)), []);
});

test("today is the UTC day even when as_of carries a western offset", () => {
  // 20:00 at UTC-5 on Dec 3 is 01:00 UTC on Dec 4, the day the newest reports were counted in.
  const load = scriptedServerLoad(NOW);
  load.as_of = "2026-12-03T20:00:00-05:00";
  load.days = [...load.days, { ...load.days[0], day: "2026-12-04" }];
  assert.equal(dayColumns(load).at(-1)?.day, "2026-12-04");
});

test("heat cells keep quiet hours visible and empty hours at zero", () => {
  const rows = heatRows(scriptedServerLoad(NOW));
  assert.equal(rows.length, 3);
  assert.equal(rows[0].cells.length, 24);
  const peak = rows[1].cells[21];
  assert.equal(peak.level, 1);
  const quiet = rows[2].cells[1];
  assert.ok(quiet.level > 0.3 && quiet.level < 1);
  assert.equal(rows[2].cells[0].level, 0);
  assert.equal(
    rows[2].cells[0].description,
    "Dec 3, 00:00 to 00:59 UTC: no reports.",
  );
});

test("senders name the unassigned producers and give shares of all reports", () => {
  const bars = senderBars(scriptedServerLoad(NOW));
  assert.equal(bars[0].name, UNASSIGNED_SENDER);
  assert.equal(bars[0].id, "unassigned");
  assert.equal(bars[0].share, "92%");
  assert.equal(bars[0].width, 1);
  assert.equal(bars[1].share, "8.3%");
  assert.equal(bars[1].bytes, "8.0 megabytes");
});

test("a sender with no reports says so instead of drawing a zero share", () => {
  const load = scriptedServerLoad(NOW);
  load.senders.push({
    enterprise_id: "00000000-0000-4000-8000-000900000007",
    name: "Quiet Co",
    runs_registered: 0,
    runs_with_records: 0,
    records: 0,
    payload_bytes: 0,
  });
  const quiet = senderBars(load)[2];
  assert.equal(
    quiet.description,
    "Quiet Co sent no reports in this period (0 runs registered in all).",
  );
});

test("busy minutes name their causes and compare with a typical busy minute", () => {
  const bars = minuteBars(scriptedServerLoad(NOW));
  assert.equal(bars[0].label, "Dec 1, 21:20 UTC");
  assert.equal(
    bars[0].cause,
    "12 runs of synthetic-sweep-a and 8 runs of synthetic-sweep-b",
  );
  assert.equal(bars[0].timesTypical, "30 times a typical busy minute");
  const load = scriptedServerLoad(NOW);
  load.totals.typical_minute_records = null;
  load.busiest_minutes[0].task_count = 5;
  const unknown = minuteBars(load)[0];
  assert.equal(unknown.timesTypical, null);
  assert.match(unknown.cause, /and 3 other tasks$/);
});

test("run weight is sorted heaviest first and says which interval each run declared", () => {
  const bars = weightBars(scriptedServerLoad(NOW));
  assert.deepEqual(
    bars.map((bar) => [bar.name, bar.total]),
    [
      ["Declares 0.25 second sampling", 300_000],
      ["Declares no sampling interval", 70_000],
    ],
  );
  assert.equal(bars[0].sampleWidth + bars[0].stepWidth, 1);
});

test("stored payload accumulates week by week and the projection adds the weekly pace", () => {
  const load = scriptedServerLoad(NOW);
  assert.deepEqual(
    storagePoints(load).map((point) => point.cumulative),
    [90_000_000, 210_000_000, 300_000_000, 400_000_000],
  );
  const projection = projectionOf(load)!;
  assert.equal(projection.low, 400_000_000 + 4 * 90_000_000);
  assert.equal(projection.typical, 400_000_000 + 4 * 100_000_000);
  assert.equal(projection.high, 400_000_000 + 4 * 120_000_000);
  load.storage.projection = null;
  assert.equal(projectionOf(load), null);
});

test("the view leads with the real numbers and labels the only estimate", () => {
  const view = serverLoadView(scriptedServerLoad(NOW));
  assert.equal(
    view.answer,
    "The server stored 120,000 reports on 3 days in the last 90 days, 92% of them from the unassigned platform producers; the busiest minute (Dec 1, 21:20 UTC) brought 30,000, 30 times a typical busy minute.",
  );
  assert.deepEqual(
    view.figures.map((figure) => figure.value),
    ["120,000", "90%", "4,000", "3 of 90"],
  );
  assert.equal(
    view.figures.some((figure) => figure.estimate),
    false,
  );
  const estimates = view.storageFigures.filter((figure) => figure.estimate);
  assert.deepEqual(
    estimates.map((figure) => figure.value),
    ["100 megabytes"],
  );
  assert.match(
    estimates[0].label,
    /estimate, average of the last 3 complete weeks/,
  );
  assert.match(
    view.storageAnswer,
    /^Resource samples are 88% of the payload stored in the last 90 days, and a typical run that declares 0.25 second sampling weighs 300 kilobytes, 4.3 times one that declares no sampling interval \(70 kilobytes\); 400 megabytes of payload is stored in all\.$/,
  );
});

test("a small store is written in a unit that does not round it to nothing", () => {
  const load = scriptedServerLoad(NOW);
  load.storage.payload_bytes = 4_000_000;
  load.storage.records_table_bytes = 24_000_000;
  load.storage.weeks = load.storage.weeks.map((week) => ({
    ...week,
    payload_bytes: 1_000_000,
  }));
  if (load.storage.projection)
    load.storage.projection.typical_weekly_bytes = 300_000;
  const view = serverLoadView(load);
  const figure = (id: string) =>
    view.storageFigures.find((item) => item.id === id)?.value;
  // Not "0.00" gigabytes or "0" megabytes: each amount keeps a readable unit.
  assert.equal(figure("payload"), "4.0 megabytes");
  assert.equal(figure("disk"), "24.0 megabytes");
  assert.equal(figure("pace"), "300 kilobytes");
  assert.match(
    view.storageAnswer,
    /; 4\.0 megabytes of payload is stored in all\.$/,
  );
});

test("a declared sampling interval is named as declared, not rounded into another group", () => {
  const load = scriptedServerLoad(NOW);
  load.weight = [1.5, 2, 0.0001].map((interval, index) => ({
    sampling_interval_seconds: interval,
    runs: 3,
    median_step_events: 10,
    median_resource_samples: 10,
    median_step_payload_bytes: 1_000 * (index + 1),
    median_sample_payload_bytes: 1_000,
  }));
  assert.deepEqual(
    weightBars(load).map((bar) => bar.name),
    [
      "Declares 0.0001 second sampling",
      "Declares 2 second sampling",
      "Declares 1.5 second sampling",
    ],
  );
});

test("without a projection the storage figures carry no estimate", () => {
  const load = scriptedServerLoad(NOW);
  load.storage.projection = null;
  assert.equal(
    serverLoadView(load).storageFigures.some((figure) => figure.estimate),
    false,
  );
});

test("an empty period says nothing arrived rather than showing zeros as findings", () => {
  const view = serverLoadView(emptyServerLoad(NOW));
  assert.equal(view.empty, true);
  assert.equal(
    view.answer,
    "The server stored no reports in the last 90 days.",
  );
  assert.equal(view.minutesAnswer, "No minute had any reports in this period.");
  assert.equal(
    view.storageAnswer,
    "Nothing is stored yet, so there is no telemetry weight to show.",
  );
  assert.equal(view.figures[1].value, "—");
});

test("older payload with no reports in the window says so instead of a missing share", () => {
  const load = emptyServerLoad(NOW, 7);
  load.storage = scriptedServerLoad(NOW).storage;
  const view = serverLoadView(load);
  assert.match(
    view.storageAnswer,
    /^No reports arrived in the last 7 days, so there is no resource-sample share or run weight for it; .+ of payload is stored in all\.$/,
  );
  assert.doesNotMatch(view.storageAnswer, /—/);
  const share = view.storageFigures.find(
    (figure) => figure.id === "sample-bytes",
  );
  assert.deepEqual(share && [share.value, share.label], [
    "No reports",
    "in the last 7 days, so no share of payload bytes to give",
  ]);
});
