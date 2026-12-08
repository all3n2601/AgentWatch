import assert from "node:assert/strict";
import test from "node:test";
import { cloudView } from "../lib/cloud-stack-view";
import type {
  CloudSnapshot,
  Reading,
  RunServiceReadings,
  SqlReadings,
} from "../lib/gcp-monitoring";

const value = (number: number): Reading => ({ state: "value", value: number });
const none: Reading = { state: "no-data" };

const reporting: RunServiceReadings = {
  service: "agentwatch-web",
  requests: value(1204),
  serverErrors: value(3),
  latencyP95Ms: value(182.4),
  cpuP95: value(0.123),
  memoryP95: value(0.41),
  instancesActive: value(2),
  instancesIdle: value(1),
};
const idleService = (
  service: RunServiceReadings["service"],
): RunServiceReadings => ({
  service,
  requests: none,
  serverErrors: none,
  latencyP95Ms: none,
  cpuP95: none,
  memoryP95: none,
  instancesActive: none,
  instancesIdle: none,
});
const sql: SqlReadings = {
  cpuMean: value(0.07),
  memoryMean: value(0.5),
  diskMean: value(0),
  connectionsPeak: value(6),
};
const connected = (
  overrides: Partial<Extract<CloudSnapshot, { state: "connected" }>> = {},
): CloudSnapshot => ({
  state: "connected",
  projectId: "agentwatch-512815",
  asOf: "2026-12-07T12:00:00.000Z",
  windowMinutes: 15,
  alignmentSeconds: 900,
  services: [
    reporting,
    idleService("agentwatch-worker"),
    idleService("agentwatch-worker-candidate"),
  ],
  sql,
  ...overrides,
});
const figures = (card: { figures: { id: string; value: string }[] }) =>
  Object.fromEntries(card.figures.map((item) => [item.id, item.value]));

test("connected figures carry units and the statistic, and the basis names window, alignment and time", () => {
  const view = cloudView(connected());
  assert.equal(view.state, "connected");
  assert.equal(view.badge.label, "Connected");
  assert.match(view.basis!, /Last 15 minutes to 2026-12-07 12:00 UTC/);
  assert.match(view.basis!, /one 15-minute alignment period/);
  assert.match(view.basis!, /not judged/);
  const web = view.cards[0];
  assert.equal(web.status, "Reporting");
  assert.deepEqual(figures(web), {
    requests: "1,204",
    errors: "3 of 1,204 (0.25%)",
    latency: "182 ms",
    cpu: "12.3%",
    memory: "41.0%",
    instances: "2 active, 1 idle",
  });
  assert.ok(
    web.figures
      .find((item) => item.id === "latency")!
      .label.includes("95th percentile"),
  );
  const database = view.cards[3];
  assert.equal(database.name, "agentwatch-db");
  assert.deepEqual(figures(database), {
    cpu: "7.0%",
    memory: "50.0%",
    disk: "0.0%",
    connections: "6",
  });
});

test("a service with no points is its own state and shows no figure as zero", () => {
  const view = cloudView(connected());
  const worker = view.cards[1];
  assert.equal(worker.status, "No data in the last 15 minutes");
  for (const item of worker.figures) {
    assert.equal(item.value, "No data");
    assert.equal(item.measured, false);
  }
});

test("a measured zero is shown as zero, beside no data for the same card", () => {
  const view = cloudView(
    connected({
      services: [
        { ...reporting, serverErrors: value(0), requests: value(40) },
        idleService("agentwatch-worker"),
        idleService("agentwatch-worker-candidate"),
      ],
    }),
  );
  assert.equal(figures(view.cards[0]).errors, "0 of 40 (0.00%)");
  assert.equal(
    figures(
      cloudView(connected({ sql: { ...sql, connectionsPeak: none } })).cards[3],
    ).connections,
    "No data",
  );
});

test("failed readings say unavailable or permission denied, not no data", () => {
  const failed: RunServiceReadings = {
    ...idleService("agentwatch-web"),
    requests: { state: "unavailable", reason: "HTTP 500" },
    serverErrors: { state: "unavailable", reason: "HTTP 500" },
    latencyP95Ms: { state: "unavailable", reason: "HTTP 500" },
    cpuP95: { state: "unavailable", reason: "HTTP 500" },
    memoryP95: { state: "unavailable", reason: "HTTP 500" },
    instancesActive: { state: "unavailable", reason: "HTTP 500" },
    instancesIdle: { state: "unavailable", reason: "HTTP 500" },
  };
  const view = cloudView(
    connected({
      services: [
        failed,
        idleService("agentwatch-worker"),
        idleService("agentwatch-worker-candidate"),
      ],
    }),
  );
  assert.equal(view.cards[0].status, "Unavailable");
  assert.equal(view.cards[0].tone, "unknown");
  assert.equal(figures(view.cards[0]).latency, "Unavailable");
  const denied = cloudView(
    connected({
      sql: {
        cpuMean: { state: "denied" },
        memoryMean: { state: "denied" },
        diskMean: { state: "denied" },
        connectionsPeak: { state: "denied" },
      },
    }),
  );
  assert.equal(denied.cards[3].status, "Permission denied");
});

test("not on Google Cloud says not connected, with no figures and no basis", () => {
  const view = cloudView({ state: "not-on-google-cloud" });
  assert.equal(view.badge.label, "Not connected");
  assert.equal(view.basis, null);
  assert.deepEqual(
    view.cards.map((card) => [card.name, card.status, card.figures.length]),
    [
      ["Cloud Run services", "Not connected: not running on Google Cloud", 0],
      ["Cloud SQL database", "Not connected: not running on Google Cloud", 0],
    ],
  );
  assert.match(view.answer, /not running on Google Cloud/);
});

test("permission denied names the role the web service account needs", () => {
  const view = cloudView({
    state: "permission-denied",
    projectId: "agentwatch-512815",
  });
  assert.equal(view.badge.label, "Permission denied");
  for (const card of view.cards) {
    assert.equal(card.status, "Permission denied");
    assert.match(card.detail, /roles\/monitoring\.viewer/);
    assert.match(card.detail, /HTTP 403/);
  }
  assert.match(view.answer, /roles\/monitoring\.viewer/);
});

test("unavailable gives the reason and says it is not no data", () => {
  const view = cloudView({
    state: "unavailable",
    reason: "no answer within 3 seconds",
  });
  assert.equal(view.badge.label, "Unavailable");
  assert.match(view.cards[0].detail, /no answer within 3 seconds/);
  assert.match(view.cards[0].detail, /not the same as no data or zero/);
  assert.deepEqual(view.cards[0].figures, []);
});
