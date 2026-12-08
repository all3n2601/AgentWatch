import "server-only";
import type { ServerLoad } from "./admin-analysis-schema";
import { loadServerLoad } from "./admin-data-server";
import type { Loaded } from "./admin-data";
import { stackView, type StackView } from "./admin-stack-health";
import { readCloudMonitoring } from "./gcp-monitoring";
import { probeWorker } from "./stack-probe";
import { apiUrl } from "./worker-fetch-core";

/**
 * The "Our stack" page's data: the readiness probe of the ingestion worker and the server-load
 * read and the Google Cloud Monitoring read, started together so the slowest of them, not their
 * sum, sets the wait. The probe is bounded by `PROBE_TIMEOUT_MS`, each Monitoring request by
 * `REQUEST_TIMEOUT_MS`. The load is returned too, so the page reads it once.
 */
export async function loadStackHealth(): Promise<{
  view: StackView;
  load: Loaded<ServerLoad>;
}> {
  const base = apiUrl();
  const [readiness, load, cloud] = await Promise.all([
    probeWorker(base),
    loadServerLoad(),
    readCloudMonitoring(),
  ]);
  return {
    view: stackView({
      readiness,
      load,
      cloud,
      asOf: new Date().toISOString(),
    }),
    load,
  };
}
