import { formatCount } from "./analysis-format";
import type {
  CloudSnapshot,
  Reading,
  RunServiceReadings,
  SqlReadings,
} from "./gcp-monitoring";

// What the "Google Cloud" half of the Our stack page shows, from one `CloudSnapshot`. Figures are
// shown with their unit and statistic and are not judged: no threshold turns a CPU or latency
// figure into "healthy" or "unhealthy", because none has been chosen from measurement. The tone
// only separates "figures" (info) from "could not read" (unknown).

export type CloudTone = "info" | "unknown";

export type CloudFigure = {
  id: string;
  /** What is measured and the statistic, e.g. "Latency, 95th percentile". */
  label: string;
  /** The figure with its unit, or the words for the missing state. */
  value: string;
  /** True when the value is a measurement, false for "No data" and failures. */
  measured: boolean;
};

export type CloudCard = {
  id: string;
  name: string;
  tone: CloudTone;
  /** "Reporting", "No data in the last 15 minutes", "Not connected", "Permission denied"... */
  status: string;
  detail: string;
  figures: CloudFigure[];
};

export type CloudView = {
  state: CloudSnapshot["state"];
  badge: { label: string; tone: CloudTone };
  /** One sentence for the page's screen-reader summary. */
  answer: string;
  /** The window, statistic and "as of" time, or null when nothing was read. */
  basis: string | null;
  cards: CloudCard[];
};

const NO_DATA = "No data";
const UNAVAILABLE = "Unavailable";
const DENIED = "Permission denied";
const VIEWER_ROLE = "roles/monitoring.viewer";

const GOOGLE_CLOUD_CARDS = [
  { id: "cloud-run", name: "Cloud Run services" },
  { id: "cloud-sql", name: "Cloud SQL database" },
] as const;

const percent = (fraction: number) => `${(fraction * 100).toFixed(1)}%`;
const milliseconds = (value: number) => `${formatCount(Math.round(value))} ms`;
const count = (value: number) => formatCount(Math.round(value));

function figure(
  id: string,
  label: string,
  reading: Reading,
  format: (value: number) => string,
): CloudFigure {
  switch (reading.state) {
    case "value":
      return { id, label, value: format(reading.value), measured: true };
    case "no-data":
      return { id, label, value: NO_DATA, measured: false };
    case "denied":
      return { id, label, value: DENIED, measured: false };
    case "unavailable":
      return { id, label, value: UNAVAILABLE, measured: false };
  }
}

function errorShare(readings: RunServiceReadings): CloudFigure {
  const { requests, serverErrors } = readings;
  const label = "5xx responses";
  if (requests.state === "value" && serverErrors.state === "value") {
    const share =
      requests.value > 0
        ? ` (${((serverErrors.value / requests.value) * 100).toFixed(2)}%)`
        : "";
    return {
      id: "errors",
      label,
      value: `${count(serverErrors.value)} of ${count(requests.value)}${share}`,
      measured: true,
    };
  }
  return figure("errors", label, serverErrors, count);
}

function instances(readings: RunServiceReadings): CloudFigure {
  const { instancesActive: active, instancesIdle: idle } = readings;
  const label = "Instances, peak";
  if (active.state === "value" || idle.state === "value") {
    const part = (reading: Reading, name: string) =>
      reading.state === "value"
        ? `${count(reading.value)} ${name}`
        : `${name} ${reading.state === "no-data" ? "no data" : "unavailable"}`;
    return {
      id: "instances",
      label,
      value: `${part(active, "active")}, ${part(idle, "idle")}`,
      measured: true,
    };
  }
  return figure("instances", label, active, count);
}

/** The reading states behind a card, to say in one word whether anything was measured. */
function cardStatus(figures: CloudFigure[], windowMinutes: number) {
  if (figures.some((item) => item.measured))
    return { status: "Reporting", tone: "info" as const };
  if (figures.every((item) => item.value === NO_DATA))
    return {
      status: `No data in the last ${windowMinutes} minutes`,
      tone: "info" as const,
    };
  if (figures.every((item) => item.value === DENIED))
    return { status: DENIED, tone: "unknown" as const };
  return { status: UNAVAILABLE, tone: "unknown" as const };
}

function serviceCard(
  readings: RunServiceReadings,
  windowMinutes: number,
): CloudCard {
  const figures = [
    figure("requests", "Requests", readings.requests, count),
    errorShare(readings),
    figure(
      "latency",
      "Latency, 95th percentile",
      readings.latencyP95Ms,
      milliseconds,
    ),
    figure("cpu", "CPU, 95th percentile", readings.cpuP95, percent),
    figure("memory", "Memory, 95th percentile", readings.memoryP95, percent),
    instances(readings),
  ];
  return {
    id: `run-${readings.service}`,
    name: readings.service,
    ...cardStatus(figures, windowMinutes),
    detail: `Cloud Run, from run.googleapis.com metrics. "No data" means Monitoring returned no point for the window; a service that scaled to zero has none, and it is not shown as zero. CPU and memory are the share of the container's allocation, 95th percentile over instances. 5xx is a count of responses in the 5xx class; no 5xx is shown as 0 only when other requests were counted.`,
    figures,
  };
}

function sqlCard(readings: SqlReadings, windowMinutes: number): CloudCard {
  const figures = [
    figure("cpu", "CPU, mean", readings.cpuMean, percent),
    figure("memory", "Memory, mean", readings.memoryMean, percent),
    figure("disk", "Disk, mean", readings.diskMean, percent),
    figure("connections", "Connections, peak", readings.connectionsPeak, count),
  ];
  return {
    id: "sql-agentwatch-db",
    name: "agentwatch-db",
    ...cardStatus(figures, windowMinutes),
    detail:
      "Cloud SQL (PostgreSQL), from cloudsql.googleapis.com metrics. CPU, memory and disk are the share of what the instance has, as a mean over the window; connections are the peak PostgreSQL backend count, summed over databases. 'No data' is not zero.",
    figures,
  };
}

function notRead(
  state: CloudView["state"],
  badge: string,
  status: string,
  detail: string,
  answer: string,
  tone: CloudTone,
): CloudView {
  return {
    state,
    badge: { label: badge, tone },
    answer,
    basis: null,
    cards: GOOGLE_CLOUD_CARDS.map((card) => ({
      ...card,
      tone,
      status,
      detail,
      figures: [],
    })),
  };
}

function asOfLabel(iso: string): string {
  return `${iso.slice(0, 16).replace("T", " ")} UTC`;
}

export function cloudView(snapshot: CloudSnapshot): CloudView {
  switch (snapshot.state) {
    case "not-on-google-cloud":
      return notRead(
        "not-on-google-cloud",
        "Not connected",
        "Not connected: not running on Google Cloud",
        "The web server did not start on Cloud Run (no K_SERVICE), so there is no metadata server to take an access token from and Cloud Monitoring is not read. Nothing is shown as healthy or as zero.",
        "Google Cloud metrics are not connected: the web server is not running on Google Cloud.",
        "unknown",
      );
    case "permission-denied":
      return notRead(
        "permission-denied",
        "Permission denied",
        DENIED,
        `Cloud Monitoring refused every read of project ${snapshot.projectId} (HTTP 403). The web service account needs ${VIEWER_ROLE} on the project, and the Cloud Monitoring API must be enabled.`,
        `Google Cloud metrics could not be read: Cloud Monitoring answered 403. The web service account needs ${VIEWER_ROLE}.`,
        "unknown",
      );
    case "unavailable":
      return notRead(
        "unavailable",
        "Unavailable",
        UNAVAILABLE,
        `Google Cloud metrics could not be read: ${snapshot.reason}. That is not the same as no data or zero.`,
        `Google Cloud metrics could not be read: ${snapshot.reason}.`,
        "unknown",
      );
    case "connected": {
      const cards = [
        ...snapshot.services.map((readings) =>
          serviceCard(readings, snapshot.windowMinutes),
        ),
        sqlCard(snapshot.sql, snapshot.windowMinutes),
      ];
      const reporting = cards.filter((card) => card.status === "Reporting");
      return {
        state: "connected",
        badge: { label: "Connected", tone: "info" },
        answer: `Google Cloud metrics for the last ${snapshot.windowMinutes} minutes: ${reporting.length} of ${cards.length} resources reported data.`,
        basis: `Last ${snapshot.windowMinutes} minutes to ${asOfLabel(snapshot.asOf)}, one ${snapshot.alignmentSeconds / 60}-minute alignment period, project ${snapshot.projectId}. Figures are shown, not judged: no limit is set.`,
        cards,
      };
    }
  }
}
