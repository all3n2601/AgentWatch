# Model input-drift and decay monitoring (design)

Date: 2026-12-07. Status: draft for the owner's approval. Second of three tasks; see
[the deploy design's sequencing](2026-12-07-automated-model-deploy-design.md#sequencing). Task 3
(the retraining trigger) consumes what this task produces and is not built here.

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
5. A verdict file per run, kept as a workflow artifact, in a shape task 3 can read.

## Non-goals and anti-goals

- No F1, precision or recall on live traffic. Live runs carry no ground-truth labels; such figures
  would be fabricated telemetry (AGENTS.md). The decay check says "re-score" and names its data.
- No retraining, no promotion and no deploy. A breach reports; task 3 decides what a breach starts.
- A verdict is never invented. Too little live data gives `insufficient_data`, a missing reference
  gives `no_reference`; neither is "no drift".
- A missing feature reading is its own category, never counted as zero.
- No new model or feature definition, and no change to what the worker serves.

## Constraints

- Thresholds are declared before evaluation, kept in `drift-v1.toml`, and changed only by a new
  version file (the repository's contract convention).
- The package registry is immutable per version: a version already pushed cannot gain a file, so
  the reference exists only for versions pushed after this lands (or an upload that includes it).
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

### 1. Reference statistics (training side)

`agentwatch_model/reference_stats.py` builds `reference-stats.json` from the train split's rows, for
the pair's own inputs, and the pipeline writes it beside the classifier. For each numeric input:
decile bin edges, the share of train rows per bin, and the share of missing readings (its own
category). For each boolean or categorical input: the share per category and missing. It records
the feature version, the row count and the split SHA-256. `register_model.CANDIDATE_FILES` gains
the file; `ci_report` already copies a listed file only when present, so older packages stay valid.
The file does not enter the model identity hash (the identity is of the model, not its monitor).

### 2. Drift endpoint (worker, measurement only)

`GET /v1/live/drift?window_hours=N` (platform only, like `/attribution/model`). The worker bins the
serving model's live feature rows from closed runs inside the window with the reference's edges and
returns per feature: live counts per bin, the live row count, and the PSI against the reference,
plus the model identity and reference identity. It returns `no_reference` when the served package
has no reference file and a row count the caller can compare with the minimum. It applies no
thresholds. Feature rows come from `live_feature_rows(lock=False)`, never a locked read, so
ingest is not delayed. The response is added to `api/openapi/live.json`.

### 3. Decision (repository script)

`deploy/model-monitor/decide.py`, pure and unit-tested like `deploy/model-deploy/decide.py`, reads
the endpoint's response and `drift-v1.toml` and returns `ok`, `warn`, `breach`, `insufficient_data`
or `no_reference`, with the features behind it.

`drift-v1.toml` (proposed values, declared here before any live evaluation):

| Setting | Value |
|---|---|
| per-feature PSI warn / breach | 0.10 / 0.25 |
| minimum live rows for a verdict | 500 |
| window | 24 hours, every 6 hours |
| model verdict `breach` | 3 or more features breach |
| model verdict `warn` | any feature warns or breaches, fewer than 3 breach |

PSI uses the reference's bins plus a missing bin; a bin with zero share gets a fixed small floor so
PSI stays finite (the floor is part of the file).

### 4. Workflow `monitor-model.yaml`

Schedule every 6 hours and `workflow_dispatch` (main only). It authenticates as a new monitor
service account, reads the worker URL and service token for the lane, calls the endpoint, runs the
decision, writes `drift-verdict.json` as an artifact, writes custom metrics
(`custom.googleapis.com/agentwatch/drift/{psi_max,breached_features,rows}` with `lane` and
`model_version` labels) through the Cloud Monitoring API, and alerts Slack on `warn`, `breach` and a
change back to `ok`. `insufficient_data` is a quiet job summary, not an alert. The candidate lane is
monitored always; the production lane when a champion is serving.

### 5. Decay check (same workflow, weekly job)

Re-scores the serving model's package on the newest labelled recorded evidence that is not in its
training split and was recorded after the training release, using the existing held-out scoring
code, and compares macro F1 with the registered test macro F1. Proposed declared threshold: a drop
of more than 0.05 is `breach`. Fewer than the declared minimum of labelled steps gives
`no_new_evidence`. The verdict file says "re-score on recorded evidence", never "live".

### 6. Service status

Cloud Monitoring alert policies for the two worker services (5xx rate, p95 latency) and an uptime
check on `/healthz`, documented as owner-run `gcloud` commands in the runbook with the dashboard
(these are configuration, not code).

### 7. Demo

A script, in tests and demo only and labelled synthetic, posts a bounded set of runs with shifted
feature values to a local or candidate worker so the verdict can be shown going from `ok` to
`breach`. It never targets production.

## Testing

Unit tests with no network: reference-stat building (deciles, missing as its own bin, ties), PSI
(identical is 0, floor keeps it finite, shifted is large), the decision table at each boundary,
the endpoint against an isolated-schema database (rows binned, window respected, `no_reference`,
platform-only, no lock), `actionlint` on the workflow, and a test that pins the thresholds file to
the values in this document.

## Not verified until it runs

The workflow on a schedule and its identity; the Cloud Monitoring writes and the alert policies;
the drift endpoint against real Cloud SQL data; a real `breach`. The production lane has no champion
yet, so only the candidate lane can be observed.

## Left to the builder

Bin counts for categorical features, the exact metric descriptor shapes, the workflow's step names,
and where the weekly job reads its labelled evidence from (the DVC store the repository already
pulls).
