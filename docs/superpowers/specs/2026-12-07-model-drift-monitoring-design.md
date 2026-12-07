# Model input-drift and decay monitoring (design)

Date: 2026-12-07. Status: approved by the owner on 2026-12-07, including the proposed thresholds and the synthetic-traffic demo. Second of three tasks; see
[the deploy design's sequencing](2026-12-07-automated-model-deploy-design.md#sequencing).
**Built on `feature/model-drift-monitoring` (not merged):** sections 1 to 4 and 6, plus the
retraining trigger (task 3), which was added to this change; see
[ADR 0029](../../adr/0029-model-drift-monitoring.md). **Scope changed:** the decay check (section 5)
and the demo (section 7) were handed to a teammate as separate PRs and are not built or verified here,
and the reference backfill described in section 1 was not built. Nothing here has run on GitHub or GCP.

## Intent

The course's deployment submission (section 5) asks that the deployed model be monitored for decay
and data shift, with predefined thresholds and a notification. The two-lane deploy puts a model on
Cloud Run; nothing yet says whether the data it now scores still looks like the data it was trained
on. This task measures that, reports it to Cloud Monitoring and Slack, and produces a verdict that
task 3 can act on.

## Goals

1. A scheduled check of live input distributions against the serving model's own training
   distribution, with a per-feature statistic, a verdict and a Slack message.
2. The measurements as Cloud Monitoring custom metrics, so a dashboard or alert policy can use them.
3. A scheduled decay check: the serving model re-scored on newer labelled recorded evidence, against
   its registered test macro F1.
4. Thresholds declared in a committed file before any live evaluation, and never tuned afterwards.
5. A verdict file per run, kept as a workflow artifact, in a versioned shape task 3 can read:
`drift-verdict-v1` holds lane, model package and version, reference version, threshold file version,
window, live steps and runs, the verdict, and per feature its PSI and verdict.

## Non-goals and anti-goals

- No F1, precision or recall on live traffic. Live runs carry no ground-truth labels; such figures
  would be fabricated telemetry (AGENTS.md). The decay check says "re-score" and names its data.
- No promotion and no deploy. The monitor itself only reports. Amended 2026-12-07: a retraining trigger (task 3) was added to this change: a `breach` on the production lane (the candidate lane only with the manual `retrain_on_candidate` input, because it sees demo traffic) dispatches the Model pipeline workflow on `main`, at most once per 24 hours. The pipeline's gates and the deploy workflow still decide whether any model is promoted or deployed.
- A verdict is never invented. Too little live data gives `insufficient_data`, a missing reference
  gives `no_reference`; neither is "no drift".
- A missing feature reading is its own category, never counted as zero.
- No new model or feature definition, and no change to what the worker serves.

## Constraints

- Thresholds are declared before evaluation, kept in `drift-v1.toml`, and changed only by a new
  version file (the repository's contract convention).
- The package registry is immutable per version: a version already pushed cannot gain a file, so
  the reference is its own package, not a file inside the model's.
- The worker is serverless and scales to zero; nothing long-lived runs inside it.
- The monitor reads the worker only through its API, with the platform service token already used
  by the deploy check. The database is not opened from GitHub.
- Cloud writes use the existing workload-identity pool (`main` only). New IAM is granted by the
  owner, as for the deploy account.

## Approaches

- **A. Scheduled GitHub workflow plus a platform-only drift endpoint on the worker. Chosen.** The
  worker measures; a script in the repository decides; the workflow reports. It reuses the deploy
  workflow's identity, token and Slack, and `workflow_dispatch` works with the built-in token, so
  task 3 needs no new credential.
- B. Cloud Run Job and Cloud Scheduler. Reads Cloud SQL directly and is GCP-native, but it needs a
  GitHub token in Secret Manager to start retraining, new IAM and another image. Same result,
  more setup.
- C. Evidently or TFDV on exported data. The live database is not reachable from GitHub, so it
  needs an export step; rejected.

## Design

### 1. Reference statistics (a separate package)

`agentwatch_model/reference_stats.py` builds `reference-stats.json` from the train split's rows, for
the pair's own inputs: per numeric input the decile bin edges, the share of train rows per bin and
the share of missing readings (its own category); per boolean or categorical input the share per
category and missing. It records the feature version, the row count, the model's identity and the
split SHA-256. It is pushed to a third generic package, `attribution-reference`, under the same
`m-<12 hex>` version as the model it describes. Because it is a separate package, any existing
version can be given one (a `workflow_dispatch` input of the monitor workflow builds and pushes it
for a named version from the DVC dataset and the version's `registration.json`), the model
package and its identity are untouched, and the worker image and the deploy driver do not change.
`model.yaml` pushes the reference with each new model.

### 2. Drift endpoint (worker, counting only)

`POST /v1/live/drift` (platform only, like `/attribution/model`). The caller sends the feature
version, the window and, per feature, the bin edges (and categories) from the reference. The worker
counts the serving model's live feature rows from closed runs in the window into those bins, plus a
missing bin, and returns counts, the row count, the number of runs they came from and the serving
model identity. It does no PSI, applies no thresholds and holds no reference. A feature version that
differs from the one served returns 409, so a reference is never compared with another model's rows.
Rows come from `live_feature_rows(lock=False)` for at most `max_runs` closed runs, newest first
(never a locked read, so ingest is not delayed), and the response says when the cap cut the window.
The response is added to `api/openapi/live.json`.

### 3. Decision (repository script)

`deploy/model-monitor/decide.py`, pure and unit-tested like `deploy/model-deploy/decide.py`,
computes each feature's PSI from the reference shares and the live counts, then applies
`drift-v1.toml` and returns `ok`, `warn`, `breach`, `insufficient_data` or `no_reference`, with the
features behind it.

`drift-v1.toml` (proposed values, declared here before any live evaluation):

| Setting | Value |
|---|---|
| per-feature PSI warn / breach | 0.10 / 0.25 |
| minimum live steps for a verdict | 500 |
| minimum distinct runs behind them | 10 (steps of one run are correlated) |
| most runs read per check | 200, newest first |
| window | 24 hours, every 6 hours |
| model verdict `breach` | 3 or more features breach |
| model verdict `warn` | any feature warns or breaches, fewer than 3 breach |
| zero-share floor in PSI | 0.0001 |

Amended: `drift-v2.toml` adds `unscored_features` (`workload_iterations`, `tests_per_step`,
`worker_capacity`, the inputs the worker has no live producer for) and changes no number above;
`drift-v1.toml` was never evaluated live. Features that merely read missing live stay scored.

PSI uses the reference's bins plus a missing bin; the floor keeps PSI finite.

### 4. Workflow `monitor-model.yaml`

Schedule every 6 hours and `workflow_dispatch` (main only). It authenticates as a new monitor
service account, reads the worker URL and service token for the lane, calls the endpoint, runs the
decision, writes `drift-verdict.json` as an artifact, writes custom metrics
(`custom.googleapis.com/agentwatch/drift/{psi_max,breached_features,rows}` with `lane` and
`model_version` labels) through the Cloud Monitoring API, and alerts Slack when the verdict changes (read from the last successful run's artifact; the first
run has no previous verdict and alerts only on `warn` or `breach`) and once a day while a `warn` or
`breach` persists. `insufficient_data` and `no_reference` are quiet job summaries, not alerts. The candidate lane is
monitored always; the production lane when a champion is serving.

### 5. Decay check (same workflow, weekly job)

Re-scores the serving model's package on labelled recorded evidence that is not in its training
split and whose experiments were recorded after the training release's date, using the existing
held-out scoring code, and compares macro F1 with the registered test macro F1. Proposed declared
thresholds: a drop of more than 0.05 is `breach`; fewer than 1,000 labelled steps from at least 3
experiments gives `no_new_evidence`. The data comes from the public DVC remote (no login, as the
model pipeline already does); the registry read uses the monitor service account. Until newer
labelled evidence is recorded the check reports `no_new_evidence`, and that is its honest state. The verdict file says "re-score on recorded evidence", never "live".

### 6. Service status

Cloud Monitoring alert policies for the two worker services (5xx rate, p95 latency) and an uptime
check on `/healthz`, documented as owner-run `gcloud` commands in the runbook. The dashboard is NOT built (open)
(these are configuration, not code).

### 7. Demo

A script, in tests and demo only and labelled synthetic, posts at least the minimum of runs, first
with training-like values and then with shifted ones, to the candidate worker so the verdict can be
shown going from `ok` to `breach`. It refuses the production service, and its runs are marked
synthetic in their registration so they are never mistaken for recorded evidence.

## Testing

Unit tests with no network: reference-stat building (deciles, missing as its own bin, ties), PSI
(identical is 0, floor keeps it finite, shifted is large), the decision table at each boundary,
the endpoint against an isolated-schema database (rows binned, window respected, `no_reference`,
platform-only, no lock), `actionlint` on the workflow, and a test that pins the thresholds file to
the values in this document.

## Not verified until it runs

The workflow on a schedule and its identity; the Cloud Monitoring writes and the alert policies;
the drift endpoint against real Cloud SQL data; a real `breach`. The candidate worker has its own
empty database and nothing sends it real traffic, so real checks report `insufficient_data` until
traffic exists; only the synthetic demo can show a breach. The production lane has no champion yet.

## Left to the builder

Bin counts for categorical features, the exact metric descriptor shapes and the workflow's step
names.
