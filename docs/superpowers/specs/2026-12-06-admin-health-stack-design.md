# Admin Health: enterprises and our own stack

Date: 2026-12-06. Status: first step built; Google Cloud metrics not built.

## Why

The platform owner wants the Health page to answer two questions: how the enterprises are doing,
and how our own stack running in Google Cloud is doing. The page only answered the first
(Customer health) plus report volume (Server load), which says it is "volume, not strain".

## Decision

One Health entry in the sidebar, two sections (links, not tabs, because they are two routes):

- **Enterprises** (`/admin/health`): the existing Customer health analysis, unchanged.
- **Our stack** (`/admin/load`): service checks, the Google Cloud metrics that are not connected,
  then the existing Server load views.

The owner chose "probes now, Google Cloud later" over reading Cloud Monitoring from the start,
because nothing in the repository reads Google Cloud today (`deploy/terraform` is empty) and the
page must not show telemetry that does not exist.

## What "Our stack" shows today

All measured by the web server when the page loads, bounded to 3 seconds each, in parallel:

| Check | Source | Meaning |
| --- | --- | --- |
| Ingestion API | `GET /readyz` of the worker | The process answers: a 200, or the worker's own 503 `{"detail": "Database unavailable"}` (shown as "Answering", with "reports itself not ready"). Any other status, such as a platform 404, or another body is "Answering with an error"; no answer is "Not answering". Elapsed time is measured on a monotonic clock from the web server, so it includes the network between them. |
| Database | `GET /readyz` of the worker (the same request) | The worker can reach PostgreSQL. The worker's 503 is "Not reachable"; if the API did not answer or answered something else, the database is "Unknown", never "Reachable". |

One request serves both rows. It first used `/healthz` for the API row, but Cloud Run reserves that
path and answers 404 from its front end for every service (found 2026-12-08), so the page would
always have shown a deployed worker as down. `/readyz` reaches the worker on Cloud Run. A 503 counts
as the database being down only with the worker's own body, since Cloud Run also answers 503 itself.
| Last report received | `totals.last_minute` of the server-load read | Shown, not judged: no limit has been declared for how long a quiet spell may last. |

A failed server-load read says "not known" and is never shown as "no report". The checks still
show when the load cannot be read.

## Not built, and what it needs

**Google Cloud metrics** (Cloud Run CPU, memory, request latency and 5xx rate; Cloud SQL CPU,
connections and disk) are listed as "Not connected yet", with no figures. Building them needs:

1. A read-only service account with Cloud Monitoring viewer access, and a place for the web or
   worker server to hold its credential (never the browser).
2. A server route that reads Cloud Monitoring and returns the series, with the metric names,
   windows and sampling alignment stated on the page.
3. Thresholds declared before they are used, and an ADR for the credential and the dependency.
4. Documentation of the configuration in `.env.example` with placeholders.

Also not built: probing the Go control plane (`/healthz`), which the web app has no address for.

## Tests

`tests/stack-probe.test.ts`, `tests/admin-stack-health.test.ts`, and in `e2e/admin-analysis.spec.ts`
the section links, the measured checks, the not-connected list and the database-unreachable state
(the scripted worker answers `/readyz`, and `POST /__control/database-down` makes
`/readyz` answer 503).
