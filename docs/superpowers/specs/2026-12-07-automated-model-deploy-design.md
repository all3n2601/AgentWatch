# Automated model deploy to Cloud Run: two lanes (design)

Date: 2026-12-07. Status: approved by the owner on 2026-12-07, including both open proposals. First of three tasks; see "Sequencing".

## Intent

The course's deployment submission asks for a deployment that is automated, connected to the
repository, logged, and verified. Today the model reaches Artifact Registry automatically
(`.github/workflows/model.yaml`) but reaching Cloud Run is manual: someone runs
`gcloud builds submit` and `gcloud run deploy` from the
[runbook](../../cloud-run-deployment.md) (#148). This task makes that last hop automatic when a
new model version is pushed, without weakening the rule that a model replaces the serving one
only when it has earned it.

## Facts this design rests on

- `model.yaml` pushes every evaluated model to the `attribution-candidate` package and only an
  eligible model to `attribution-champion`, as version `m-<12 hex of the identity hash>`;
  versions are immutable ([model CI](../../model-ci.md)).
- **The `attribution-champion` package does not exist.** No model has been eligible. The
  registry holds two candidates (`m-008af1ca3879`, `m-197ffd968d86`).
- The worker reads model folders at start-up and labels predictions from `calibration.json`
  (`blocks_promotion`); it serves a not-promoted pair only with
  `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1`, labelled not promoted
  ([attribution serving](../../attribution-serving.md)).
- `deploy/cloudbuild/worker.yaml` builds the worker image from a registry version, checks the
  model files against their report and the calibration against a pinned SHA-256
  (`_CALIBRATION_SHA256`), and refuses a calibration that does not record
  `blocks_promotion: true`.
- The model-CI service account has only `artifactregistry.writer`, and the workload-identity
  provider admits only runs on `refs/heads/main`.
- A production web build ignores `AGENTWATCH_SERVICE_TOKEN`; the worker requires a real bearer
  on every route except sign-in.

## Goals

1. A new model version in the registry is built into a worker image and deployed to Cloud Run
   with no manual step.
2. Two lanes:
   - **Production** (`agentwatch-worker`): only a version in `attribution-champion`.
   - **Candidate** (`agentwatch-worker-candidate`): every new `attribution-candidate`
     version, served and labelled **not promoted**.
3. A deploy is verified before production traffic moves, and a failed check leaves the previous
   revision serving.
4. Anyone can roll production back to an earlier version with one workflow run.
5. Each deploy is recorded: which package and version, which run, the outcome, and a Slack
   message through the existing webhook.
6. A reader can replicate the setup from the runbook, including the one-time IAM steps.

## Non-goals

- No change to eligibility rules, gates or thresholds, and no automatic promotion.
- Monitoring, drift detection and retraining (tasks 2 and 3).
- GKE, Helm, GPU serving, or a production-grade setup. The web app is not redeployed here.
- Fixing the missing champion pointer in the registry ("Open" in model-ci.md); this task uses
  "newest version in the package" as the pointer and records that choice.

## Anti-goals

- A deploy that moves production traffic to a model that was not checked.
- Presenting the candidate lane as the promoted model, or letting its output reach the
  production database or the web app.
- A workflow that reports success when the build, the check or the traffic shift failed.
- Passing the check by loosening what it checks.

## Constraints

- AGENTS.md: a serving model is not replaced solely because training succeeded; promotion needs
  declared gates, held-out evidence and a rollback path. Because no champion exists, **the
  production lane cannot run end to end today.** Its logic is covered by unit tests and a
  dry-run, labelled synthetic; the checklist must say it is unverified against a real champion.
  The candidate lane is the part demonstrated live.
- Secrets stay out of the repository: the smoke-test credential is a GitHub secret.
  New configuration is documented with placeholders.
- Deploy needs more GCP permissions than model CI. It uses its own service account with least
  privilege, on the same workload-identity pool and the same `main`-only condition. The IAM
  steps are written as commands the owner runs; the agent does not change IAM unasked.
- The candidate lane needs its own database so candidate predictions never mix with production
  rows. It uses a separate database on the existing Cloud SQL instance (no new instance cost).
- Bound every external call with a timeout; the deploy workflow is idempotent (deploying the
  version already serving is a no-op).

## Approaches considered

1. **GitHub Actions with Cloud Build and Cloud Run, two lanes (chosen).** A new workflow reacts
   to the model pipeline finishing on `main`, and can be run by hand. It reuses the existing
   workload identity and `worker.yaml`. The connection to the repository is visible and easy to
   show on video. Cost: one more service account and one more Cloud Run service.
2. **One service, a manual channel input.** Less to build, but nothing deploys automatically
   until a champion exists, so the automation cannot be shown. Rejected.
3. **GCP-native trigger** (Artifact Registry events to Pub/Sub to a Cloud Build trigger).
   Needs more infrastructure and hides the repository connection from a reader. Rejected for
   now.
4. **Make a model eligible first.** Needs recalibration on evidence that counts; it cannot be
   done by tuning to pass. Out of scope.

## Design

**Workflow.** `.github/workflows/deploy-model.yaml`.

- Triggers: `workflow_run` of "Model pipeline" completed successfully on `main`, and
  `workflow_dispatch` with inputs `lane` (`candidate` or `production`), `version` (a registry
  version, default newest) and `dry_run`.
- Job per lane. Each: authenticate with the deploy service account; resolve the version
  (newest in the lane's package, or the input); read the version currently serving from the
  service's revision labels and stop when they match; run `worker.yaml` with that version;
  deploy a new revision without traffic; verify; shift traffic; record.
- The production job refuses a version that is not in `attribution-champion`. If the package
  does not exist it reports "no champion" and does nothing (today's state).

**Build checks.** `verify_model.py` gains a required mode argument. Candidate lane: the
calibration must record `blocks_promotion: true`, as now. Production lane: the version's
`registration.json` and its calibration must both record `blocks_promotion: false`. A mismatch
fails the build.

**Verification.** Deploy a revision with no traffic and a tag, then call its tagged URL:
the model status route must report the expected identity (the registry version) and state
(`ready_not_promoted` for the candidate lane, `ready_promoted` for production). Production
traffic moves only after this passes. After the shift, the same check runs against the service
URL; on failure, traffic returns to the previous revision and the run fails.

**Candidate lane.** `agentwatch-worker-candidate` is the same image recipe with
`AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` and a `DATABASE_URL` secret for a separate database on
the existing instance. It is not wired to the web app.

**Record.** Revision labels carry package, version and workflow run. The job summary and a
Slack message (existing `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL` secret) report deployed, skipped
(already serving, or no champion), rolled back, or failed, with the run link. Logs stay in
Cloud Logging.

**Rollback.** `workflow_dispatch` with `lane=production` and an earlier champion `version`
deploys that version through the same checks.

## Calls made while reviewing this design

These are the author's calls, made after a reviewer read the draft; each can be reversed.

- **Rollback pins production.** A manual rollback sets a `pinned=true` revision label. Automatic
  runs skip a pinned service. A manual run without `version` (or with `unpin=true`) clears the
  pin. Without this, the next automatic run would redeploy "newest" and undo the rollback.
- **Calibration pin source.** The registry is immutable per version, so the hash is read from
  the registry version being built and cross-checked against that version's `registration.json`
  (`blocks_promotion`, and the calibration hash if it records one). This is a consistency
  check, not an independent pin; the doc and the runbook say so. The candidate lane also
  requires `blocks_promotion: true`.
- **Which runs deploy.** `workflow_run` only when the model pipeline's conclusion is `success`,
  `head_branch` is `main` and the event was `push` or `workflow_dispatch`. A run that pushed
  nothing resolves to the version already serving and does nothing.
- **Candidate database setup is the owner's one-time step**, in the runbook: create the
  database, its user and the `DATABASE_URL` secret. The deploy service account gets no
  Cloud SQL admin rights.
- **`dry_run`** stops before any GCP change: it resolves the version, runs the checks that need
  no deployment, and prints what it would do. The production lane's logic is tested with a
  stubbed `gcloud`; no fake champion goes into the registry.

## Decided by the owner (2026-12-07)

1. What happens to the existing `agentwatch-worker` (production) service, which serves a
   candidate with `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` and feeds the web app? Proposed: leave
   its current revision untouched until the first champion exists; the production lane then
   replaces it. The candidate lane creates the new `agentwatch-worker-candidate` service.
2. The verification step needs a bearer. The owner approved one dedicated check account per
   database. **Superseded while writing the plan:** the worker already accepts
   `AGENTWATCH_SERVICE_TOKEN` (at least 16 characters) as a `platform_service` principal, and
   `GET /v1/live/attribution/model` accepts any platform principal. So each service gets a
   service-token secret from Secret Manager and the workflow holds the same value as a GitHub
   secret. No account is added to either database, which removes the one cost the owner
   accepted. The identity CLI can only create platform administrators, so an account would have
   been the highest role, not the lowest.

## Left to the builder

- How the smoke test authenticates (a dedicated deploy-check user created through the worker's
  own identity command, its password in a GitHub secret, is the likely route) and which route
  and fields it asserts.
- Exact IAM roles for the deploy service account, and the setup script wording.
- Whether "newest version" is read by creation time or by the pipeline's artifact; either is
  acceptable if it is deterministic.
- Cloud Run sizing for the candidate service (match production's, scale to zero).
- Test layout for the workflow's shell logic (move the decision logic into a small script with
  unit tests rather than testing YAML).

## Docs and records

An ADR (`docs/adr/0028-...`) for the two-lane decision; the runbook gains the setup, the deploy
and the rollback steps; `docs/model-ci.md`'s rollback note links to the new path;
`docs/project-checklist.md` records what was verified and what was not (the production lane
against a real champion; the candidate lane against Cloud Run on the date it ran).

## Sequencing

1. This task: deploy automation (one PR).
2. Monitoring: Cloud Monitoring for service status and a scheduled drift check of live feature
   distributions against the training data, with thresholds declared before evaluation.
3. Retraining trigger: a threshold breach dispatches `model.yaml`; its gates decide eligibility;
   this workflow deploys what the gates admit; Slack is told at each step.

Each of 2 and 3 gets its own short design before building.
