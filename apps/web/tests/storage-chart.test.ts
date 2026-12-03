import assert from "node:assert/strict";
import test from "node:test";
import { scriptedServerLoad } from "../e2e/fixtures/admin-analysis";
import {
  bytesWords,
  durationWords,
  gapWords,
  instantLabel,
  percentWords,
  secondsWords,
} from "../lib/analysis-format";
import { projectionOf, storagePoints } from "../lib/server-load-view";
import { byteUnit, niceStep, storageChartGeometry } from "../lib/storage-chart";

const NOW = new Date("2026-12-03T12:00:00Z");

test("grid steps are round and units are chosen by the largest value", () => {
  assert.equal(niceStep(723_785), 200_000);
  assert.equal(niceStep(3), 1);
  assert.equal(niceStep(0), 1);
  assert.equal(byteUnit(2.9e9).name, "gigabytes");
  assert.equal(byteUnit(4e6).name, "megabytes");
  assert.equal(byteUnit(900).name, "kilobytes");
});

function geometry(width: number, withProjection = true) {
  const load = scriptedServerLoad(NOW);
  return storageChartGeometry({
    points: storagePoints(load),
    earlierBytes: load.storage.earlier_payload_bytes,
    projection: withProjection ? projectionOf(load) : null,
    asOf: load.as_of,
    width,
    height: 240,
  });
}

test("the measured line ends at today's total and the estimate fan starts there", () => {
  const drawn = geometry(800)!;
  assert.equal(drawn.unit.name, "megabytes");
  assert.equal(drawn.now.label, "400.0 stored now");
  assert.ok(drawn.measuredPath.endsWith(`${drawn.now.x},${drawn.now.y}`));
  assert.ok(
    drawn.fan!.typicalLine.startsWith(`M${drawn.now.x},${drawn.now.y}`),
  );
  assert.ok(drawn.fan!.high.y < drawn.fan!.typical.y);
  assert.ok(drawn.fan!.typical.y < drawn.fan!.low.y);
  assert.equal(drawn.fan!.typical.label, "typical 800.0");
  assert.deepEqual(
    drawn.xLabels.map((label) => label.label),
    ["Nov 9", "today", "4 weeks ahead"],
  );
  assert.equal(drawn.weeks.length, 4);
});

test("a narrow chart shortens its labels and a chart without an estimate has no fan", () => {
  const narrow = geometry(360)!;
  assert.equal(narrow.fan!.typical.label, "800.0");
  assert.deepEqual(
    narrow.xLabels.map((label) => label.label),
    ["Nov 9", "+4 weeks"],
  );
  const measured = geometry(800, false)!;
  assert.equal(measured.fan, null);
  assert.deepEqual(
    measured.xLabels.map((label) => label.label),
    ["Nov 9", "today"],
  );
});

test("nothing is drawn without weeks or width", () => {
  assert.equal(geometry(0), null);
  assert.equal(
    storageChartGeometry({
      points: [],
      earlierBytes: 0,
      projection: null,
      asOf: NOW.toISOString(),
      width: 800,
      height: 240,
    }),
    null,
  );
});

test("formatting writes units out and never turns a missing or tiny value into zero", () => {
  assert.equal(percentWords(null), "—");
  assert.equal(percentWords(0), "0%");
  assert.equal(percentWords(0.0004), "under 0.1%");
  assert.equal(percentWords(0.9999), "over 99.9%");
  assert.equal(percentWords(0.083), "8.3%");
  assert.equal(secondsWords(null), "—");
  assert.equal(secondsWords(0.84), "0.8 seconds");
  assert.equal(bytesWords(1_123_885_462), "1.12 gigabytes");
  assert.equal(bytesWords(276_500_000), "277 megabytes");
  assert.equal(bytesWords(24_832), "25 kilobytes");
  assert.equal(bytesWords(1), "1 byte");
  assert.equal(durationWords(30_000), "under a minute");
  assert.equal(durationWords(34 * 60_000), "34 minutes");
  assert.equal(durationWords(47 * 3_600_000), "47 hours");
  assert.equal(durationWords(3 * 86_400_000), "3 days");
  assert.equal(gapWords(null, NOW.toISOString()), null);
  assert.equal(instantLabel("2026-11-11T21:20:00Z"), "Nov 11, 21:20 UTC");
});
