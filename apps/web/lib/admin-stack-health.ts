import type { ServerLoad } from "./admin-analysis-schema";
import type { Loaded } from "./admin-data";
import { durationWords } from "./analysis-format";
import type { ProbeResult } from "./stack-probe";

// What the "Our stack" half of the Health page shows, judged from what can be measured today:
// one readiness probe of the ingestion worker and the time of the last report it stored. No
// threshold is applied to the last-report time: it is shown, not judged. Google Cloud metrics are not read
// by anything yet, so they are listed as not connected, never as healthy or zero.

export type StackTone = "ok" | "bad" | "unknown" | "info";

export type StackCheck = {
  id: "api" | "database" | "reports";
  name: string;
  tone: StackTone;
  /** One or two words: "Answering", "Not answering", "Unknown". */
  status: string;
  /** The measured figure to show beside the status ("4 ms"), or null when there is none. */
  metric: string | null;
  detail: string;
};

export type NotConnected = { id: string; name: string; detail: string };

export type StackView = {
  answer: string;
  checks: StackCheck[];
  notConnected: NotConnected[];
  /** When the probes were read, so the page can say how fresh they are. */
  checkedAt: string;
};

const NOT_CONNECTED: NotConnected[] = [
  {
    id: "cloud-run",
    name: "Cloud Run services",
    detail:
      "CPU, memory, request latency and 5xx rate need Google Cloud Monitoring access, which this page does not have yet.",
  },
  {
    id: "cloud-sql",
    name: "Cloud SQL database",
    detail:
      "CPU, connections and disk use need Google Cloud Monitoring access, which this page does not have yet.",
  },
];

// Both checks come from the one `/readyz` request. A worker that answers it, ready or with its own
// "database unavailable" 503, is answering; only the database check says whether it is ready.
function apiCheck(readiness: ProbeResult): StackCheck {
  const base = { id: "api", name: "Ingestion API" } as const;
  switch (readiness.state) {
    case "ok":
      return {
        ...base,
        tone: "ok",
        status: "Answering",
        metric: `${readiness.elapsedMs} ms`,
        detail: `/readyz answered in ${readiness.elapsedMs} ms, measured from the web server.`,
      };
    case "unavailable":
      return {
        ...base,
        tone: "ok",
        status: "Answering",
        metric: `${readiness.elapsedMs} ms`,
        detail: `/readyz answered 503 in ${readiness.elapsedMs} ms: the worker is reachable but reports itself not ready.`,
      };
    case "unreachable":
      return {
        ...base,
        tone: "bad",
        status: "Not answering",
        metric: null,
        detail: "/readyz gave no answer within 3 seconds.",
      };
    case "unexpected":
      return {
        ...base,
        tone: "bad",
        status: "Answering with an error",
        metric: null,
        detail: `/readyz answered HTTP ${readiness.httpStatus}, or with a body that is not the worker's.`,
      };
  }
}

function databaseCheck(readiness: ProbeResult): StackCheck {
  const base = { id: "database", name: "Database" } as const;
  switch (readiness.state) {
    case "ok":
      return {
        ...base,
        tone: "ok",
        status: "Reachable",
        metric: `${readiness.elapsedMs} ms`,
        detail: `/readyz reported PostgreSQL ready in ${readiness.elapsedMs} ms, measured from the web server.`,
      };
    case "unavailable":
      return {
        ...base,
        tone: "bad",
        status: "Not reachable",
        metric: `${readiness.elapsedMs} ms`,
        detail:
          "/readyz answered 503: the ingestion API is up but cannot reach PostgreSQL.",
      };
    case "unreachable":
      return {
        ...base,
        tone: "unknown",
        status: "Unknown",
        metric: null,
        detail:
          "The ingestion API did not answer /readyz within 3 seconds, so its database could not be checked.",
      };
    case "unexpected":
      return {
        ...base,
        tone: "unknown",
        status: "Unknown",
        metric: null,
        detail: `/readyz answered HTTP ${readiness.httpStatus}, or with a body that is not the worker's, so its database could not be confirmed.`,
      };
  }
}

function reportsCheck(load: Loaded<ServerLoad>, asOfMs: number): StackCheck {
  const base = { id: "reports", name: "Last report received" } as const;
  if (load.status === "unavailable")
    return {
      ...base,
      tone: "unknown",
      status: "Unknown",
      metric: null,
      detail:
        "The server-load read failed, so when the last report arrived is not known. That is not the same as no reports.",
    };
  const { last_minute: last } = load.data.totals;
  const days = load.data.window.days;
  if (last === null)
    return {
      ...base,
      tone: "info",
      status: "None yet",
      metric: null,
      detail: `No report was stored in the last ${days} days.`,
    };
  const ageMs = asOfMs - Date.parse(last);
  const ago = Number.isFinite(ageMs)
    ? `${durationWords(Math.max(0, ageMs))} ago`
    : "at an unknown time";
  return {
    ...base,
    tone: "info",
    status: ago,
    metric: `${last.slice(0, 16).replace("T", " ")} UTC`,
    detail: `Newest: ${last.slice(0, 16).replace("T", " ")} UTC, as the server received it. Shown, not judged: no limit is set.`,
  };
}

function answerOf(checks: StackCheck[]): string {
  const [api, database, reports] = checks;
  if (api.tone === "bad")
    return "The ingestion API is not answering normally, so the database and the reports could not be checked.";
  if (database.tone === "bad")
    return "The ingestion API is answering but cannot reach its database.";
  if (database.tone === "unknown")
    return "The ingestion API is answering; its database could not be confirmed.";
  const answering = "The ingestion API and its database are answering";
  if (reports.tone === "unknown")
    return `${answering}; the time of the last report could not be read.`;
  return reports.status === "None yet"
    ? `${answering}. No report has arrived yet.`
    : `${answering}. The last report arrived ${reports.status}.`;
}

export function stackView({
  readiness,
  load,
  asOf,
}: {
  readiness: ProbeResult;
  load: Loaded<ServerLoad>;
  asOf: string;
}): StackView {
  const checks = [
    apiCheck(readiness),
    databaseCheck(readiness),
    reportsCheck(load, Date.parse(asOf)),
  ];
  return {
    answer: answerOf(checks),
    checks,
    notConnected: NOT_CONNECTED,
    checkedAt: asOf,
  };
}
