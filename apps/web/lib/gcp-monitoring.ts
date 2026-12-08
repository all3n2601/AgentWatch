import { z } from "zod";

// Reads Google Cloud Monitoring for the admin "Our stack" page with nothing but `fetch`: an access
// token from the Cloud Run metadata server, then the REST method `projects.timeSeries.list`
// (ADR 0031). The page shows what these reads return and judges none of it.
//
// Every figure is for the last `WINDOW_MINUTES`, aggregated by Monitoring itself with ONE explicit
// alignment period as long as the window, so each series has a single point. Which statistic each
// metric uses is stated beside it in `METRICS`, because a mean, a peak and a 95th percentile are
// different measurements:
//   - Cloud Run distribution metrics (latency, CPU and memory utilization): the per-series
//     distributions are summed over the window (ALIGN_DELTA) and merged across revisions and
//     instances (REDUCE_PERCENTILE_95), so the figure is the 95th percentile of all observations,
//     not an average of percentiles.
//   - Cloud Run request count: summed over the window, grouped by response code class.
//   - Cloud Run instance count: the peak over the window, grouped by state (active, idle).
//   - Cloud SQL CPU, memory and disk utilization: the mean over the window.
//   - Cloud SQL connections (`num_backends`): the peak over the window, summed over databases.
//
// A reading is a measured value, "no data" (Monitoring returned no point for the window, which a
// service that scaled to zero legitimately produces) or a failure. No data is never turned into
// zero. Nothing here is run against real Cloud Monitoring in tests: `fetchImpl` is injected.

export const WINDOW_MINUTES = 15;
export const ALIGNMENT_PERIOD_SECONDS = WINDOW_MINUTES * 60;
export const REQUEST_TIMEOUT_MS = 3000;

export const RUN_SERVICES = [
  "agentwatch-web",
  "agentwatch-worker",
  "agentwatch-worker-candidate",
] as const;
export type RunServiceName = (typeof RUN_SERVICES)[number];

/** The Cloud SQL instance's `database_id` is `<project>:<instance>`; the instance name is fixed. */
export const SQL_INSTANCE_SUFFIX = "agentwatch-db";

const METADATA_ROOT = "http://metadata.google.internal/computeMetadata/v1";
const MONITORING_ROOT = "https://monitoring.googleapis.com/v3";
const PROJECT_ENV = "AGENTWATCH_GCP_PROJECT";
/** Cloud Run sets this on every service revision; its absence means "not on Cloud Run". */
const CLOUD_RUN_ENV = "K_SERVICE";
// Google Cloud project ids: 6 to 30 characters, lowercase letters, digits and hyphens, starting
// with a letter and not ending in a hyphen.
const PROJECT_ID = /^[a-z][a-z0-9-]{4,28}[a-z0-9]$/;

export type Reading =
  | { state: "value"; value: number }
  /** Monitoring answered, with no point for the window. */
  | { state: "no-data" }
  /** HTTP 403: the web service account lacks `roles/monitoring.viewer`, or the API is disabled. */
  | { state: "denied" }
  | { state: "unavailable"; reason: string };

export type RunServiceReadings = {
  service: RunServiceName;
  /** Requests counted in the window, all response codes. */
  requests: Reading;
  /** Requests counted with a 5xx response code class. */
  serverErrors: Reading;
  /** 95th percentile request latency, milliseconds. */
  latencyP95Ms: Reading;
  /** 95th percentile container CPU utilization over instances, a fraction (1 = the allocation). */
  cpuP95: Reading;
  /** 95th percentile container memory utilization over instances, a fraction. */
  memoryP95: Reading;
  /** Peak count of instances in the active state. */
  instancesActive: Reading;
  /** Peak count of instances in the idle state. */
  instancesIdle: Reading;
};

export type SqlReadings = {
  /** Mean CPU utilization over the window, a fraction. */
  cpuMean: Reading;
  /** Mean memory utilization over the window, a fraction. */
  memoryMean: Reading;
  /** Mean disk utilization over the window, a fraction. */
  diskMean: Reading;
  /** Peak PostgreSQL backend (connection) count, summed over databases. */
  connectionsPeak: Reading;
};

export type CloudSnapshot =
  | { state: "not-on-google-cloud" }
  /** Every query was refused with HTTP 403. */
  | { state: "permission-denied"; projectId: string }
  /** No query could be made or none succeeded, and not all were refused. */
  | { state: "unavailable"; reason: string }
  | {
      state: "connected";
      projectId: string;
      /** End of the window, ISO 8601 UTC. */
      asOf: string;
      windowMinutes: number;
      alignmentSeconds: number;
      services: RunServiceReadings[];
      sql: SqlReadings;
    };

type Failure = { state: "denied" } | { state: "unavailable"; reason: string };

// A distribution reduced to a percentile and a count both come back as `doubleValue` or
// `int64Value`; int64 travels as a string in JSON. Anything else (a distribution or boolean
// value, a missing value) means the query is not the one this module made, so it is rejected.
const POINT = z.object({
  interval: z.object({ endTime: z.string().min(1) }),
  value: z
    .object({
      doubleValue: z.number().optional(),
      int64Value: z.union([z.string(), z.number()]).optional(),
    })
    .refine(
      (value) =>
        value.doubleValue !== undefined || value.int64Value !== undefined,
      "no numeric value",
    ),
});
const LABELS = z.record(z.string(), z.string());
const SERIES = z.object({
  metric: z.object({ labels: LABELS.optional() }),
  resource: z.object({ labels: LABELS.optional() }),
  points: z.array(POINT).optional(),
});
const LIST_RESPONSE = z.object({
  timeSeries: z.array(SERIES).optional(),
  nextPageToken: z.string().optional(),
});
const TOKEN_RESPONSE = z.object({ access_token: z.string().min(1) });

type ParsedSeries = {
  labels: Record<string, string>;
  /** The value of the newest point, or null when the series has no point. */
  value: number | null;
};
type QueryResult =
  { ok: true; series: ParsedSeries[] } | ({ ok: false } & Failure);

function numericValue(value: {
  doubleValue?: number;
  int64Value?: string | number;
}): number | null {
  const number =
    value.doubleValue ??
    (typeof value.int64Value === "string"
      ? value.int64Value.trim() === ""
        ? Number.NaN
        : Number(value.int64Value)
      : value.int64Value);
  return typeof number === "number" && Number.isFinite(number) ? number : null;
}

/**
 * Parses a `timeSeries.list` body. Returns null when the body is not the documented shape, holds
 * a value that is not a finite number, or says there is another page: a truncated answer is not
 * reported as complete.
 */
export function parseTimeSeries(body: unknown): ParsedSeries[] | null {
  const parsed = LIST_RESPONSE.safeParse(body);
  if (!parsed.success || parsed.data.nextPageToken) return null;
  const series: ParsedSeries[] = [];
  for (const item of parsed.data.timeSeries ?? []) {
    const labels = { ...item.metric.labels, ...item.resource.labels };
    let newest: { at: number; value: number } | null = null;
    for (const point of item.points ?? []) {
      const at = Date.parse(point.interval.endTime);
      const value = numericValue(point.value);
      if (!Number.isFinite(at) || value === null) return null;
      if (newest === null || at > newest.at) newest = { at, value };
    }
    series.push({ labels, value: newest?.value ?? null });
  }
  return series;
}

type QuerySpec = {
  metricType: string;
  resourceFilter: string;
  aligner: string;
  reducer: string;
  groupBy: string[];
};

function filterOf(spec: QuerySpec): string {
  return `metric.type="${spec.metricType}" AND ${spec.resourceFilter}`;
}

const RUN_FILTER = `resource.type="cloud_run_revision" AND resource.labels.service_name=one_of(${RUN_SERVICES.map((name) => `"${name}"`).join(",")})`;
const SQL_FILTER = `resource.type="cloudsql_database" AND resource.labels.database_id=ends_with("${SQL_INSTANCE_SUFFIX}")`;
const BY_SERVICE = "resource.labels.service_name";

// One query per metric across the three services, grouped by service name, so nine requests make
// the whole page. `ALIGN_DELTA` + `REDUCE_PERCENTILE_95` is the pairing Cloud Monitoring's own
// charts use for Cloud Run distribution metrics.
const METRICS = {
  requestCount: {
    metricType: "run.googleapis.com/request_count",
    resourceFilter: RUN_FILTER,
    aligner: "ALIGN_DELTA",
    reducer: "REDUCE_SUM",
    groupBy: [BY_SERVICE, "metric.labels.response_code_class"],
  },
  latency: {
    metricType: "run.googleapis.com/request_latencies",
    resourceFilter: RUN_FILTER,
    aligner: "ALIGN_DELTA",
    reducer: "REDUCE_PERCENTILE_95",
    groupBy: [BY_SERVICE],
  },
  cpu: {
    metricType: "run.googleapis.com/container/cpu/utilizations",
    resourceFilter: RUN_FILTER,
    aligner: "ALIGN_DELTA",
    reducer: "REDUCE_PERCENTILE_95",
    groupBy: [BY_SERVICE],
  },
  memory: {
    metricType: "run.googleapis.com/container/memory/utilizations",
    resourceFilter: RUN_FILTER,
    aligner: "ALIGN_DELTA",
    reducer: "REDUCE_PERCENTILE_95",
    groupBy: [BY_SERVICE],
  },
  instances: {
    metricType: "run.googleapis.com/container/instance_count",
    resourceFilter: RUN_FILTER,
    aligner: "ALIGN_MAX",
    reducer: "REDUCE_SUM",
    groupBy: [BY_SERVICE, "metric.labels.state"],
  },
  sqlCpu: {
    metricType: "cloudsql.googleapis.com/database/cpu/utilization",
    resourceFilter: SQL_FILTER,
    aligner: "ALIGN_MEAN",
    reducer: "REDUCE_MEAN",
    groupBy: [],
  },
  sqlMemory: {
    metricType: "cloudsql.googleapis.com/database/memory/utilization",
    resourceFilter: SQL_FILTER,
    aligner: "ALIGN_MEAN",
    reducer: "REDUCE_MEAN",
    groupBy: [],
  },
  sqlDisk: {
    metricType: "cloudsql.googleapis.com/database/disk/utilization",
    resourceFilter: SQL_FILTER,
    aligner: "ALIGN_MEAN",
    reducer: "REDUCE_MEAN",
    groupBy: [],
  },
  sqlConnections: {
    metricType: "cloudsql.googleapis.com/database/postgresql/num_backends",
    resourceFilter: SQL_FILTER,
    aligner: "ALIGN_MAX",
    reducer: "REDUCE_SUM",
    groupBy: [],
  },
} satisfies Record<string, QuerySpec>;
type MetricKey = keyof typeof METRICS;

type Environment = Readonly<Record<string, string | undefined>>;
type Options = {
  env?: Environment;
  fetchImpl?: typeof fetch;
  now?: () => Date;
  timeoutMs?: number;
};

async function fetchJson(
  fetchImpl: typeof fetch,
  url: string,
  headers: Record<string, string>,
  timeoutMs: number,
): Promise<{ ok: true; body: unknown } | ({ ok: false } & Failure)> {
  let response: Response;
  try {
    response = await fetchImpl(url, {
      cache: "no-store",
      headers,
      signal: AbortSignal.timeout(timeoutMs),
    });
  } catch {
    return {
      ok: false,
      state: "unavailable",
      reason: `no answer within ${timeoutMs / 1000} seconds`,
    };
  }
  if (response.status === 403) return { ok: false, state: "denied" };
  if (!response.ok)
    return {
      ok: false,
      state: "unavailable",
      reason: `HTTP ${response.status}`,
    };
  try {
    return { ok: true, body: await response.json() };
  } catch {
    return {
      ok: false,
      state: "unavailable",
      reason: "the body was not JSON",
    };
  }
}

async function readAccessToken(
  fetchImpl: typeof fetch,
  timeoutMs: number,
): Promise<{ ok: true; token: string } | { ok: false; reason: string }> {
  const answer = await fetchJson(
    fetchImpl,
    `${METADATA_ROOT}/instance/service-accounts/default/token`,
    { "Metadata-Flavor": "Google" },
    timeoutMs,
  );
  if (!answer.ok)
    return {
      ok: false,
      reason: `the metadata server gave no access token (${answer.state === "denied" ? "HTTP 403" : answer.reason})`,
    };
  const token = TOKEN_RESPONSE.safeParse(answer.body);
  if (!token.success)
    return {
      ok: false,
      reason: "the metadata server's token answer was not the documented shape",
    };
  return { ok: true, token: token.data.access_token };
}

async function readProjectId(
  env: Environment,
  fetchImpl: typeof fetch,
  timeoutMs: number,
): Promise<{ ok: true; projectId: string } | { ok: false; reason: string }> {
  const configured = env[PROJECT_ENV]?.trim();
  if (configured)
    return PROJECT_ID.test(configured)
      ? { ok: true, projectId: configured }
      : { ok: false, reason: `${PROJECT_ENV} is not a valid project id` };
  let projectId = "";
  try {
    const response = await fetchImpl(`${METADATA_ROOT}/project/project-id`, {
      cache: "no-store",
      headers: { "Metadata-Flavor": "Google" },
      signal: AbortSignal.timeout(timeoutMs),
    });
    if (response.ok) projectId = (await response.text()).trim();
  } catch {
    // Reported below with the other way this can fail: no valid id came back.
  }
  return PROJECT_ID.test(projectId)
    ? { ok: true, projectId }
    : {
        ok: false,
        reason: `${PROJECT_ENV} is not set and the metadata server did not give a valid project id`,
      };
}

async function runQuery(
  fetchImpl: typeof fetch,
  timeoutMs: number,
  projectId: string,
  token: string,
  spec: QuerySpec,
  interval: { start: string; end: string },
): Promise<QueryResult> {
  const params = new URLSearchParams({
    filter: filterOf(spec),
    "interval.startTime": interval.start,
    "interval.endTime": interval.end,
    "aggregation.alignmentPeriod": `${ALIGNMENT_PERIOD_SECONDS}s`,
    "aggregation.perSeriesAligner": spec.aligner,
    "aggregation.crossSeriesReducer": spec.reducer,
    view: "FULL",
  });
  for (const field of spec.groupBy)
    params.append("aggregation.groupByFields", field);
  const answer = await fetchJson(
    fetchImpl,
    `${MONITORING_ROOT}/projects/${encodeURIComponent(projectId)}/timeSeries?${params}`,
    { Authorization: `Bearer ${token}` },
    timeoutMs,
  );
  if (!answer.ok) return answer;
  const series = parseTimeSeries(answer.body);
  return series === null
    ? {
        ok: false,
        state: "unavailable",
        reason: "the answer was not the documented shape",
      }
    : { ok: true, series };
}

function failureReading(result: Extract<QueryResult, { ok: false }>): Reading {
  return result.state === "denied"
    ? { state: "denied" }
    : { state: "unavailable", reason: result.reason };
}

/** The sum of the series' values that match, or no data when none has a value. */
function sumOf(
  result: QueryResult,
  matches: (labels: Record<string, string>) => boolean,
): Reading {
  if (!result.ok) return failureReading(result);
  const values = result.series
    .filter((series) => matches(series.labels))
    .map((series) => series.value)
    .filter((value): value is number => value !== null);
  return values.length === 0
    ? { state: "no-data" }
    : {
        state: "value",
        value: values.reduce((total, value) => total + value, 0),
      };
}

const forService = (service: string) => (labels: Record<string, string>) =>
  labels.service_name === service;

function serviceReadings(
  service: RunServiceName,
  results: Record<MetricKey, QueryResult>,
): RunServiceReadings {
  const own = forService(service);
  // Monitoring lists a request-count series only for a class that had requests, so with some
  // requests counted, no 5xx series means no 5xx request, not missing data.
  const requests = sumOf(results.requestCount, own);
  const serverErrors: Reading =
    requests.state === "value"
      ? sumOf(
          results.requestCount,
          (labels) => own(labels) && labels.response_code_class === "5xx",
        )
      : requests;
  return {
    service,
    requests,
    serverErrors:
      requests.state === "value" && serverErrors.state === "no-data"
        ? { state: "value", value: 0 }
        : serverErrors,
    latencyP95Ms: sumOf(results.latency, own),
    cpuP95: sumOf(results.cpu, own),
    memoryP95: sumOf(results.memory, own),
    instancesActive: sumOf(
      results.instances,
      (labels) => own(labels) && labels.state === "active",
    ),
    instancesIdle: sumOf(
      results.instances,
      (labels) => own(labels) && labels.state === "idle",
    ),
  };
}

function sqlReadings(results: Record<MetricKey, QueryResult>): SqlReadings {
  const any = () => true;
  return {
    cpuMean: sumOf(results.sqlCpu, any),
    memoryMean: sumOf(results.sqlMemory, any),
    diskMean: sumOf(results.sqlDisk, any),
    connectionsPeak: sumOf(results.sqlConnections, any),
  };
}

/**
 * Reads the last `WINDOW_MINUTES` of Cloud Run and Cloud SQL metrics. Off Cloud Run (no
 * `K_SERVICE`: local development, Docker Compose) it makes no request and says so. The access
 * token is used for these requests only and appears in no result.
 */
export async function readCloudMonitoring({
  env = process.env,
  fetchImpl = fetch,
  now = () => new Date(),
  timeoutMs = REQUEST_TIMEOUT_MS,
}: Options = {}): Promise<CloudSnapshot> {
  if (!env[CLOUD_RUN_ENV]) return { state: "not-on-google-cloud" };
  const [token, project] = await Promise.all([
    readAccessToken(fetchImpl, timeoutMs),
    readProjectId(env, fetchImpl, timeoutMs),
  ]);
  if (!token.ok) return { state: "unavailable", reason: token.reason };
  if (!project.ok) return { state: "unavailable", reason: project.reason };

  const end = now();
  const interval = {
    start: new Date(end.getTime() - WINDOW_MINUTES * 60_000).toISOString(),
    end: end.toISOString(),
  };
  const keys = Object.keys(METRICS) as MetricKey[];
  const answers = await Promise.all(
    keys.map((key) =>
      runQuery(
        fetchImpl,
        timeoutMs,
        project.projectId,
        token.token,
        METRICS[key],
        interval,
      ),
    ),
  );
  const results = Object.fromEntries(
    keys.map((key, index) => [key, answers[index]]),
  ) as Record<MetricKey, QueryResult>;

  if (answers.every((answer) => !answer.ok)) {
    if (answers.every((answer) => !answer.ok && answer.state === "denied"))
      return { state: "permission-denied", projectId: project.projectId };
    const reasons = new Set(
      answers.map((answer) =>
        answer.ok ? "" : answer.state === "denied" ? "HTTP 403" : answer.reason,
      ),
    );
    return {
      state: "unavailable",
      reason: `no Cloud Monitoring query succeeded (${[...reasons].join("; ")})`,
    };
  }
  return {
    state: "connected",
    projectId: project.projectId,
    asOf: interval.end,
    windowMinutes: WINDOW_MINUTES,
    alignmentSeconds: ALIGNMENT_PERIOD_SECONDS,
    services: RUN_SERVICES.map((service) => serviceReadings(service, results)),
    sql: sqlReadings(results),
  };
}
