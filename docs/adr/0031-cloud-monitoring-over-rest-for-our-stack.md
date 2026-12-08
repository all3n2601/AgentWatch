# 0031: Read Cloud Monitoring over REST with the metadata server's token for the Our stack page

Date: December 8, 2026. Status: proposed in the `feature/stack-cloud-monitoring` PR. Not verified
against real Cloud Monitoring: the IAM grant below and a deploy are still to be done.

The admin "Our stack" page listed "Cloud Run services" and "Cloud SQL database" as not connected,
because the web server read no Google Cloud metric. The owner wants real Google Cloud health
figures once the demo runs on Cloud Run ([ADR 0027](0027-cloud-run-demo-deployment.md)).

**Decision.**

- **REST and `fetch`, no client library.** `apps/web/lib/gcp-monitoring.ts` calls
  `projects.timeSeries.list` (`https://monitoring.googleapis.com/v3/projects/{project}/timeSeries`)
  with an access token from the Cloud Run metadata server
  (`http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token`,
  header `Metadata-Flavor: Google`). `@google-cloud/monitoring` would add a dependency tree
  (gRPC, auth libraries) to the web image for nine read calls, and the repository rule is to add a
  dependency only when the standard library cannot reasonably do the job. Each response is
  validated with zod at the boundary; every request has a 3 second timeout.
- **Only on Cloud Run.** A server without `K_SERVICE` (local development, Docker Compose, the e2e
  server) makes no request and the page says "Not connected: not running on Google Cloud". The
  project id is `AGENTWATCH_GCP_PROJECT` when set, otherwise the metadata server's
  `project/project-id`; nothing else is configured.
- **The web service account reads, nothing more.** The web service runs as `agentwatch-run`, which
  gets project-level `roles/monitoring.viewer` (read-only; it holds `monitoring.timeSeries.list`).
  `deploy/gcp/bootstrap.sh` grants it for new projects; the existing project needs the one command
  in [Cloud Run deployment](../cloud-run-deployment.md#google-cloud-metrics-on-the-our-stack-page).
  The worker services run as the same account and gain the same read-only access; they do not
  call Monitoring.
- **Figures, not verdicts.** Monitoring aggregates server-side over the last 15 minutes with one
  explicit 900 second alignment period, so each series has one point. The statistic is written on
  the page (95th percentile for Cloud Run latency, CPU and memory utilization, mean for Cloud SQL
  utilization, peak for instance and connection counts). No threshold is applied, because none has
  been chosen from measurement. "No data in the last 15 minutes" (a service that scaled to zero has
  none) is a state of its own, distinct from a measured zero, from permission denied (HTTP 403) and
  from unavailable (timeout, error, malformed body).

**Consequences.**

- Reading the token and the project id costs two metadata requests per page load, and the metrics
  nine requests, the metrics in parallel with the existing probe; no token is cached, so none is
  held in memory between requests, and none appears in a result or log.
- The merged-distribution 95th percentile (`ALIGN_DELTA` with `REDUCE_PERCENTILE_95`) and the
  filter functions (`one_of`, `ends_with`) are written from the API reference and have not been run
  against the real API. A wrong aggregation shows as "Unavailable" with an HTTP status, not as a
  figure.
- A 403 can also mean the Cloud Monitoring API is disabled; the page names the role first and the
  API second.
