import assert from "node:assert/strict";
import test from "node:test";
import {
  ALIGNMENT_PERIOD_SECONDS,
  parseTimeSeries,
  readCloudMonitoring,
  type CloudSnapshot,
  type Reading,
} from "../lib/gcp-monitoring";

const TOKEN = "FAKE-ACCESS-TOKEN-71c2";
const NOW = new Date("2026-12-07T12:00:00.000Z");
const ON_CLOUD_RUN = { K_SERVICE: "agentwatch-web" };

type Reply = {
  status?: number;
  body?: unknown;
  text?: string;
  throws?: boolean;
};
type Call = { url: string; headers: Record<string, string> };

const point = (value: { doubleValue: number } | { int64Value: string }) => ({
  interval: { endTime: "2026-12-07T12:00:00Z" },
  value,
});
const series = (
  metric: Record<string, string>,
  resource: Record<string, string>,
  value: { doubleValue: number } | { int64Value: string } | null,
) => ({
  metric: { labels: metric },
  resource: { labels: resource },
  points: value === null ? [] : [point(value)],
});
const run = (service: string) => ({ service_name: service });
const sqlResource = {
  database_id: "agentwatch-512815:us-central1:agentwatch-db",
};

/** Replies by metric type; a metric with no entry gets an empty, valid answer (no series). */
function fakeGoogle(
  replies: Record<string, Reply> = {},
  overrides: { token?: Reply; project?: Reply } = {},
) {
  const calls: Call[] = [];
  const fetchImpl = (async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    calls.push({
      url,
      headers: { ...(init?.headers as Record<string, string>) },
    });
    let reply: Reply;
    if (url.endsWith("/service-accounts/default/token"))
      reply = overrides.token ?? {
        body: { access_token: TOKEN, expires_in: 3000 },
      };
    else if (url.endsWith("/project/project-id"))
      reply = overrides.project ?? { text: "agentwatch-512815" };
    else {
      const metric = new URL(url).searchParams
        .get("filter")!
        .match(/metric\.type="([^"]+)"/)![1];
      reply = replies[metric] ?? { body: {} };
    }
    if (reply.throws) throw new DOMException("timed out", "TimeoutError");
    const text = reply.text ?? JSON.stringify(reply.body ?? {});
    return new Response(text, { status: reply.status ?? 200 });
  }) as typeof fetch;
  return { fetchImpl, calls };
}

const read = (
  fake: ReturnType<typeof fakeGoogle>,
  env: Record<string, string> = ON_CLOUD_RUN,
) => readCloudMonitoring({ env, fetchImpl: fake.fetchImpl, now: () => NOW });

function connected(snapshot: CloudSnapshot) {
  assert.equal(snapshot.state, "connected");
  if (snapshot.state !== "connected") throw new Error("unreachable");
  return snapshot;
}
const valueOf = (reading: Reading) => {
  assert.equal(reading.state, "value");
  return reading.state === "value" ? reading.value : Number.NaN;
};

const SERVICES_DATA: Record<string, Reply> = {
  "run.googleapis.com/request_count": {
    body: {
      timeSeries: [
        series({ response_code_class: "2xx" }, run("agentwatch-web"), {
          int64Value: "190",
        }),
        series({ response_code_class: "5xx" }, run("agentwatch-web"), {
          int64Value: "10",
        }),
        series({ response_code_class: "2xx" }, run("agentwatch-worker"), {
          int64Value: "50",
        }),
      ],
    },
  },
  "run.googleapis.com/request_latencies": {
    body: {
      timeSeries: [series({}, run("agentwatch-web"), { doubleValue: 182.4 })],
    },
  },
  "run.googleapis.com/container/cpu/utilizations": {
    body: {
      timeSeries: [series({}, run("agentwatch-web"), { doubleValue: 0.123 })],
    },
  },
  "run.googleapis.com/container/memory/utilizations": {
    body: {
      timeSeries: [series({}, run("agentwatch-web"), { doubleValue: 0.41 })],
    },
  },
  "run.googleapis.com/container/instance_count": {
    body: {
      timeSeries: [
        series({ state: "active" }, run("agentwatch-web"), { int64Value: "2" }),
        series({ state: "idle" }, run("agentwatch-web"), { int64Value: "1" }),
      ],
    },
  },
  "cloudsql.googleapis.com/database/cpu/utilization": {
    body: { timeSeries: [series({}, sqlResource, { doubleValue: 0.07 })] },
  },
  "cloudsql.googleapis.com/database/memory/utilization": {
    body: { timeSeries: [series({}, sqlResource, { doubleValue: 0.5 })] },
  },
  "cloudsql.googleapis.com/database/disk/utilization": {
    body: { timeSeries: [series({}, sqlResource, { doubleValue: 0.04 })] },
  },
  "cloudsql.googleapis.com/database/postgresql/num_backends": {
    body: { timeSeries: [series({}, sqlResource, { int64Value: "6" })] },
  },
};

test("off Cloud Run it makes no request and says it is not on Google Cloud", async () => {
  const fake = fakeGoogle();
  assert.deepEqual(await read(fake, {}), { state: "not-on-google-cloud" });
  assert.equal(fake.calls.length, 0);
});

test("measured series become readings for each service and for Cloud SQL", async () => {
  const snapshot = connected(await read(fakeGoogle(SERVICES_DATA)));
  assert.equal(snapshot.projectId, "agentwatch-512815");
  assert.equal(snapshot.asOf, NOW.toISOString());
  assert.equal(snapshot.alignmentSeconds, ALIGNMENT_PERIOD_SECONDS);
  const [web, worker, candidate] = snapshot.services;
  assert.deepEqual(
    snapshot.services.map((item) => item.service),
    ["agentwatch-web", "agentwatch-worker", "agentwatch-worker-candidate"],
  );
  assert.equal(valueOf(web.requests), 200);
  assert.equal(valueOf(web.serverErrors), 10);
  assert.equal(valueOf(web.latencyP95Ms), 182.4);
  assert.equal(valueOf(web.cpuP95), 0.123);
  assert.equal(valueOf(web.memoryP95), 0.41);
  assert.equal(valueOf(web.instancesActive), 2);
  assert.equal(valueOf(web.instancesIdle), 1);
  assert.equal(valueOf(snapshot.sql.cpuMean), 0.07);
  assert.equal(valueOf(snapshot.sql.memoryMean), 0.5);
  assert.equal(valueOf(snapshot.sql.diskMean), 0.04);
  assert.equal(valueOf(snapshot.sql.connectionsPeak), 6);
  // The worker had requests and no 5xx series: a measured zero. Its other metrics returned
  // nothing: no data, never zero. The candidate has nothing at all.
  assert.equal(valueOf(worker.serverErrors), 0);
  assert.equal(worker.latencyP95Ms.state, "no-data");
  assert.equal(candidate.requests.state, "no-data");
  assert.equal(candidate.serverErrors.state, "no-data");
  assert.equal(candidate.instancesActive.state, "no-data");
});

test("an empty answer and a series without points are no data, not zero", async () => {
  const snapshot = connected(
    await read(
      fakeGoogle({
        "run.googleapis.com/request_count": { body: { timeSeries: [] } },
        "run.googleapis.com/request_latencies": {
          body: { timeSeries: [series({}, run("agentwatch-web"), null)] },
        },
        "cloudsql.googleapis.com/database/cpu/utilization": {
          body: { timeSeries: [series({}, sqlResource, { doubleValue: 0 })] },
        },
      }),
    ),
  );
  const web = snapshot.services[0];
  assert.deepEqual(web.requests, { state: "no-data" });
  assert.deepEqual(web.serverErrors, { state: "no-data" });
  assert.deepEqual(web.latencyP95Ms, { state: "no-data" });
  assert.deepEqual(snapshot.sql.cpuMean, { state: "value", value: 0 });
  assert.deepEqual(snapshot.sql.diskMean, { state: "no-data" });
});

test("the queries name the metric, window, alignment period, statistic and bearer token", async () => {
  const fake = fakeGoogle(SERVICES_DATA);
  await read(fake);
  const monitoring = fake.calls.filter((call) =>
    call.url.includes("monitoring.googleapis.com"),
  );
  assert.equal(monitoring.length, 9);
  const latency = new URL(
    monitoring.find((call) => call.url.includes("request_latencies"))!.url,
  );
  assert.equal(latency.pathname, "/v3/projects/agentwatch-512815/timeSeries");
  assert.equal(
    latency.searchParams.get("interval.endTime"),
    "2026-12-07T12:00:00.000Z",
  );
  assert.equal(
    latency.searchParams.get("interval.startTime"),
    "2026-12-07T11:45:00.000Z",
  );
  assert.equal(latency.searchParams.get("aggregation.alignmentPeriod"), "900s");
  assert.equal(
    latency.searchParams.get("aggregation.perSeriesAligner"),
    "ALIGN_DELTA",
  );
  assert.equal(
    latency.searchParams.get("aggregation.crossSeriesReducer"),
    "REDUCE_PERCENTILE_95",
  );
  assert.deepEqual(latency.searchParams.getAll("aggregation.groupByFields"), [
    "resource.labels.service_name",
  ]);
  assert.match(
    latency.searchParams.get("filter")!,
    /agentwatch-worker-candidate/,
  );
  const sql = new URL(
    monitoring.find((call) =>
      call.url.includes("cloudsql.googleapis.com%2Fdatabase%2Fcpu"),
    )!.url,
  );
  assert.match(
    sql.searchParams.get("filter")!,
    /database_id=ends_with\("agentwatch-db"\)/,
  );
  for (const call of monitoring)
    assert.equal(call.headers.Authorization, `Bearer ${TOKEN}`);
  const token = fake.calls.find((call) => call.url.endsWith("/default/token"))!;
  assert.equal(token.headers["Metadata-Flavor"], "Google");
});

test("the project id comes from the environment first, then from the metadata server", async () => {
  const fromEnv = fakeGoogle();
  await read(fromEnv, {
    ...ON_CLOUD_RUN,
    AGENTWATCH_GCP_PROJECT: "my-project-12345",
  });
  assert.ok(
    fromEnv.calls.every((call) => !call.url.endsWith("/project/project-id")),
  );
  assert.ok(
    fromEnv.calls.some((call) =>
      call.url.includes("/projects/my-project-12345/"),
    ),
  );

  const fromMetadata = fakeGoogle();
  await read(fromMetadata);
  assert.ok(
    fromMetadata.calls.some((call) => call.url.endsWith("/project/project-id")),
  );
});

test("an invalid project id is unavailable and nothing is queried", async () => {
  const fake = fakeGoogle();
  const snapshot = await read(fake, {
    ...ON_CLOUD_RUN,
    AGENTWATCH_GCP_PROJECT: "../x?y=1",
  });
  assert.equal(snapshot.state, "unavailable");
  assert.equal(
    fake.calls.filter((call) => call.url.includes("monitoring.googleapis"))
      .length,
    0,
  );
});

test("HTTP 403 on every query is permission denied, naming the project", async () => {
  const denied: Reply = {
    status: 403,
    body: { error: { status: "PERMISSION_DENIED" } },
  };
  const fake = fakeGoogle(
    Object.fromEntries(
      Object.keys(SERVICES_DATA).map((metric) => [metric, denied]),
    ),
  );
  assert.deepEqual(await read(fake), {
    state: "permission-denied",
    projectId: "agentwatch-512815",
  });
});

test("a 403 on one query leaves that reading denied and the others measured", async () => {
  const snapshot = connected(
    await read(
      fakeGoogle({
        ...SERVICES_DATA,
        "cloudsql.googleapis.com/database/disk/utilization": { status: 403 },
      }),
    ),
  );
  assert.deepEqual(snapshot.sql.diskMean, { state: "denied" });
  assert.equal(valueOf(snapshot.sql.cpuMean), 0.07);
});

test("a timeout on every request is unavailable, not no data", async () => {
  const fake = fakeGoogle(
    Object.fromEntries(
      Object.keys(SERVICES_DATA).map((metric) => [metric, { throws: true }]),
    ),
  );
  const snapshot = await read(fake);
  assert.equal(snapshot.state, "unavailable");
  if (snapshot.state === "unavailable")
    assert.match(snapshot.reason, /no answer within 3 seconds/);
});

test("a timeout on one query is an unavailable reading beside measured ones", async () => {
  const snapshot = connected(
    await read(
      fakeGoogle({
        ...SERVICES_DATA,
        "run.googleapis.com/request_latencies": { throws: true },
      }),
    ),
  );
  assert.equal(snapshot.services[0].latencyP95Ms.state, "unavailable");
  assert.equal(valueOf(snapshot.services[0].cpuP95), 0.123);
});

test("a failing token read is unavailable and queries nothing", async () => {
  for (const token of [
    { throws: true },
    { status: 404 },
    { body: { nothing: true } },
  ]) {
    const fake = fakeGoogle({}, { token });
    const snapshot = await read(fake);
    assert.equal(snapshot.state, "unavailable");
    assert.equal(
      fake.calls.filter((call) => call.url.includes("monitoring.googleapis"))
        .length,
      0,
    );
  }
});

test("the token never appears in a result", async () => {
  for (const snapshot of [
    await read(fakeGoogle(SERVICES_DATA)),
    await read(
      fakeGoogle({}, { token: { body: { access_token: TOKEN, bogus: 1 } } }),
    ),
  ])
    assert.doesNotMatch(JSON.stringify(snapshot), new RegExp(TOKEN));
});

test("a malformed body makes that reading unavailable instead of empty or zero", async () => {
  const bad: Reply[] = [
    {
      body: {
        timeSeries: [{ metric: {}, resource: {}, points: [{ value: {} }] }],
      },
    },
    { body: { timeSeries: "nope" } },
    { text: "<html>not json</html>" },
    { body: { timeSeries: [], nextPageToken: "more" } },
    {
      body: {
        timeSeries: [
          series({}, run("agentwatch-web"), { doubleValue: Number.NaN }),
        ],
      },
    },
    {
      body: {
        timeSeries: [
          {
            metric: { labels: {} },
            resource: { labels: run("agentwatch-web") },
            points: [
              {
                interval: { endTime: "2026-12-07T12:00:00Z" },
                value: { int64Value: "abc" },
              },
            ],
          },
        ],
      },
    },
  ];
  for (const reply of bad) {
    const snapshot = connected(
      await read(
        fakeGoogle({
          ...SERVICES_DATA,
          "run.googleapis.com/request_latencies": reply,
        }),
      ),
    );
    assert.equal(
      snapshot.services[0].latencyP95Ms.state,
      "unavailable",
      JSON.stringify(reply),
    );
    assert.equal(valueOf(snapshot.services[0].cpuP95), 0.123);
  }
});

test("parseTimeSeries takes the newest point and accepts int64 as a string", () => {
  const parsed = parseTimeSeries({
    timeSeries: [
      {
        metric: { labels: { state: "active" } },
        resource: { labels: { service_name: "agentwatch-web" } },
        points: [
          {
            interval: { endTime: "2026-12-07T12:00:00Z" },
            value: { int64Value: "4" },
          },
          {
            interval: { endTime: "2026-12-07T11:55:00Z" },
            value: { int64Value: "9" },
          },
        ],
      },
    ],
  });
  assert.deepEqual(parsed, [
    { labels: { state: "active", service_name: "agentwatch-web" }, value: 4 },
  ]);
  assert.deepEqual(parseTimeSeries({}), []);
});
