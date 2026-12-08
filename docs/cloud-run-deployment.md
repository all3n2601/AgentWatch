# Cloud Run demo deployment

[![AgentWatch deployment video: from a fresh machine to a live inference check on Google Cloud Run](assets/deployment-video-thumbnail.png)](https://youtu.be/uJSz93bnL6Y)

**[Watch the deployment video on YouTube](https://youtu.be/uJSz93bnL6Y)** (about 9 minutes): set up
from an empty Ubuntu container, deploy the model to Google Cloud Run with the automated workflow,
verify it with a live inference call, and watch the drift monitor catch shifted data.

For the course submission (requirement map, replication from a fresh machine, inference check),
start at the [deployment submission guide](deployment-submission.md); this page is its runbook.
To create the whole environment in a **new** project, use the
[GCP project bootstrap](gcp-bootstrap.md) (`deploy/gcp/bootstrap.sh`; written, never run against a
fresh project); the sections below remain the reference for each piece.

The web app and the ingestion worker run on Google Cloud Run in project `agentwatch-512815`
(`us-central1`), with PostgreSQL on Cloud SQL. This is a **demo** deployment: one small database,
scale to zero, and the attribution model labelled **not promoted**. The decision is in
[ADR 0027](adr/0027-cloud-run-demo-deployment.md). Nothing here is a production setup: Helm, GKE,
the Go control plane, the agent runner and GPU model serving are not deployed.

| Piece | Where |
|---|---|
| Web app | Cloud Run service `agentwatch-web`, image `agentwatch-images/web`; built and deployed by hand on 2026-12-06 (revision `agentwatch-web-00003-t5t`), with an automatic deploy since added that has not yet run ([Automatic web deploys](#automatic-web-deploys)) |
| Worker | Cloud Run service `agentwatch-worker`, image `agentwatch-images/worker` (public URL, every route but sign-in needs a bearer) |
| Candidate worker | Cloud Run service `agentwatch-worker-candidate`, created by the automatic deploys below (live since 2026-12-07) |
| Database | Cloud SQL `agentwatch-db` (PostgreSQL 16, `db-f1-micro`, 10 GB HDD), database `agentwatch` |
| Images | Artifact Registry Docker repository `agentwatch-images` |
| Model | Until 2026-12-07, `attribution-candidate` version `m-008af1ca3879` baked into the worker image, served `ready_not_promoted`, calibration pinned to SHA-256 `4e6fe572…a3c8` (`blocks_promotion: true`); since then `agentwatch-worker` serves the `attribution-champion` version `m-a44672268ac2` (step-features-v5) built by the deploy workflow, and the candidate service serves `m-008af1ca3879` ([Automatic deploys](#automatic-deploys)) |
| Secrets | Secret Manager: `agentwatch-db-password`, `agentwatch-database-url` (the worker's `DATABASE_URL`) |
| Identity | Service account `agentwatch-run`, roles `cloudsql.client`, `secretmanager.secretAccessor` and, for the Our stack page's Google Cloud panel, `monitoring.viewer` (the last is to be granted, see [Google Cloud metrics](#google-cloud-metrics-on-the-our-stack-page)) |

## Build

Both builds run on Cloud Build, for linux/amd64, from a clean checkout. These are the by-hand
commands; the automatic deploys below run the same configs (the web build also tags the image with
`_GIT_SHA`, which stays `manual` for a build by hand):

```sh
P=agentwatch-512815
gcloud builds submit --project=$P --config deploy/cloudbuild/web.yaml \
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/$P/agentwatch-images/web .
gcloud builds submit --project=$P --config deploy/cloudbuild/worker.yaml \
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/$P/agentwatch-images/worker .
```

The web build has two steps. The first builds the Python SDK wheel and its `manifest.json` into
`dist/sdk` with `scripts/build_sdk_wheel.py` in the pinned `ghcr.io/astral-sh/uv` image (uv 0.9.30,
Python 3.13), and the Dockerfile then copies that folder to `/agentwatch/dist/sdk`, the web app's
default `AGENTWATCH_SDK_DIR`, so Settings > SDK and `GET /api/sdk/wheel` serve it. Cloud Build has
no `.git`, so the manifest records `built_from_commit: unknown` (the image's `_GIT_SHA` tag and the
revision's `git-sha` label name the commit), and `_SDK_SOURCE_DATE_EPOCH` (default `1767225600`,
2026-01-01T00:00:00Z, not the commit time) fixes the timestamps inside the wheel. A build that
cannot produce the wheel fails at the first step, and a Docker build without `dist/sdk` fails at
the `COPY`, so an image never ships a Settings page that says the SDK is "not built". A plain
`docker build -f deploy/docker/web.Dockerfile .` outside Cloud Build needs `make sdk-wheel` first.
`gcloud builds submit` skips what `.gitignore` lists when there is no `.gcloudignore`, so the
gitignored `dist/` is never uploaded and cannot go stale; the first step creates it.

The worker build downloads the model pair named by `_MODEL_VERSION` from the registry package
`_MODEL_PACKAGE` and checks it before building anything
(`deploy/cloudbuild/verify_model.py`). It refuses to build unless:

- `candidates/classifier.txt`, `regressor.txt` and `preprocessing.json` match the SHA-256 values the
  pair's own report records;
- `calibration/calibration.json` matches `_CALIBRATION_SHA256` and records the calibration version
  that `registration.json` names, and `registration.json`'s identity is the one `_MODEL_VERSION`
  derives from;
- the pair suits `_LANE`. The default, `_LANE=candidate` (what the commands below build), needs
  `calibration.json` to record `blocks_promotion: true`. `_LANE=production` (with
  `_MODEL_PACKAGE=attribution-champion`; only the automatic deploys below use it) needs
  `registration.json` to record `eligible: true` and `blocks_promotion: false`, and
  `calibration.json` `blocks_promotion: false`.

The worker labels predictions from `calibration.json`, so the candidate lane's check is what keeps
the demo from presenting the pair as promoted. To build
locally, put the pair under `./model/candidates` and `./model/calibration` (git-ignored) and run
`docker build -f deploy/docker/worker.Dockerfile .`.

## Deploy

```sh
P=agentwatch-512815; R=us-central1
gcloud run deploy agentwatch-worker --project=$P --region=$R \
  --image=$R-docker.pkg.dev/$P/agentwatch-images/worker:latest \
  --service-account=agentwatch-run@$P.iam.gserviceaccount.com \
  --add-cloudsql-instances=${P}:${R}:agentwatch-db \
  --set-secrets=DATABASE_URL=agentwatch-database-url:latest \
  --set-env-vars=AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1 \
  --cpu=1 --memory=1Gi --cpu-boost --min-instances=0 --max-instances=2 --allow-unauthenticated
gcloud run deploy agentwatch-web --project=$P --region=$R \
  --image=$R-docker.pkg.dev/$P/agentwatch-images/web:latest \
  --service-account=agentwatch-run@$P.iam.gserviceaccount.com \
  --set-env-vars=AGENTWATCH_API_URL=<worker URL>,AGENTWATCH_WEB_PUBLIC_URL=<web URL> \
  --cpu=1 --memory=1Gi --cpu-boost --min-instances=0 --max-instances=2 --allow-unauthenticated
```

`--allow-unauthenticated` only opens Cloud Run's front door: the worker's default
`AGENTWATCH_AUTH_MODE=required` answers 401 without a bearer, and the web app's default
`AGENTWATCH_WEB_AUTH=required` sends every visitor to `/login`. Never set `AGENTWATCH_WEB_AUTH=off`
or `AGENTWATCH_AUTH_MODE=open` here. The worker migrates the schema at start-up; keep
`--max-instances` small so two instances do not start migrations together.

## First platform admin

A one-off Cloud Run job runs the worker's own command. Put the password in a secret, run the job,
then delete both (the password must be at least 12 characters):

```sh
printf '%s' '<password>' | gcloud secrets create agentwatch-admin-password --data-file=- --project=$P
gcloud run jobs create agentwatch-create-admin --project=$P --region=$R \
  --image=$R-docker.pkg.dev/$P/agentwatch-images/worker:latest \
  --service-account=agentwatch-run@$P.iam.gserviceaccount.com \
  --set-cloudsql-instances=${P}:${R}:agentwatch-db \
  --set-secrets=DATABASE_URL=agentwatch-database-url:latest,AGENTWATCH_ADMIN_PASSWORD=agentwatch-admin-password:latest \
  --command=python --args=-m,agentwatch_worker.identity_cli,create-admin,--email,<email> \
  --max-retries=0
gcloud run jobs execute agentwatch-create-admin --project=$P --region=$R --wait
gcloud run jobs delete agentwatch-create-admin --project=$P --region=$R
gcloud secrets delete agentwatch-admin-password --project=$P
```

There is no command to reset the last admin's password when no admin session is left; see the
[enterprise accounts runbook](enterprise-accounts.md).

## Automatic deploys

[`.github/workflows/deploy-model.yaml`](../.github/workflows/deploy-model.yaml) builds a model
version from the registry into a worker image, deploys it to Cloud Run, checks it and reports the
result. All decisions are in [`deploy/model-deploy/run.py`](../deploy/model-deploy/run.py)
(`decide.py` picks the version, `smoke.py` runs the check); the workflow only supplies identity,
secrets and reporting. The decision is in [ADR 0028](adr/0028-two-lane-model-deploy.md). The web
app has its own workflow, [Automatic web deploys](#automatic-web-deploys) below; the rest of this
section is the worker lanes.

**Status.** Both lanes and the manual `rebuild` are verified live (2026-12-07); the first paragraph below is the candidate lane, the later ones the production lane and the rebuilds. Run
[47784179033](https://github.com/all3n2601/AgentWatch/actions/runs/47784179033)
(`lane=candidate`, `dry_run=false`) built the image on Cloud Build, created
`agentwatch-worker-candidate`, passed the first check on attempt 5 and ended `deployed`: version
`m-008af1ca3879`, 100% of traffic, tag `v-008af1ca3879`, labels `deploy-run`, `model-package`,
`model-version` and `pinned=false`. The deploy step took 4 min 1 s (the job 4 min 33 s). Run
[47784999587](https://github.com/all3n2601/AgentWatch/actions/runs/47784999587) then ended
`skipped` ("already serving with the same pin") in 37 s with no build. Four earlier runs failed, each
deleted the service it created, and each exposed a real defect that is now fixed (details in the
[checklist](project-checklist.md#milestone-7-deployment-and-final-demonstration)): the staging
bucket (#151), the build identity (a grant), a corrupted candidate `DATABASE_URL` (a zsh slip;
the setup commands now use braces) and the 401 during a new service's access-policy delay (#152).
`agentwatch-web` and `agentwatch-worker` were never touched. The driver has 147 unit tests with a
stubbed `gcloud`, and `actionlint` is clean on the workflow. The one-time setup below was run on
2026-12-07 (steps 1 to 4).

**Production lane, live (2026-12-07).** When the candidate lane was verified the registry had no
`attribution-champion` package, so the production lane could only report "no champion". Later that
day the step-features-v5 pair from #146 (Benoy's evaluation record) was uploaded **by hand** as
`m-a44672268ac2` to both `attribution-candidate` and `attribution-champion`: all six file SHA-256
values matched his evaluation record, `verify_model.py --lane production` passed, and the worker
loader loads it as step-features-v5 with 57 inputs. A production dry run,
[47907389170](https://github.com/all3n2601/AgentWatch/actions/runs/47907389170), said "would deploy
`m-a44672268ac2`"; the real run,
[47909004663](https://github.com/all3n2601/AgentWatch/actions/runs/47909004663), succeeded: revision
`agentwatch-worker-00002-fem` at 100% of traffic with the `model-version` and `model-package` labels,
and the previous revision kept. The model reached the registry by hand, not by a Model pipeline
push, so the chain from pipeline to registry to deploy is still not shown end to end.

**Automatic run after the "Model pipeline" workflow: observed (2026-12-07/08).** Push-triggered
pipeline run [47940367418](https://github.com/all3n2601/AgentWatch/actions/runs/47940367418)
started Deploy model run
[47941078179](https://github.com/all3n2601/AgentWatch/actions/runs/47941078179) through
`workflow_run`, and pipeline run
[47948240221](https://github.com/all3n2601/AgentWatch/actions/runs/47948240221) (a push, the merge
of #160) started [47949210766](https://github.com/all3n2601/AgentWatch/actions/runs/47949210766).
Both runs skipped both lanes: production because the newest version `m-a44672268ac2` is already
serving, the candidate because it is pinned to `m-008af1ca3879`. Earlier `workflow_run` deploy runs
for pull-request and non-`main` pipeline runs were skipped by design (47930950898, 47935111731).
**Not observed:** an automatic run that deploys a new version (nothing new has been pushed), and an
automatic deploy after a pipeline run that a `GITHUB_TOKEN` created, which does not trigger
`workflow_run` ([Retraining](#retraining), fixed by #163, unverified on GitHub).

### What triggers it

- Automatically, both lanes, when a "Model pipeline" run finished successfully on `main` from a push
  or a manual run. A pull-request run, a run on another branch and a failed run never deploy (the
  deploy run starts and skips, as runs 47930950898 and 47935111731 did). A pipeline run that pushed
  nothing new resolves to the version already serving and does nothing (runs 47941078179 and
  47949210766). A pipeline run created with a `GITHUB_TOKEN` does not start it at all; see
  [Retraining](#retraining).
- By hand (**Actions > Deploy model > Run workflow**), one lane, from `main` only. Inputs: `lane`
  (`candidate` or `production`), `version` (a registry version name, `m-<12 hex>`; empty means the
  newest), `dry_run`, `unpin` and `rebuild`.
- By dispatch with `automatic=true` (one lane), which decides like an automatic run: it respects a
  rollback pin, never clears one, and is refused together with `version`, `unpin` or `rebuild`. The
  monitor's `retrain` job uses it ([Retraining](#retraining)). It builds the current tip of `main`.

### Redeploying after a code-only change

An automatic or manual run deploys only when the target model version is not already serving, and
the worker image is rebuilt only then, so a change to the worker's code (a new route, for example)
does not reach a service whose model version did not change. To rebuild and redeploy the version
that is serving with the current `main` code, run it by hand with `rebuild`:

```sh
gh workflow run deploy-model.yaml -f lane=candidate -f rebuild=true
```

`rebuild` is manual only and changes nothing else: it uses the same version and pin rule, a version
that is not serving deploys as usual, an unknown version and the candidate lane's skip of an
eligible model still apply, and `dry_run=true` reports "would rebuild" without building. The new
revision takes the version's tag, is checked at that tag before traffic moves, and traffic goes
back to the previous revision by name if the service check fails.

**Run live (2026-12-07).** Candidate rebuild
[47926478669](https://github.com/all3n2601/AgentWatch/actions/runs/47926478669) needed an explicit
`version=m-008af1ca3879`: the newest candidate version is the champion `m-a44672268ac2`, which the
candidate lane skips as eligible, so a run without `version` would not have rebuilt the model the
service serves. The service is now pinned to `m-008af1ca3879` (revision
`agentwatch-worker-candidate-00002-xiq`). Production rebuild
[47927476889](https://github.com/all3n2601/AgentWatch/actions/runs/47927476889) produced revision
`agentwatch-worker-00004-poj` at 100% of traffic. Both runs passed their checks. The candidate
rebuild was needed because its image predated the drift route: the monitor's candidate dry run
[47921856964](https://github.com/all3n2601/AgentWatch/actions/runs/47921856964) authenticated but got
HTTP 404 from the route, and the next candidate dry run after the rebuild did not
([Monitoring](#live-results-on-2026-12-07)). Not observed: a rebuild whose service check
fails and traffic going back to the previous revision.

### The two lanes

| | Production | Candidate |
|---|---|---|
| Cloud Run service | `agentwatch-worker` | `agentwatch-worker-candidate` |
| Registry package | `attribution-champion` | `attribution-candidate` |
| Served as | `ready_promoted` (the build refuses a pair that is not eligible) | `ready_not_promoted`, with `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` |
| Image | `agentwatch-images/worker` | `agentwatch-images/worker-candidate` |
| Database secret | `agentwatch-database-url` (the existing one) | `agentwatch-candidate-database-url`, a separate database on `agentwatch-db` |
| Service-token secret | `agentwatch-worker-service-token` | `agentwatch-candidate-worker-service-token` |
| Service created by the driver | never; it fails before building if the service does not exist | yes, when missing |
| Traffic | moves only after the tagged revision passes the check, to that revision by name (never "latest"); back to the previous revision if the check after the move fails | the first revision of a new service serves before its check (`gcloud` cannot hold traffic back for a new service), so a service created by a run is deleted again if anything fails before its check passes, including an unexpected error or a cancelled job; later revisions behave as production's. The first check of a created service retries (12 attempts, 15 s apart, up to about 3 minutes) because a new public service answers 401 to every request that carries a bearer header for roughly 80 seconds until its public-access policy takes effect (found by live runs on 2026-12-07: run 47779895705 failed its first check with Cloud Run's own 401, and a probe of a fresh hello service saw 401 from t+0 to t+71 s and 200 from t+81 s); a check of an existing service never retries |

"Newest" is the version with the latest creation time in the package. What a service is serving is
read from the labels of the revision that takes traffic: `model-package`, `model-version`,
`deploy-run` and `pinned`. An automatic run skips when the newest version is already serving or the
service is pinned. A manual run for a version that is not the newest **pins** the service, so the
next automatic run does not undo it; a manual run with no `version`, or with `unpin`, clears the pin.
The secret and service names are constants in `run.py`.

**An eligible model is left to the production lane.** The model pipeline pushes an eligible model to
*both* packages under the same version name, with `blocks_promotion: false`. The candidate lane
serves models as not promoted and its build refuses a pair that does not block promotion, so when the
newest candidate version's `registration.json` says `eligible` or `blocks_promotion: false` the
candidate lane skips it ("candidate m-... is eligible; the production lane deploys it", or, for a
version that is not eligible, that no lane deploys it) before building. A registration that is
malformed or contradicts itself (`eligible` that is not true or false, or `eligible` together with
`blocks_promotion: true`) fails instead of being skipped. **Limitation:** such a version is never
shown on the candidate service, which keeps serving its last blocking version until a newer
blocking candidate arrives.

The check calls `GET /v1/live/attribution/model` on the revision's tagged URL, then on the service
URL, with the service token as the bearer. It passes only when the response reports the lane's state
and the classifier hash, calibration version and `blocks_promotion` that the version's
`registration.json` records. The calibration hash that pins the build comes from the registry's file
metadata for the same version (when the registry records none, the downloaded file is hashed and the
job summary says the check is then self-consistency only), and `verify_model.py` cross-checks it
with `registration.json`. This is a consistency check, not an independent pin: whoever can write
the registry version can write both sides.

### Automatic web deploys

[`.github/workflows/deploy-web.yaml`](../.github/workflows/deploy-web.yaml) deploys the web app to
the existing `agentwatch-web` service the same way the model deploy treats a worker: a checked,
no-traffic revision first, traffic by revision name, a second check, and a rollback by name. The
decisions are in [`deploy/web-deploy/run.py`](../deploy/web-deploy/run.py) (the HTTP check is
`probe.py`), and the decision record is [ADR 0030](adr/0030-web-deploy-workflow.md). It reuses the
model deploy's identity (`agentwatch-model-deploy` through the workload identity pool, repository
variables `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_DEPLOY_SERVICE_ACCOUNT`, `GCP_PROJECT_ID` and
`GCP_LOCATION`) and needs no new role, secret or variable; the Slack step uses the same webhook
secret as the model deploy.

**Status: this workflow has NOT run on GitHub.** It is covered by 107 unit tests with a stubbed
`gcloud`, HTTP and clock, and `actionlint` is clean; nothing has been deployed by it, no GitHub run
exists, and the Cloud Build step has never been given the new `_GIT_SHA` substitution. The live
service `agentwatch-web` is still revision `agentwatch-web-00003-t5t` (built by hand on 2026-12-06),
so it lacks everything merged since, the admin console and the logo included. The first run, a
`dry_run` and then a real one, is the verification that is still owed.

**What triggers it.**

- Automatically, for a push to `main` that changes what goes into the web image: `apps/web/**`,
  `packages/ui/**`, `packages/sdk-typescript/**` (the two workspace packages
  `deploy/docker/web.Dockerfile` copies), `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `package.json`,
  `deploy/docker/web*`, `deploy/cloudbuild/web*`, `deploy/web-deploy/**` and the workflow file, and
  the inputs of the SDK wheel the image carries: `packages/sdk-python/**`,
  `scripts/build_sdk_wheel.py`, `pyproject.toml` and `uv.lock`. A test fails if a path the
  Dockerfile copies is missing from this list (`dist/sdk` is generated, so the wheel's inputs are
  checked instead). A push whose commit is
  already serving does nothing.
- By hand (**Actions > Deploy web > Run workflow**, from `main` only): `dry_run` decides and
  reports, builds and deploys nothing, and posts nothing to Slack; `force` rebuilds and redeploys
  the commit that is already serving.

**What it does.**

1. Reads `agentwatch-web` and the `git-sha` label of the revision taking traffic. The requested
   commit already serving (the first 12 characters match) is a `skipped` run unless `force` is set.
   The service must exist: the driver never creates it.
2. Builds the image with `deploy/cloudbuild/web.yaml` from the checked-out commit, staged in
   `gs://<project>_cloudbuild/source` (named explicitly, as the model deploy does), tagged with the
   12-character commit (`_GIT_SHA`), the build id and `latest`. The digest the build reports is
   recorded and the revision is deployed by digest.
3. Deploys a new revision of the existing service with `--no-traffic`, the tag `w-<12 hex>` and the
   labels `git-sha` and `deploy-run`. Only the image and labels change, so the service's
   environment variables, scaling and service account stay as they are. Its first run also turns
   the service from "follow the latest revision" into "named revisions": `--no-traffic` pins the
   previous revision, and from then on traffic only moves by name.
4. Checks the tagged URL before traffic moves, up to 6 attempts 10 s apart for a revision that is
   still starting. No credential and no worker call are needed:
   - `GET /login` answers 200 and the page contains `AgentWatch`;
   - `GET /` answers 200 and the page carries the `data-landing` marker: the landing page, which
     [`proxy.ts`](../apps/web/proxy.ts) serves at `/` to a visitor without a session;
   - `GET /runs` answers **307 to `/login`** (or `/login?next=...`, relative or on the same host; a
     redirect to another host or path fails). The web app's default `AGENTWATCH_WEB_AUTH=required`
     sends every unauthenticated visitor to a page behind sign-in there, so this is the guard
     check; the driver reads the live service's environment, and only a service that sets
     `AGENTWATCH_WEB_AUTH=off` (local development only, never set here) is expected to answer 200
     at `/` with the app and skips the `/runs` check, with a note in the result. Any other value
     is refused before the build, because the app throws at start-up on it. `agentwatch-web` sets
     only `AGENTWATCH_API_URL` and `AGENTWATCH_WEB_PUBLIC_URL`, so the landing page and the 307
     are what is expected.
   A failed check leaves traffic untouched and the run `failed`.
5. Shifts 100% of traffic with `--to-revisions=<new revision>=100` (never `latest`) and checks the
   service URL the same way. If that check fails, traffic goes back with
   `--to-revisions=<previous revision>=100`, the run ends `rolled_back`, and the job fails. If
   `update-traffic` reports an error, the driver reads the service back before deciding.
6. Writes `result.json`, `summary.md` and `slack.json` (uploaded as the `web-deploy-<run id>`
   artifact for 30 days, summary on the job page, Slack unless it was a dry run). The outputs name
   the commit, outcome, revision, digest and run URL; the check never records a response body, and
   text from `gcloud` is scrubbed of credential-shaped values.

**Dispatch it.**

```sh
gh workflow run deploy-web.yaml --ref main -f dry_run=true     # decide and report only
gh workflow run deploy-web.yaml --ref main                      # deploy the tip of main if it is not serving
gh workflow run deploy-web.yaml --ref main -f force=true        # redeploy the commit that is serving
gh run list --workflow deploy-web.yaml --limit 3
gh run view <run id> --log                                      # then download the artifact web-deploy-<run id>
```

**Roll back.** Two ways, neither of which has been run:

- Fast, no build: `gcloud run services update-traffic agentwatch-web --project=$P --region=$R
  --to-revisions=<previous revision>=100`. The previous revision's name is in the failed run's
  `result.json` (`previous_revision`) and in `gcloud run revisions list --service=agentwatch-web`;
  revisions are kept, and their images are pinned by digest. The next push to `main` that changes
  the web app deploys the new tip again, so revert the commit or fix forward as well.
- Rebuild an earlier commit: re-run that commit's earlier run of **Deploy web** (**Actions > the
  run > Re-run all jobs**). A re-run uses the original run's commit and workflow file, so it checks
  the old commit out, builds it and deploys it through the same checks. A commit that never
  triggered the workflow has no run to re-run.

**Limits and unverified assumptions.**

- Never run on GitHub or against `agentwatch-web`. Run the dry run first.
- The flags of `gcloud run deploy` (`--image`, `--no-traffic`, `--tag`, `--update-labels`), of
  `gcloud builds submit` and of `gcloud run services update-traffic` were checked against the
  `--help` of Google Cloud SDK 590.0.1 on 2026-12-07 and against stubs, not against a run. That the
  build's JSON report lists `results.images[].digest` is an assumption; if it does not, the
  revision is deployed by the commit tag and the result says the digest is not recorded. That the
  `git-sha` label appears on the revision (the check for "already serving" depends on it) is the
  same mechanism as the model deploy's labels, which is verified live, but not for this service.
- The live probe of 2026-12-07 (01:29 UTC on 2026-12-08) against the existing revision 00003
  confirmed `/login` answers 200 with the page text and `/` answered 307 with the relative
  `Location: /login` (before the landing page: `/` now serves it, and `/runs` is the 307 check). The new code's behaviour was read from `proxy.ts`, not probed; the first dry
  run does not probe a new revision, so the first real run is the first check of the new code.
- The check covers the sign-in page and the auth gate only. It does not sign in, call the worker or
  render a data page, so a broken worker connection or a page that fails after sign-in would pass
  it. Settings > Stack and the pages that read the worker still need a signed-in look.
- The service's own settings (the worker URL and its public URL) were set by hand and no
  repository file holds them, so changing one is an owner `gcloud run services update`, not this
  workflow.
- Each deploy leaves a `w-<12 hex>` tag on its revision; tags are never removed. Cloud Run caps the
  tags per service, so a long-lived service will need a cleanup step.
- The web image is large (about 1.9 GB, `next start` from the full workspace) and its Cloud Build
  time has not been measured by this workflow; the job's limit is 45 minutes and the build's 30.
- Two pushes close together queue (one running, the newest waiting); a commit in between is not
  deployed on its own. The deploy account's project-level `roles/run.admin` is as described for the
  model deploy; this workflow does not narrow or widen it.

### One-time setup (the owner runs these; run against the real project on 2026-12-07)

Replace the placeholders. It extends the [model CI setup](model-ci.md#one-time-gcp-setup-you-run-these-nothing-here-ran-against-a-real-project),
which already created the workload-identity pool `github` and its provider (their `main`-only
condition applies here too) and the repository variables `GCP_PROJECT_ID`, `GCP_LOCATION` and
`GCP_WORKLOAD_IDENTITY_PROVIDER`.

These commands are written for bash. Braces around a variable that is followed by a colon, as in
`${LOCATION}:agentwatch-db`, are required in zsh, which otherwise reads `:agentwatch-db` as a path
modifier and silently builds a wrong value (this corrupted the candidate secret on 2026-12-07).

```sh
PROJECT_ID=<your-project-id>
LOCATION=us-central1
GITHUB_REPO=all3n2601/AgentWatch
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')
DEPLOY_SA=agentwatch-model-deploy@$PROJECT_ID.iam.gserviceaccount.com
RUN_SA=agentwatch-run@$PROJECT_ID.iam.gserviceaccount.com

# 1. The deploy service account and its roles
gcloud iam service-accounts create agentwatch-model-deploy --project=$PROJECT_ID
for ROLE in roles/run.admin roles/cloudbuild.builds.editor roles/serviceusage.serviceUsageConsumer; do
  gcloud projects add-iam-policy-binding $PROJECT_ID --member="serviceAccount:$DEPLOY_SA" \
    --role=$ROLE --condition=None
done
gcloud iam service-accounts add-iam-policy-binding $RUN_SA --project=$PROJECT_ID \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/iam.serviceAccountUser
gcloud artifacts repositories add-iam-policy-binding agentwatch-models --location=$LOCATION \
  --project=$PROJECT_ID --member="serviceAccount:$DEPLOY_SA" --role=roles/artifactregistry.reader
gcloud artifacts repositories add-iam-policy-binding agentwatch-images --location=$LOCATION \
  --project=$PROJECT_ID --member="serviceAccount:$DEPLOY_SA" --role=roles/artifactregistry.writer
# The build source is staged in the Cloud Build bucket of the project, which this account must write to
gcloud storage buckets add-iam-policy-binding gs://${PROJECT_ID}_cloudbuild \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/storage.objectAdmin
gcloud storage buckets add-iam-policy-binding gs://${PROJECT_ID}_cloudbuild \
  --member="serviceAccount:$DEPLOY_SA" --role=roles/storage.legacyBucketReader

# 2. Let GitHub Actions runs of this repository on main act as it
gcloud iam service-accounts add-iam-policy-binding $DEPLOY_SA --project=$PROJECT_ID \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$GITHUB_REPO"
gcloud iam workload-identity-pools providers describe github --location=global \
  --workload-identity-pool=github --project=$PROJECT_ID --format='value(attributeCondition)'
gh variable set GCP_DEPLOY_SERVICE_ACCOUNT --body "$DEPLOY_SA"

# 3. The own database, user and DATABASE_URL secret of the candidate lane on the existing instance.
#    The new user creates the database itself, so it owns it and nobody needs the `postgres`
#    password. `gcloud sql connect` needs the Cloud SQL proxy binary; without it, allowlist this
#    machine for a minute and use psql directly (and always clear the list afterwards).
CANDIDATE_DB_PASSWORD=$(openssl rand -hex 24)
gcloud sql users create agentwatch_candidate --instance=agentwatch-db --project=$PROJECT_ID \
  --password="$CANDIDATE_DB_PASSWORD"
printf '%s' "postgresql://agentwatch_candidate:$CANDIDATE_DB_PASSWORD@/agentwatch_candidate?host=/cloudsql/${PROJECT_ID}:${LOCATION}:agentwatch-db" \
  | gcloud secrets create agentwatch-candidate-database-url --data-file=- --project=$PROJECT_ID
MY_IP=$(curl -s https://api.ipify.org)
INSTANCE_IP=$(gcloud sql instances describe agentwatch-db --project=$PROJECT_ID \
  --format='value(ipAddresses[0].ipAddress)')
gcloud sql instances patch agentwatch-db --project=$PROJECT_ID --authorized-networks="$MY_IP/32" --quiet
PGPASSWORD="$CANDIDATE_DB_PASSWORD" psql \
  "host=$INSTANCE_IP user=agentwatch_candidate dbname=postgres sslmode=require" <<'SQL'
CREATE DATABASE agentwatch_candidate;
SELECT d.datname, r.rolname AS owner FROM pg_database d JOIN pg_roles r ON r.oid = d.datdba
  WHERE d.datname IN ('agentwatch', 'agentwatch_candidate');
SQL
gcloud sql instances patch agentwatch-db --project=$PROJECT_ID --clear-authorized-networks --quiet
unset CANDIDATE_DB_PASSWORD

# 4. One service token per service: a Secret Manager secret the service mounts as
#    AGENTWATCH_SERVICE_TOKEN, and the same value as a GitHub secret for the check
PRODUCTION_TOKEN=$(openssl rand -hex 24)   # the worker requires at least 16 characters
printf '%s' "$PRODUCTION_TOKEN" | gcloud secrets create agentwatch-worker-service-token \
  --data-file=- --project=$PROJECT_ID
printf '%s' "$PRODUCTION_TOKEN" | gh secret set AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION
unset PRODUCTION_TOKEN
CANDIDATE_TOKEN=$(openssl rand -hex 24)
printf '%s' "$CANDIDATE_TOKEN" | gcloud secrets create agentwatch-candidate-worker-service-token \
  --data-file=- --project=$PROJECT_ID
printf '%s' "$CANDIDATE_TOKEN" | gh secret set AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE
unset CANDIDATE_TOKEN
```

Notes on the setup:

- The attribute condition printed in step 2 must name this repository and `refs/heads/main`. For a
  `workflow_run` run GitHub sets the job's ref to the default branch, so the condition should admit
  it; the `workflow_run` deploy runs 47941078179 and 47949210766 read the registry and the
  services (their skip reasons say so), so it did.
- **The candidate database must be owned by its user.** The worker migrates the empty database at
  start-up and creates tables in its `public` schema. A database made with `gcloud sql databases
  create` is owned by `postgres`, and on PostgreSQL 16 (this instance) an ordinary user has no
  `CREATE` on `public`, so the worker would fail its first start. Step 3 therefore has the new user
  create the database (a user made through the Cloud SQL API may create databases, and the creator
  owns it). Run on 2026-12-07: the query printed `agentwatch_candidate owner=agentwatch_candidate`.
  The existing `agentwatch` database is owned by the `cloudsqlsuperuser` role, so it was made some
  other way; the candidate setup does not copy it. The `DATABASE_URL` uses the same unix-socket form
  and user-per-database shape as the existing `agentwatch-database-url`. Not yet observed: the
  candidate worker starting against this database and running its migrations.
- `CANDIDATE_DB_PASSWORD` is generated into a shell variable and never echoed or written to a file,
  so it is not in your shell history (history records the variable name, not its value); it is
  briefly visible in the local process list while `gcloud sql users create` runs, and it then lives
  only in the Secret Manager secret.
- `agentwatch-run` holds `secretmanager.secretAccessor`; confirm it covers the three new secrets
  (the services' own account reads them, so the deploy service account is granted no Secret Manager
  role).
- `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL` is the existing secret ([model CI](model-ci.md#slack-alerts));
  without it the workflow runs and posts nothing.
- The first production deploy replaces the existing hand-deployed `agentwatch-worker` revision (a
  candidate pair served with `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1`); the production lane removes that
  variable. Until a champion exists nothing touches it.
- The workflow file must be on `main` before **Run workflow** appears.

Role choices, and what is not verified:

- `roles/run.admin` is bound at project level, so the deploy service account can modify or delete
  **any** Cloud Run service in the project, `agentwatch-web` and `agentwatch-worker` included, and
  set any service's IAM policy. That is broader than model CI's service account, which can only
  write to the models repository. Anything that runs on `main` of this repository can act as it,
  because the workload-identity binding is by repository (step 2). The driver deletes only a
  service it created in the same run, and only ever names the candidate service constant
  (`agentwatch-worker-candidate`) in a delete; the role does not enforce that, the code does. The
  role is needed instead of `roles/run.developer` because the delete and `--allow-unauthenticated`
  (a service IAM policy) both need it on a new service. **Follow-up (still open after the passing run):**
  replace the project-level grant with a narrower role plus an
  IAM condition on the resource name (the two worker services and, since the web deploy workflow
  uses the same account, `agentwatch-web`).
- `roles/cloudbuild.builds.editor` submits the build. The IAM policy troubleshooter (2026-12-07,
  read-only, no build started) showed the account also lacked `serviceusage.services.use` and write
  access to the Cloud Build staging bucket, so step 1 grants `roles/serviceusage.serviceUsageConsumer`
  and object admin plus legacy bucket reader on `gs://<project>_cloudbuild` only. The driver passes
  an explicit `--gcs-source-staging-dir=gs://<project>_cloudbuild/source` (and `--suppress-logs`)
  because without it `gcloud builds submit` also runs a project-wide `buckets.list` to prove the
  default staging bucket belongs to the project, which the account does not have; with the explicit
  directory the bucket-only grants are enough and `storage.buckets.list` is **not** needed. This was
  found by the first live run on 2026-12-07 (run 47772165157), not by reasoning, and confirmed by
  the passing run 47784179033. Reading build logs (not needed with
  `logging: CLOUD_LOGGING_ONLY`) and Service Account User on the Cloud Build account have **not**
  been verified; add what the next live run reports missing.
- Artifact Registry reader on the models repository is what lists and downloads versions. Writer on
  the images repository was specified but the driver never pushes an image (Cloud Build does), so it
  may be unnecessary (unverified).
- Secret Manager roles are deliberately not granted to the deploy account; whether
  `gcloud run deploy --set-secrets` wants more: run 47784179033 deployed a service with secrets
  without them, so the account does not need any.

### Dry run and run

```sh
gh workflow run deploy-model.yaml --ref main -f lane=candidate -f dry_run=true
gh run watch
gh workflow run deploy-model.yaml --ref main -f lane=candidate
```

A dry run reads the registry and the service, reports what it would do and changes nothing; it needs
no service token and never posts to Slack. It also runs the read-only steps of a real run: it
downloads `registration.json` to a temporary directory and checks it for the lane (including the
candidate skip above), looks up the calibration hash, and validates the revision tag and labels. The
job summary lists what passed. Nothing is built, deployed, shifted or deleted. **First live run order:** dry-run the candidate lane, then
run it. When there is a version to deploy, the dry run reports `skipped` with "dry run, nothing
changed; would deploy m-...". After a real run, confirm the labels and the status:

```sh
gcloud run services describe agentwatch-worker-candidate --project=$PROJECT_ID --region=$LOCATION \
  --format='value(status.url)'
gcloud run revisions list --service=agentwatch-worker-candidate --project=$PROJECT_ID \
  --region=$LOCATION --format='table(metadata.name,metadata.labels)'
```

Then dry-run the production lane: with no champion it must report "no version in
attribution-champion: no champion exists yet". The driver recognises a missing package from
`gcloud`'s NOT_FOUND text and then confirms the models repository exists, so a wrong project,
location or repository name fails the lane instead of reading as "no champion"; the exact error text
is an assumption checked only against a stub.

### Roll back

Production, to an earlier champion version:

```sh
gcloud artifacts versions list --package=attribution-champion --repository=agentwatch-models \
  --location=$LOCATION --project=$PROJECT_ID
gh workflow run deploy-model.yaml --ref main -f lane=production -f version=m-<12 hex>
```

This rebuilds the older version through the same build and checks (the build can take about half an
hour) and **pins** production, because it is not the newest: automatic runs skip the lane until a
manual run with no `version`, or with `unpin=true`, clears the pin. Run it with `lane=candidate` to
do the same for the candidate service. Sending traffic back by hand
(`gcloud run services update-traffic ... --to-revisions=<revision>=100`) is faster but skips the
check, and the revision's labels still say `pinned=false`, so the next automatic run can move traffic
to the newest version again.

A failed or timed-out traffic shift is read back from the service: if the checked revision holds all
traffic the run goes on to the post-shift check, if it does not the run fails with traffic where it
was, and if the service cannot be read the reason says "traffic state unknown" and names the
revision, so check the service by hand.

When a deploy fails its own check the driver rolls back for you: a tagged revision that fails never
receives traffic (except the first revision of a newly created candidate service, which is deleted),
and a failure after the move sends traffic back to the previous revision.

### Read a result

- **Job summary** of the run (one per lane): outcome, version, reason, the run link and notes, such as
  "this deploy created the service" or "the check is self-consistency only".
- **Artifact** `model-deploy-<lane>-<run id>` (kept 30 days): `result.json`, `summary.md`, `slack.json`.
- **Slack**, if the webhook secret is set: one message per lane with the same outcome. A dry run
  posts none. If authentication, setup or the driver breaks before an outcome exists, or the job is
  cancelled or hits its timeout, a fixed message with the run link is posted instead.
- **Cloud Run**: the labels above on each revision; logs stay in Cloud Logging.

Outcomes: `deployed`; `skipped` (already serving, pinned, no champion, an eligible candidate left to
the production lane, or a dry run); `rolled_back`
(the check after the traffic move failed and traffic is back on the previous revision, so the job is
red); `failed` (the build, a check or a setup problem; the job is red). When a lane has nothing to
deploy it succeeds.

### Limits and unverified assumptions

- Per lane, runs queue one after another and never overlap. A run queued behind a running one can be
  replaced by a newer queued run for the same lane (GitHub's concurrency behaviour, not observed
  here), so a manual run queued behind a long build may not run.
- A deploy is a full image build and the job times out at 60 minutes.
- An automatic run builds the worker code of the commit the pipeline run tested (its `head_sha`),
  not the tip of `main`; a manual run builds the commit it was dispatched on.
- Each deploy leaves a revision tag `v-<12 hex>` on its service, and nothing removes old tags; delete
  them by hand (`gcloud run services update-traffic ... --remove-tags=...`) if they accumulate.
- `google-github-actions/auth` writes a `gha-creds-*.json` file into the workspace for `gcloud` to
  use. `.gitignore` (which gcloud's source upload follows) and
  `deploy/docker/worker.Dockerfile.dockerignore` exclude it, so it is neither uploaded to the build
  bucket nor copied into the image; `deploy/model-deploy/tests/test_build_context.py` pins both.
- Verified live (2026-12-07, candidate lane): `gcloud run deploy --labels` labels the revision (run
  47784999587 read the serving state from it and skipped); the `gcloud` JSON the driver parses for
  build, deploy, services, revisions and traffic.
- Verified live (2026-12-07, production lane and rebuilds): a deploy of a hand-uploaded champion
  (run 47909004663), and the manual `rebuild` on both lanes (runs 47926478669 and 47927476889).
- Unverified: the exact Cloud Run tag-length limit (the driver enforces a conservative 46
  characters for service name plus tag; the live tag was 14 characters); the text of the
  missing-package error; an automatic deploy that deploys a new version after the Model pipeline
  workflow (the automatic run itself was observed, and skipped); a failed check after a traffic
  move and the return to the previous revision.
- Production traffic moves only after a check, but the check proves the model identity and state, not
  prediction quality; promotion gates are unchanged and nothing here promotes a model.

## Monitoring

[`.github/workflows/monitor-model.yaml`](../.github/workflows/monitor-model.yaml) checks whether the
live inputs of the model each lane serves still look like the data it was trained on. The design
is in [the drift monitoring spec](superpowers/specs/2026-12-07-model-drift-monitoring-design.md);
the decisions are in [`deploy/model-monitor/run.py`](../deploy/model-monitor/run.py) (with
`decide.py`, `alert.py` and `registry.py`), the metric write in
[`publish_metrics.py`](../deploy/model-monitor/publish_metrics.py), and the thresholds in the
declared, versioned [`drift-v1.toml`](../deploy/model-monitor/drift-v1.toml).

**Status (2026-12-07).** The workflow has run on `main` after #154 merged and the owner ran the
setup below: four dry runs and one real run, all recorded under
[Live results on 2026-12-07](#live-results-on-2026-12-07). The real runs on real traffic read
`no_reference` or `insufficient_data`, because no traffic has reached either worker. **The
`ok` and `breach` verdicts were observed only on the candidate service with a labelled synthetic
feed** (baseline `ok`, run 47941131784; shifted `breach`, run 47941597268, with a Slack alert and a
retrain dispatch), not on real traffic. **The schedule is not yet observed**:
the cron is `17 */6 * * *` and `monitor-model.yaml` has been on `main` since #154 merged (2026-12-07
21:15 UTC), but by 2026-12-08 00:50 UTC the 00:17 window had passed with no `schedule`-event run
(every run so far is a `workflow_dispatch`). GitHub can delay or drop scheduled runs, so this is one
missed window, not a conclusion; check with `gh run list --workflow monitor-model.yaml --event
schedule`. The code is also covered by unit tests with a stubbed `gcloud`, worker call and
Monitoring call, and `actionlint`. Not observed: the schedule, a production-lane `breach`, the
previous-verdict artifact download after a real verdict, the redeploy that should follow a retrain
(#163, not run on GitHub), and the delivery of any alert-policy notification (five policies exist
with an email channel attached; none has ever fired). The weekly
[decay re-score](#weekly-decay-re-score) below is a separate workflow, dispatched once as a dry
run, and is not part of this status.

**Dashboard: built, mostly empty of real data.** The Cloud Monitoring dashboard "AgentWatch model
monitoring" (id `67046d96-fe69-4764-b324-ebea67d62933`) has six charts: drift `psi_max`,
`breached_features` and `rows` by lane, the request counts of both workers, and the production
request latency. Its drift charts show only the synthetic-demo runs and the manual monitor runs so
far; the candidate-lane `breach` in them is demo data. The definition is committed in
[`deploy/monitoring/`](../deploy/monitoring/README.md). Five alert policies exist with an email
channel attached; delivery is unverified ([Service alert policies](#service-alert-policies)).

### Live results on 2026-12-07

What ran, in order (Actions runs of `monitor-model.yaml`, `workflow_dispatch` on `main`):

- **Owner-run setup** (the steps below). Cloud Monitoring's API was already enabled and the token
  secrets and the Slack webhook already existed. The first two dry runs failed with
  `iam.serviceAccounts.getAccessToken` denied for about 2 to 3 minutes after the workload-identity
  binding was created (IAM propagation); a retry passed. Wait a few minutes after step 2 before the
  first run.
- **Dry runs** (`dry_run=true`):
  [47921456399](https://github.com/all3n2601/AgentWatch/actions/runs/47921456399): production passed
  with `no_reference` for `m-a44672268ac2` (expected then: no reference was registered); the
  candidate failed on the propagation error above.
  [47921856964](https://github.com/all3n2601/AgentWatch/actions/runs/47921856964): the candidate
  authenticated, and the drift route returned HTTP 404 because the running candidate worker image
  predated the route (fixed by the [rebuild](#redeploying-after-a-code-only-change)).
  [47927310383](https://github.com/all3n2601/AgentWatch/actions/runs/47927310383): the candidate
  after the rebuild, `insufficient_data` with 0 live steps.
  [47928346196](https://github.com/all3n2601/AgentWatch/actions/runs/47928346196): production after
  the champion's reference was uploaded, `insufficient_data`.
- **Real run**
  [47928714475](https://github.com/all3n2601/AgentWatch/actions/runs/47928714475) (`lane=both`,
  `dry_run=false`): both lane jobs and the `retrain` job succeeded. Verdicts: production
  `m-a44672268ac2` and candidate `m-008af1ca3879`, both `insufficient_data` with 0 steps and 0 runs
  (no traffic has reached either worker). `custom.googleapis.com/agentwatch/drift/rows` was created
  by its first write as a GAUGE of DOUBLE values with one point per lane (value 0, labels `lane` and
  `model_version`), confirmed by reading it back through the Monitoring API. No Slack message was
  sent: no alert was due. The previous-verdict lookup step ran in both lanes (the artifact listing
  worked with `actions: read`, no warning) and found no earlier verdict, as expected for the first
  real run: the dry runs upload under another name, so the artifact-download part of the lookup was
  not exercised. The `retrain` job's `download-artifact` with the `drift-verdict-*` pattern found the
  two lane artifacts and put each in its own subdirectory; its decision for each lane was
  `trigger=false` (only a breach retrains). Both lanes' real runs read the serving model version from
  the revision's `model-version` label, so a service-level `roles/run.viewer` was enough for that.
- **Breach demo on the candidate service (synthetic labelled runs; not real traffic).** Baseline
  monitor run [47941131784](https://github.com/all3n2601/AgentWatch/actions/runs/47941131784):
  `ok` (620 steps, 31 runs, max PSI 0.001, no alert). Shifted monitor run
  [47941597268](https://github.com/all3n2601/AgentWatch/actions/runs/47941597268) with
  `retrain_on_candidate=true`: `breach` (1,220 steps, 61 runs, 5 features breaching, top PSI about
  1.05 on queue, execution and duration seconds). The Slack alert was sent, the retrain decision
  was `trigger=true`, and `model.yaml` was dispatched with `GITHUB_TOKEN`: Model pipeline run
  [47941812469](https://github.com/all3n2601/AgentWatch/actions/runs/47941812469)
  (`workflow_dispatch`) completed success. **Found:** that run did not start Deploy model through
  `workflow_run`, because GitHub does not fire it for runs a `GITHUB_TOKEN` creates; fixed by #163
  ([Retraining](#retraining)), not yet exercised on GitHub.

The training references:

- The candidate's `m-008af1ca3879` (18 inputs, 19,045 training rows) was pushed by the Model
  pipeline run on `main` after #154 merged
  ([47920813687](https://github.com/all3n2601/AgentWatch/actions/runs/47920813687)), as
  `attribution-reference` version `m-008af1ca3879`.
- The champion's was built by hand from the split-v10 training data (57 inputs, 49,387 rows). The
  split SHA-256 (`13b2d6c3…`) and the `steps.parquet` SHA-256 (`b68334bd…`) matched the evaluation
  record, a second build was byte-identical, and the file's SHA-256 starts `e6210085`. It was
  uploaded by hand as `attribution-reference` version `m-a44672268ac2`; there is no backfill
  command yet.
- Three inputs, `workload_iterations`, `tests_per_step` and `worker_capacity`, are 100% missing in
  the training data of both models, so they cannot read as drift against live traffic. (A change to
  exclude them, #156, was closed unmerged for that reason.) 24 of the champion's 57 inputs have more
  than 50% missing share in training.

**Local rehearsal (not a recorded run, no cloud).** A real worker served the champion locally, with
synthetic stand-in references and a fake `gcloud` shim. A baseline phase read `ok`, and a shifted
phase (5 times the queue and execution seconds) read `breach` against a reference whose missing
pattern matches what is posted. Against a reference with real values for inputs a timings-only feed
cannot fill, even the baseline breached, which matters for any demo. Timing-only runs leave 22 of
the 57 inputs missing; 19 of them can be filled by posting resource samples with a declared
sampling interval, and 3 can never be live. The 24 hour window dilutes a small shifted phase: 14
shifted runs on 74 baseline runs read `ok`, equal volume read `breach`. One drift request took about
48 ms per run (3.6 s for 74 runs), against the 20 s deadline. Rough edges seen: the 401 message gives
no hint that the monitor's bearer must equal the worker's `AGENTWATCH_SERVICE_TOKEN`, and
`summary.md` lists only 3 features.

### What runs and when

- Every 6 hours (`17 */6 * * *`, UTC; GitHub may delay a scheduled run) for both lanes, and by hand
  (**Actions > Monitor model > Run workflow**, `main` only) for `candidate`, `production` or `both`.
  The two lanes are separate jobs with their own queue (`monitor-model-<lane>`); a run waits for the
  previous run of the same lane instead of cancelling it.
- Per lane: read the model version the lane's Cloud Run revision serves (the `model-version` label
  the deploy workflow sets), download the training reference registered under that version from the
  `attribution-reference` package, ask the lane's worker to count the live steps of the last 24 hours
  into the reference's bins (`POST /v1/live/drift`, with the service token), and decide a verdict.
  The check reads recorded input data and counts only; it scores nothing and does not look at labels.
- It publishes `custom.googleapis.com/agentwatch/drift/psi_max`, `.../breached_features` and
  `.../rows` (labels `lane` and `model_version`), and alerts Slack through the same webhook as the
  deploy workflow (`AGENTWATCH_ALERT_SLACK_WEBHOOK_URL`; without it the workflow runs and posts
  nothing) when the verdict changes, and once a day while a `warn` or `breach` persists. The first
  run for a lane and model has no previous verdict and alerts only on `warn` or `breach`.
- The previous verdict is the newest unexpired `drift-verdict-<lane>` artifact (kept 30 days) among
  the newest 30 artifacts of that name, taken from a `schedule` or `workflow_dispatch` run of this
  workflow on `main` (the runs API is asked for each candidate's event and workflow file). It is
  found by artifact name, so it does not depend on whether that run was green: a red lane or a
  failed later step in an earlier run does not hide the state another lane uploaded. Only a run
  that is not a dry run uploads that name; a dry run uploads `drift-verdict-<lane>-dry-run`, so it
  never becomes the state the next run reads. If none is found within the newest 30 artifacts (a
  first run, or all expired) or the lookup fails (a warning, not a failure), the run continues as a
  first run and may repeat an alert. Only the member `drift-verdict.json` is read from the
  archive, with a 1 MiB limit.

### Verdicts

| Verdict | Meaning | Alerts |
|---|---|---|
| `ok` | every feature's population stability index (PSI) is below 0.10 | only as a return from `warn` or `breach` |
| `warn` | at least one feature at PSI 0.10 or more, fewer than 3 at 0.25 or more | when it is entered, then once a day while it persists |
| `breach` | at least 3 features at PSI 0.25 or more | when it is entered, then once a day while it persists |
| `insufficient_data` | fewer than 500 live steps or 10 runs in the window (or no counts) | quiet (job summary only) |
| `no_reference` | no model version label, no registered reference for it, a reference that does not belong to the serving model, or a worker that refused to count | quiet (job summary only) |

The thresholds are declared in `drift-v1.toml` before any live evaluation and are not tuned; a change
is a new file with a new version. A PSI of this kind says the inputs moved, not that predictions got
worse, and an uncontrolled comparison like this one does not say why. Only measured values become
metrics: `no_reference` publishes nothing and `insufficient_data` publishes only `rows`, never a
zero that was not read. The monitor job fails only when the check could not run (setup,
authentication, `gcloud`, the worker call, the Monitoring write, an upload, a Slack post, or the job
timeout); a `breach` is a result and leaves the job green. A failed previous-verdict lookup cannot
fail the job: it is a warning and the run goes on as a first run. The separate `retrain` job fails
when `download-artifact`, `gh run list`, an input file of `retrain.py`, the dispatch, an upload or a
Slack step fails. Slack is told when either job breaks (before a verdict, after the verdict, or the
retrain check). A lane with no model version label, such as `agentwatch-worker` until a champion is
deployed, reports `no_reference` and is quiet.

### Dry run

```sh
gh workflow run monitor-model.yaml --ref main -f lane=candidate -f dry_run=true
gh run watch
```

A dry run does everything except write: it reads the service, the reference and the live counts,
shows the verdict in the job summary, and posts nothing to Slack, publishes no metric and records no
state (its artifact is `drift-verdict-<lane>-dry-run`). Do this once per lane before relying on the
schedule. **What a first run looks like:** a lane whose model has no registered reference reports
`no_reference`: on 2026-12-07 production's first dry run did, for `m-a44672268ac2`, which was pushed
before references existed. The reference is pushed only with a model version the pipeline pushes; a
version that already exists is skipped, so a version registered before references existed does not
get one on a rerun. **Open: backfilling a reference for an already-registered version is not
built**; the champion's was built and uploaded by hand
([Live results](#live-results-on-2026-12-07)). With both references registered, both lanes report
`insufficient_data`, because the candidate worker has its own empty database and nothing sends
either worker real traffic; real checks stay `insufficient_data` until traffic exists.

### Retraining

A `production` `breach` can start the [Model pipeline](../.github/workflows/model.yaml) workflow;
the decision is [`deploy/model-monitor/retrain.py`](../deploy/model-monitor/retrain.py), run by the
`retrain` job of the monitor workflow after the lane checks. A decay `breach` takes the same path
through its own job in the [weekly decay workflow](#weekly-decay-re-score), under the same cooldown.

- **What triggers it:** a `breach` of a real run on the `production` lane, nothing else. `warn`,
  `ok`, `insufficient_data` and `no_reference` never retrain, and neither does a dry run. A
  `candidate` breach is reported but starts no retrain, because the candidate lane sees synthetic
  demo traffic; the manual run input `retrain_on_candidate` (default off, demo only) lets it
  dispatch a real run. At most one retrain starts per 24 hours: it is declined while any manual
  dispatch (`workflow_dispatch`) of the Model pipeline workflow was created in the last 24 hours,
  whatever its status. Pushes, pull requests and schedule runs are not counted, so a pull request's
  run never blocks it. A dispatch whose creation time cannot be trusted (no time zone, in the
  future, before 2020, over-long, missing) counts as recent (it fails closed) and the reason says so.
  The list is `gh run list --workflow model.yaml --event workflow_dispatch --limit 30`.
- **Where it runs:** its own job, which is the only one with `actions: write` (needed to dispatch
  with the job's token). It has no Google Cloud identity and reads only the verdict artifacts of
  the same run. A red lane in the monitor job does not stop the other lane's decision, and a lane
  with no verdict is skipped. Both lanes are decided in one pass, so they dispatch at most once,
  and a concurrency group (`monitor-model-retrain`) keeps two workflow runs from deciding at once.
  A concurrency group holds at most one running and one pending run, so a third waiting run replaces
  the pending one and its verdicts may never be decided (the newest run's are).
- **What it starts:** `gh workflow run model.yaml --ref main` (main only, no inputs). **The
  pipeline retrains from the pinned dataset, so until new data is versioned it reproduces the same
  model; what is automated is the trigger path, not an improved model.** The pipeline's own gates
  and the [champion rule](model-ci.md#what-gets-pushed) (#160) decide whether a model is eligible
  and pushed to the champion package, and the existing
  [deploy workflow](../.github/workflows/deploy-model.yaml) deploys only what it pushed. Nothing in
  the monitor promotes a model.
- **How the redeploy follows (the chain, and why the explicit dispatch exists):** breach, retrain,
  redeploy. GitHub does not fire `workflow_run` for a run created with a workflow's `GITHUB_TOKEN`,
  so the Model pipeline run the `retrain` job starts never triggers the deploy workflow's own
  trigger. This was found on 2026-12-07: a pipeline run dispatched with a `GITHUB_TOKEN`
  (47941812469, event `workflow_dispatch`) succeeded and no deploy run followed, while the deploy
  workflow did run after push-triggered pipeline runs (deploy run 47941078179 after push run
  47940367418, and 47949210766 after 47948240221). The weekly decay workflow's `retrain` job
  dispatches `model.yaml` the same way, so it has the same defect and the same fix. Each of the two `retrain` jobs (the drift monitor's and the decay
  workflow's, which use the same script and differ only in the word "drift" or "decay" in the
  end-of-chain Slack message) therefore finishes the chain itself
  ([`redeploy-after-retrain.sh`](../deploy/model-monitor/redeploy-after-retrain.sh)): after the
  dispatch it finds the run it created (the newest `workflow_dispatch` run of `model.yaml` on `main`
  created at or after the dispatch time; none within 2 minutes warns and stops), polls
  `gh run view` every 60 seconds for up to 50 minutes (a failed poll is retried), and only if the
  conclusion is `success` dispatches the Deploy model workflow with `automatic=true`, candidate
  lane first, then production. A failed, cancelled or timed-out pipeline run dispatches nothing. The
  deploy decides like any automatic run, so it skips a pinned or already-serving service and the
  candidate lane skips an ineligible model: dispatching both lanes cannot promote a model the
  pipeline's gates refused, and a pipeline run that pushed nothing new deploys nothing. The deploy
  builds the tip of `main` at the time it starts, which is the commit the pipeline was dispatched on
  unless a push landed during the wait (that push's own pipeline run then deploys it as well). A
  pipeline run started by a person still triggers the deploy through `workflow_run`, as before. The
  job's timeout is 75 minutes, and its concurrency group (`monitor-model-retrain`, shared by the
  drift and decay `retrain` jobs) is held for the wait, so a later `retrain` job of either workflow
  waits (one pending at most) and then meets the 24 hour cooldown.
- **Notifications:** Slack (the same webhook) at the breach, as before; again when the retrain is
  dispatched (the message names the lane and the run, says so when it is a candidate-lane demo
  traffic breach, and is posted only after the dispatch succeeded); a message if the retrain check
  or dispatch fails; one more message when the chain ends (the deploys were dispatched, or the
  pipeline run failed, was cancelled, did not appear or did not finish in time, so nothing was
  deployed); and the existing Model pipeline and deploy workflow messages when the pipeline and the
  deploy finish. The decision and its reason are kept as the `retrain-decision` artifact.
- **Limits:** a dispatch made by hand outside this workflow also starts the cooldown, by design. The
  Model pipeline workflow's own concurrency group (`model-pipeline-<ref>`, cancelling only
  pull-request runs) still serialises its runs.
- **Status: the dispatch ran live (candidate lane, synthetic feed); the redeploy fix has not.** In
  the real run
  [47928714475](https://github.com/all3n2601/AgentWatch/actions/runs/47928714475) the `retrain` job
  downloaded the two lane verdicts, decided `trigger=false` for both (neither lane breached) and kept
  the decision as an artifact. In run
  [47941597268](https://github.com/all3n2601/AgentWatch/actions/runs/47941597268) (a candidate
  `breach` with `retrain_on_candidate=true`, [Live results](#live-results-on-2026-12-07)) it decided
  `trigger=true` and dispatched `model.yaml` with `GITHUB_TOKEN` (Model pipeline run 47941812469,
  `workflow_dispatch`, completed success). That run did **not** trigger the deploy workflow, which
  is the defect the chain above fixes (#163, merged as `418cc927`). Tested otherwise: the decision
  (unit tests over the run list and verdict files, no network), the previous-verdict lookup and
  the decide step against stubbed `gh`, the wait and redeploy dispatch against a fake `gh` (success
  dispatches candidate then production; a failed or cancelled run, a run that never appears, a
  timeout and a failed dispatch are covered, as is a transient `gh` error), tests that read the
  workflows, and `actionlint`. **The fix has not run on GitHub**: whether the job finds its run,
  waits and dispatches the two deploys is unverified until the next real retrain (a breach, or a
  manual run of the monitor), and so is `download-artifact` with a pattern when no lane produced an
  artifact. A production-lane `breach` has not been observed.

### Weekly decay re-score

[`.github/workflows/monitor-decay.yaml`](../.github/workflows/monitor-decay.yaml) is the model
performance half of monitoring. Live traffic has no labels, so F1 cannot be measured on it; instead
the production model is re-scored on newer **labelled recorded evidence** and its macro F1 is
compared with the one it registered. The rules are declared in
[`decay-v1.toml`](../pipelines/model/src/agentwatch_model/decay-v1.toml) and the re-score is
[`decay_rescore.py`](../pipelines/model/src/agentwatch_model/decay_rescore.py) (added in #158).
It is a separate workflow so the working 6-hourly drift path is untouched: it needs its own
schedule, its own state artifact and different inputs (the model package and the DVC dataset), and a
failure there cannot hold back a drift check. The glue it needs is
[`deploy/model-monitor/decay.py`](../deploy/model-monitor/decay.py), and the retrain decision is the
drift monitor's `retrain.py`.

**Status: scheduled (merged in #162), dispatched once as a dry run; the schedule is not yet
observed and no real verdict exists.** The dry run, run
[47953630198](https://github.com/all3n2601/AgentWatch/actions/runs/47953630198) on `main`,
succeeded: it signed in as the monitor service account, read the serving model, downloaded the
champion `m-a44672268ac2`, pulled the public DVC data, ran the decay re-score and uploaded
`decay-verdict-dry-run`. The verdict was `no_new_evidence`: **no newer labelled evidence exists**.
The retrain job was skipped. The schedule (Monday 05:23 UTC) is not yet observed to have fired
(`gh run list --workflow monitor-decay.yaml --event schedule`). No `ok` and no
`breach` has ever been produced and no decay metric has been published, so the metric write, the
Slack message, the previous-verdict lookup, the breach artifact and the retrain dispatch of this
workflow are unit-tested only (stubbed `gcloud`, `gh` and Monitoring), plus `actionlint`. Not
observed on GitHub or in GCP: the schedule, the metric write (a dry run does not write), and every
path below that needs a measured verdict.

What it does, weekly (`23 5 * * 1`, UTC; GitHub may delay a scheduled run) and by hand (**Actions >
Monitor model decay > Run workflow**, `main` only; input `dry_run`):

1. Read which version the **production** service serves (the `model-version` label of its traffic
   revision, the same read the drift monitor makes; the candidate lane is never evaluated).
2. Download that version from the `attribution-champion` package: the seven files the worker image
   build uses (`candidates/`, `calibration/`, `registration.json`). It uses the monitor service
   account (`artifactregistry.reader`, `run.viewer`, `monitoring.metricWriter`); no role was added.
3. Pull the versioned datasets from the public DVC remote with no login (`make pull-dataset
   TARGET=data/datasets`). They are the datasets as versioned at the commit of `main` that runs.
4. Re-score: `python -m agentwatch_model.decay_rescore` on the pair, with the contract file whose
   version the pair's own report names and the newest `steps-v<major>.<minor>.pbtxt` schema
   (`decay.py resolve`). The re-score refuses a contract of the same version with different
   content, and an evidence release validated against another schema, which fails the job.
5. Judge only the verdict file: `decay.py report` reads `status` from `decay-verdict.json` and fails
   the job on exit code 2, any unexpected code, a missing or unreadable file, a file that is not a
   `decay-verdict-v1` document, or an exit code that contradicts the status (the re-score exits 1
   both for a breach and for a failed import at startup, so the code alone is never trusted).
6. Publish the metric, keep the artifact, write the job summary, tell Slack and decide a retrain.

**What counts as new evidence** (decay-v1; see the module for the full rules): experiments not in
the training release, whose earliest `recorded_at` UTC date is after the date the training release
was built, and which have labelled steps in task groups the pair never trained or validated on. A
verdict is only judged with at least 1,000 such labelled steps from at least 3 experiments and the
contract's minimum steps in every class. **What would produce a real verdict:** at least 3 new
replay experiments recorded after the training release date (for the champion, release
`steps-v1.7+53429e1e159d`), in task groups it never saw, enough to reach those minimums, then built
into a new dataset release, validated, and versioned in DVC on `main`. Until then every run is
`no_new_evidence`.

| Verdict | Meaning | Metric | Slack | Retrain |
|---|---|---|---|---|
| `no_new_evidence` | not enough newer labelled evidence in unseen task groups to judge (or a class below the contract's minimum, or an undefined macro F1) | none (an unmeasured drop is never published as a zero) | quiet: job summary only | never |
| `ok` | re-scored macro F1 is within 0.05 of the registered test macro F1 | `custom.googleapis.com/agentwatch/decay/macro_f1_drop` (labels `lane=production`, `model_version`), may be negative | once, as a note, on the first `ok` after a `breach` | never |
| `breach` | re-scored macro F1 is more than 0.05 below the registered one | the same metric | every week it persists | production only, under the 24 hour cooldown |
| (job fails) | exit 2, no or unreadable verdict, an inconsistent exit code, or a failed setup step | none | "failed before a verdict" message | none |

A difference is observed on newer evidence, not a measured cause; a macro F1 over all new experiments
(including task groups the pair trained on) is reported beside the judged one and never decides.
The thresholds are declared in `decay-v1.toml` and are not tuned after a result.

**Retrain on a decay breach.** The `retrain` job of this workflow (the only job with `actions:
write`, no Google Cloud identity, `contents: read` otherwise) runs
`deploy/model-monitor/retrain.py` on `retrain-input.json` (`kind` `decay`, `lane` `production`,
`status`). Only a `breach` of a real run on the production lane dispatches `model.yaml` on `main`;
`ok`, `no_new_evidence`, a dry run and a failed check never do. It shares the drift monitor's 24
hour cooldown (the same `gh run list --workflow model.yaml --event workflow_dispatch` list, so a
dispatch by either blocks the other) and its concurrency group `monitor-model-retrain`, so the two
never decide at once. A decay breach means newer evidence exists, but **the Model pipeline retrains
from the dataset pinned at that commit**, so what is automated is the trigger path; whether a
retrain helps depends on the new evidence having been versioned into the training data and the
pipeline's own gates admit a model. After the dispatch the job waits for the pipeline run and, only
if it succeeded, dispatches `deploy-model.yaml` for the candidate lane and then production with
`automatic=true`, exactly as the drift monitor's job does ([Retraining](#retraining), which says
why: a run created with `GITHUB_TOKEN` does not trigger the deploy's `workflow_run`); its Slack
message says "decay". `actions: write` stays on this job only, and the job's timeout is 75 minutes.
**This has not run on GitHub.** A run whose retrain job is replaced while waiting in the
concurrency group is not decided; a persisting breach is decided again the next week.

**State and artifacts.** `decay-verdict` (30 days: `decay-verdict.json`, `retrain-input.json`,
`metrics.json`, `summary.md`) is found by name for the previous verdict, like the drift monitor's;
a dry run uploads `decay-verdict-dry-run` instead, which is never read as state and never decides a
retrain. `decay-retrain-decision` keeps the retrain decision. `slack.json` is never uploaded.

**Dry run.** `gh workflow run monitor-decay.yaml --ref main -f dry_run=true` does everything
except the metric write, Slack and the retrain, and records no state. Run once on 2026-12-07/08
(run 47953630198, `no_new_evidence`).

### One-time setup for the monitor (the owner ran these on 2026-12-07)

The owner ran these steps on 2026-12-07 (the service account, its roles, the workload-identity
binding and `GCP_MONITOR_SERVICE_ACCOUNT`); the dry runs above show them working, after the IAM
propagation delay noted there. Set `PROJECT_ID` in your shell first (the commands stop if it is empty). It reuses the workload-identity pool `github` and its provider from the
[deploy setup](#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07), so its
`main`-only attribute condition applies here too, and the existing repository variables
`GCP_PROJECT_ID`, `GCP_LOCATION` and `GCP_WORKLOAD_IDENTITY_PROVIDER`. Braces around variables
keep the commands correct in zsh (see the note in that setup).

```sh
: "${PROJECT_ID:?set PROJECT_ID to your project id first}"
LOCATION=us-central1
GITHUB_REPO=all3n2601/AgentWatch
PROJECT_NUMBER=$(gcloud projects describe "${PROJECT_ID}" --format='value(projectNumber)')
MONITOR_SA="agentwatch-model-monitor@${PROJECT_ID}.iam.gserviceaccount.com"

# 1. The monitor service account: read the Cloud Run services and revision labels, read the
#    models repository (the reference), write custom metrics. Nothing that changes a service.
gcloud iam service-accounts create agentwatch-model-monitor --project="${PROJECT_ID}"
gcloud projects add-iam-policy-binding "${PROJECT_ID}" --member="serviceAccount:${MONITOR_SA}" \
  --role=roles/monitoring.metricWriter --condition=None
for SERVICE in agentwatch-worker agentwatch-worker-candidate; do
  gcloud run services add-iam-policy-binding "${SERVICE}" --region="${LOCATION}" \
    --project="${PROJECT_ID}" --member="serviceAccount:${MONITOR_SA}" --role=roles/run.viewer
done
gcloud artifacts repositories add-iam-policy-binding agentwatch-models --location="${LOCATION}" \
  --project="${PROJECT_ID}" --member="serviceAccount:${MONITOR_SA}" \
  --role=roles/artifactregistry.reader

# 2. Let GitHub Actions runs of this repository on main act as it (the same binding as the deploy
#    account), then print the attribute condition of the pool: it must name this repository and
#    refs/heads/main.
gcloud iam service-accounts add-iam-policy-binding "${MONITOR_SA}" --project="${PROJECT_ID}" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/${PROJECT_NUMBER}/locations/global/workloadIdentityPools/github/attribute.repository/${GITHUB_REPO}"
gcloud iam workload-identity-pools providers describe github --location=global \
  --workload-identity-pool=github --project="${PROJECT_ID}" --format='value(attributeCondition)'

# 3. The variable the workflow reads, and a check that the two service tokens exist (the deploy
#    setup created them; the monitor reuses them as the bearer for POST /v1/live/drift)
gh variable set GCP_MONITOR_SERVICE_ACCOUNT --body "${MONITOR_SA}"
gh secret list | grep AGENTWATCH_DEPLOY_CHECK_TOKEN   # expect _CANDIDATE and _PRODUCTION
```

Role choices, and what is not verified:

- `roles/run.viewer` is granted on each of the two worker services, not project-wide: the driver
  only reads the service and its revisions, and never changes a service. The
  deploy account also needed `roles/serviceusage.serviceUsageConsumer` for one command; if the
  first run reports `serviceusage.services.use` denied, grant it.
- The metric descriptors are created by the first write (Cloud Monitoring creates a custom metric
  on first use). The exact descriptor shape, and that `timeSeries.create` with a `global` resource
  and these labels is accepted, are not verified.
- The `AGENTWATCH_DEPLOY_CHECK_TOKEN_*` secrets are the services' own platform bearer, so the monitor
  can read the drift route of both workers and nothing else is exposed to it. The route is
  platform-only and counts only.

#### Service alert policies

Cloud Run reserves `/healthz`: a request to it returns 404 from the platform front end and never
reaches the service. Use `/readyz`. Verified on 2026-12-08 on `agentwatch-worker`,
`agentwatch-worker-candidate` and `agentwatch-web` (`/healthz` answered 404 on all three; `/readyz`
answered 200 on both workers). The worker app defines both routes, so `/healthz` is still correct
locally and in Docker Compose. The web service redirects an unauthenticated `/readyz` and `/` to
`/login` (307) and serves `/login` with 200, so a check on the web service should request `/login`
and expect 200.

**State (2026-12-08): five alert policies, an email notification channel and a dashboard exist;
delivery is unverified.** The configuration is committed as files in
[`deploy/monitoring/`](../deploy/monitoring/README.md) (its README has the full commands):

- Four service policies, created with `gcloud monitoring policies create --policy-from-file` (the
  GA command group; an earlier version of this page said `gcloud alpha monitoring policies create
  --policy`, which is not what was used): 5xx rate and p95 request latency for each of
  `agentwatch-worker` and `agentwatch-worker-candidate`. Their thresholds are **placeholders chosen
  without measurement**, not tuned values (the services scale to zero and a cold start takes
  several seconds, so the latency threshold in particular may alert on cold starts).
- A fifth policy, "agentwatch production drift: features breaching": the custom metric
  `custom.googleapis.com/agentwatch/drift/breached_features` above 0 on the production lane, hourly
  max alignment. It has never fired.
- An email channel named "AgentWatch alerts" (enabled), attached to all five policies (confirmed
  with `gcloud monitoring policies list`: each has one enabled channel). **No alert has ever fired,
  so delivery to the recipient is unverified.** The recipient address is not in the repository.
- The dashboard "AgentWatch model monitoring" ([Monitoring](#monitoring)).
- The optional uptime checks (step 6 below) were **not created**; its flags are unverified.

```sh
: "${PROJECT_ID:?set PROJECT_ID first}" "${LOCATION:?set LOCATION first}"

# Run live on 2026-12-08: the five policies and the dashboard, from the committed files
for FILE in agentwatch-worker-5xx agentwatch-worker-latency agentwatch-worker-candidate-5xx \
  agentwatch-worker-candidate-latency drift-policy; do
  gcloud monitoring policies create --project="${PROJECT_ID}" \
    --policy-from-file="deploy/monitoring/${FILE}.json"
done
gcloud monitoring dashboards create --project="${PROJECT_ID}" \
  --config-from-file=deploy/monitoring/dashboard.json
```

**The notification channel, as it was done.** The `gcloud monitoring channels` commands need the
`beta` component, which was not installed, so the channel was created through the REST API
(`notificationChannels.create`; the snippet in the
[`deploy/monitoring` README](../deploy/monitoring/README.md#commands) reads the access token from
`gcloud` without printing it). It was then attached to each policy with a command that was
verified live:

```sh
gcloud monitoring policies list --project="${PROJECT_ID}" --format='value(name,displayName)'
gcloud monitoring policies update <POLICY name> --project="${PROJECT_ID}" \
  --add-notification-channels=<CHANNEL name, projects/.../notificationChannels/ID>
```

**Optional, not created, unverified flags: an uptime check.** Step 6 below was not run; check each
flag with `--help` and the
[AlertPolicy reference](https://cloud.google.com/monitoring/api/ref_v3/rest/v3/projects.alertPolicies)
first. An uptime check polls `/readyz` (public on the worker, no bearer needed; not `/healthz`, which Cloud Run
reserves and answers with 404 itself) from several regions, so a 5 minute period means a request every 1 to 2 minutes; that may keep the service from
scaling to zero, which costs money and keeps instances warm, and it removes the cold start the
latency policy would otherwise see. Skip it if that is not wanted. Run it for one service at a
time (`SERVICE`), after setting `CHECK_ID` from the list output:

```sh
SERVICE=agentwatch-worker   # or agentwatch-worker-candidate
POLICY_FILE=$(mktemp)
URL=$(gcloud run services describe "${SERVICE}" --project="${PROJECT_ID}" --region="${LOCATION}" \
  --format='value(status.url)')
gcloud monitoring uptime create "${SERVICE} readyz" --project="${PROJECT_ID}" \
  --resource-type=uptime-url --resource-labels="host=${URL#https://},project_id=${PROJECT_ID}" \
  --protocol=https --path=/readyz --period=5
gcloud monitoring uptime list-configs --project="${PROJECT_ID}" \
  --format='table(name,displayName)'
# Set CHECK_ID to the id after /uptimeCheckConfigs/ for this check, then continue.
: "${CHECK_ID:?set CHECK_ID first}"
cat > "${POLICY_FILE}" <<JSON
{
  "displayName": "${SERVICE} readyz uptime",
  "combiner": "OR",
  "conditions": [{
    "displayName": "readyz check failing",
    "conditionThreshold": {
      "filter": "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND metric.labels.check_id=\"${CHECK_ID}\" AND resource.type=\"uptime_url\"",
      "aggregations": [{
        "alignmentPeriod": "1200s",
        "perSeriesAligner": "ALIGN_NEXT_OLDER",
        "crossSeriesReducer": "REDUCE_COUNT_FALSE",
        "groupByFields": ["resource.label.*"]
      }],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 1,
      "duration": "60s"
    }
  }]
}
JSON
gcloud monitoring policies create --project="${PROJECT_ID}" --policy-from-file="${POLICY_FILE}"
rm -f "${POLICY_FILE}"
unset CHECK_ID
```

### Limits and unverified assumptions

- Observed on 2026-12-07 ([Live results](#live-results-on-2026-12-07)): the manual workflow, the
  monitor identity, the Monitoring write of `rows`, the previous-verdict lookup's listing step, the
  retrain job's decision when nothing breached, and, on the candidate service with a synthetic feed,
  an `ok`, a `breach`, its Slack alert and the retrain dispatch. **Not observed:** the schedule
  firing by itself, a breach on real traffic or on the production lane, the retrain job's wait and
  its explicit deploy dispatches (the job's token cannot trigger the deploy through `workflow_run`;
  the fix, #163, has not run on GitHub), the previous-verdict artifact download after a real
  verdict, `download-artifact` when no lane produced an artifact, the delivery of any alert-policy
  notification (five policies exist with an email channel attached; none has ever fired), real
  data on the dashboard's drift charts (they show only synthetic-demo and manual runs), the drift
  endpoint under real traffic volume, and whether the training reference's step population matches
  the endpoint's completed-steps rule. **Check:** `gh run list --workflow monitor-model.yaml
  --event schedule` (and `--workflow monitor-decay.yaml`) shows whether a scheduled run has ever
  fired. The decay re-score is scheduled by its own workflow, dispatched
  once as a dry run (see [Weekly decay re-score](#weekly-decay-re-score)); the synthetic demo
  script is separate.
- The scheduled check reads at most 200 runs of the last 24 hours; a read that hit that limit or the
  worker's deadline is marked truncated in the verdict.
- A check wakes both workers every 6 hours (a cold start of several seconds each) and reads the
  candidate worker's own empty database; real checks need traffic recorded into the lane.
- Reference backfill for a model version registered before references existed is not built (open);
  the champion's reference was uploaded by hand.
- Inputs that are 100% missing in training (`workload_iterations`, `tests_per_step`,
  `worker_capacity`) cannot read as drift, and a feed that cannot fill an input the training data
  has values for makes a baseline read as drift; see the local rehearsal above (not a recorded run).
- Small rough edges: the worker's 401 message does not say that the monitor's bearer must equal its
  `AGENTWATCH_SERVICE_TOKEN`, and `summary.md` lists only 3 features.
- Weekly decay re-scoring (the design's section 5) is not part of this workflow; it is the separate
  [`monitor-decay.yaml`](#weekly-decay-re-score), scheduled, dry-run once, no real verdict.

## Google Cloud metrics on the Our stack page

The admin Health > Our stack page reads Cloud Monitoring for the three Cloud Run services
(`agentwatch-web`, `agentwatch-worker`, `agentwatch-worker-candidate`) and the Cloud SQL instance
`agentwatch-db` ([ADR 0031](adr/0031-cloud-monitoring-over-rest-for-our-stack.md)). The web server
asks the metadata server for the `agentwatch-run` access token and calls
`projects.timeSeries.list` for the last 15 minutes with one 15-minute alignment period. Figures
shown: requests and the 5xx count, latency, container CPU and memory utilization (all 95th
percentile), peak active and idle instances, and for Cloud SQL the mean CPU, memory and disk
utilization and the peak connection count. Nothing is judged; no threshold is set.

The web service account needs read access. The existing project's grant, to be run by the owner
(it has not been run; the page shows "Permission denied" until it is):

```sh
gcloud projects add-iam-policy-binding agentwatch-512815 --member="serviceAccount:agentwatch-run@agentwatch-512815.iam.gserviceaccount.com" --role=roles/monitoring.viewer --condition=None
```

`deploy/gcp/bootstrap.sh` makes this grant in stage 4 for a new project. No deploy setting is
needed: the project id comes from the metadata server unless `AGENTWATCH_GCP_PROJECT` is set, and
the code ships with the [automatic web deploy](#automatic-web-deploys). IAM changes can take a few
minutes to apply.

What each state on the page means:

| Page says | Meaning |
|---|---|
| Figures, status "Reporting" | Monitoring returned points for the window. |
| No data in the last 15 minutes | Monitoring answered with no point. A service that scaled to zero has none; this is not zero. |
| Permission denied | Monitoring answered HTTP 403 to every read: grant `roles/monitoring.viewer` as above (or enable the Cloud Monitoring API). |
| Unavailable | The metadata server, the project id or Monitoring did not answer within 3 seconds, answered an error, or answered something that was not the documented shape. |
| Not connected: not running on Google Cloud | The server has no `K_SERVICE` (local development, Docker Compose); nothing was requested. |

Not verified: every call has been exercised only against faked responses
(`apps/web/tests/gcp-monitoring.test.ts`). The first live check needs the grant and a deploy.

## Verified on 2026-12-06

- Both images built locally and on Cloud Build. In local containers the worker answered 401
  without a token and served the model as `ready_not_promoted`; the web app redirected `/`, `/runs`,
  `/experiments` and `/quality` to `/login` and answered 401 on `/api/live/runs`.
- On Cloud Run: the worker answers 401 on `/v1/runs` and `/v1/live/attribution/model`; the web app
  redirects `/` and `/runs` to `/login` and answers 401 on `/api/live/runs`; the admin created
  through the job signed in through the worker (`POST /v1/auth/login`, 200).
- **Not verified:** a signed-in browser session on the deployed web app, a live run recorded into
  the deployment, and a scored prediction on the deployed model.

## Known limits

- Cloud Run reserves `/healthz`: a request to it returns 404 from the platform front end and never
  reaches the service. Use `/readyz` for checks of the workers, and `/login` (expect 200) for the web
  service, whose `/readyz` and `/` redirect to `/login` (307). Verified on 2026-12-08 on
  `agentwatch-worker`, `agentwatch-worker-candidate` and `agentwatch-web`.
- The worker's `/docs` and `/openapi.json` are public (the API shape is visible; data is not).
- The web image runs `next start` from the full workspace (about 1.9 GB), not a standalone build.
- Scale to zero means a cold start of several seconds on the first request.
- Until the web deploy that includes the wheel build runs, the live web image has no SDK wheel and
  Settings > SDK says it "has not been built on this server". Check it after that deploy: sign in
  and open Settings > SDK, or `GET /api/sdk/wheel`. Pages that read local files (experiments, data quality, controls) have no data here
  and show their setup instructions.
- The model pair is `m-008af1ca3879`, trained on `step-features-v2`; its test split is development
  evidence and it is not promotable ([model pipeline](model-pipeline.md)). The calibration baked in
  is the registry's `calibration/calibration.json` (SHA-256
  `4e6fe572cbeaaaaf16811576ef38fc38e5c5e985fd216bd3007a30491ff9a3c8`, `blocks_promotion: true`,
  fitted on the validation split of `training-v3+71c4dd58`). It is not the
  [2026-12-04 calibration](model-evaluation/2026-12-04/README.md), which records
  `blocks_promotion: false` and must not be served; the build refuses it.
- The step-features-v5 pair from #146 was uploaded by hand to the registry on 2026-12-07 and
  `agentwatch-worker` now serves it; the candidate service still serves the step-features-v2 pair.
  The worker images are built in CI by the model deploy ([Automatic deploys](#automatic-deploys);
  both lanes ran on 2026-12-07). The web image was built by hand and has not been rebuilt since:
  its workflow ([Automatic web deploys](#automatic-web-deploys)) has never run. Nothing here is a
  required check.
- The database is one zonal `db-f1-micro` instance with the default daily backup.

## Cost and teardown

The main cost is the Cloud SQL instance (billed while it exists, even idle); Cloud Run scales to
zero. To stop paying, delete the instance and the services:

```sh
gcloud run services delete agentwatch-web --project=$P --region=$R
gcloud run services delete agentwatch-worker --project=$P --region=$R
gcloud sql instances delete agentwatch-db --project=$P
```

Deleting the instance deletes the run history and every account in it. For a project made with
the [bootstrap](gcp-bootstrap.md#cost-and-teardown), deleting the whole project is simpler.
