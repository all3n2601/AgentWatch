# Cloud Run demo deployment

The web app and the ingestion worker run on Google Cloud Run in project `agentwatch-512815`
(`us-central1`), with PostgreSQL on Cloud SQL. This is a **demo** deployment: one small database,
scale to zero, and the attribution model labelled **not promoted**. The decision is in
[ADR 0027](adr/0027-cloud-run-demo-deployment.md). Nothing here is a production setup: Helm, GKE,
the Go control plane, the agent runner and GPU model serving are not deployed.

| Piece | Where |
|---|---|
| Web app | Cloud Run service `agentwatch-web`, image `agentwatch-images/web` |
| Worker | Cloud Run service `agentwatch-worker`, image `agentwatch-images/worker` (public URL, every route but sign-in needs a bearer) |
| Candidate worker | Cloud Run service `agentwatch-worker-candidate`, created by the automatic deploys below; not set up yet |
| Database | Cloud SQL `agentwatch-db` (PostgreSQL 16, `db-f1-micro`, 10 GB HDD), database `agentwatch` |
| Images | Artifact Registry Docker repository `agentwatch-images` |
| Model | `attribution-candidate` version `m-008af1ca3879`, baked into the worker image, served `ready_not_promoted`; calibration pinned to SHA-256 `4e6fe572…a3c8` (`blocks_promotion: true`) |
| Secrets | Secret Manager: `agentwatch-db-password`, `agentwatch-database-url` (the worker's `DATABASE_URL`) |
| Identity | Service account `agentwatch-run`, roles `cloudsql.client` and `secretmanager.secretAccessor` only |

## Build

Both builds run on Cloud Build, for linux/amd64, from a clean checkout:

```sh
P=agentwatch-512815
gcloud builds submit --project=$P --config deploy/cloudbuild/web.yaml \
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/$P/agentwatch-images/web .
gcloud builds submit --project=$P --config deploy/cloudbuild/worker.yaml \
  --substitutions=_IMAGE=us-central1-docker.pkg.dev/$P/agentwatch-images/worker .
```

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
secrets and reporting. The decision is in [ADR 0028](adr/0028-two-lane-model-deploy.md).

**Status.** The candidate lane is verified live (2026-12-07); the production lane is not. Run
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
stubbed `gcloud`, and `actionlint` is clean on the workflow. The registry has **no
`attribution-champion` package** (no model has been eligible in CI), so the production lane reports
"no champion" and skips; its logic is unverified against a real champion. Also not observed: an
automatic run after the "Model pipeline" workflow (only manual dispatches have run). The one-time
setup below was run on 2026-12-07 (steps 1 to 4).

### What triggers it

- Automatically, both lanes, when a "Model pipeline" run finished successfully on `main` from a push
  or a manual run. A pull-request run, a run on another branch and a failed run never deploy. A
  pipeline run that pushed nothing new resolves to the version already serving and does nothing.
- By hand (**Actions > Deploy model > Run workflow**), one lane, from `main` only. Inputs: `lane`
  (`candidate` or `production`), `version` (a registry version name, `m-<12 hex>`; empty means the
  newest), `dry_run`, `unpin` and `rebuild`.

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
back to the previous revision by name if the service check fails. **This path has not been run
against Cloud Run**; the stubbed-`gcloud` tests cover it, and the tag moving off the serving
revision is Cloud Run behaviour they only simulate.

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

### One-time setup (the owner runs these; nothing here ran against a real project)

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
  it; that has not been observed (every live run so far was a manual dispatch on `main`).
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
  IAM condition on the resource name (the two worker services only).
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
- Unverified: the exact Cloud Run tag-length limit (the driver enforces a conservative 46
  characters for service name plus tag; the live tag was 14 characters); the text of the
  missing-package error; the shape of the production lane's output.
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

**Status: this workflow has never run.** It cannot run until it is merged to `main` (a schedule and
**Run workflow** both use the file on the default branch), and it needs the one-time setup below
first. What exists and is tested is the code: unit tests with a stubbed `gcloud`, worker call and
Monitoring call, and `actionlint` on the workflow. Not observed: the schedule, the monitor service
account's identity and roles, the `gh api` lookup and download of the previous verdict, the
Monitoring write, the three alert policies, and any real verdict.

**Open: a Cloud Monitoring dashboard of the three drift metrics is not built.** The metrics and
the alert policies below exist only as configuration to run; nothing displays them yet.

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
schedule. **What a first run looks like:** both lanes report `no_reference` ("no training reference
is registered for model version ..." for the candidate, which serves `m-008af1ca3879`, a version
built before references existed; for production, which serves the champion `m-a44672268ac2`, also
"no training reference is registered", since that model was pushed before references existed).
The reference is pushed only with a model version the pipeline pushes; a version that already exists
is skipped, so a version registered before references existed does not get one on a rerun.
**Open: backfilling a reference for an already-registered version is not built.** Until a model
with a reference is deployed, every verdict is `no_reference`. After that, the candidate worker has
its own empty database and nothing sends it real traffic, so its real checks report
`insufficient_data` until traffic exists.

### Retraining

A `production` `breach` can start the [Model pipeline](../.github/workflows/model.yaml) workflow;
the decision is [`deploy/model-monitor/retrain.py`](../deploy/model-monitor/retrain.py), run by the
`retrain` job of the monitor workflow after the lane checks.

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
  decide whether a model is eligible and pushed to the registry, and the existing
  [deploy workflow](../.github/workflows/deploy-model.yaml) deploys only what it pushed after a
  successful Model pipeline run on main. Nothing in the monitor promotes or deploys a model.
- **Notifications:** Slack (the same webhook) at the breach, as before; again when the retrain is
  dispatched (the message names the lane and the run, says so when it is a candidate-lane demo
  traffic breach, and is posted only after the dispatch succeeded); a message if the retrain check
  or dispatch fails; and the existing Model pipeline and deploy workflow messages when the pipeline
  and the deploy finish. The decision and its reason are kept as the `retrain-decision` artifact.
- **Limits:** a dispatch made by hand outside this workflow also starts the cooldown, by design. The
  Model pipeline workflow's own concurrency group (`model-pipeline-<ref>`, cancelling only
  pull-request runs) still serialises its runs.
- **Status: never run live.** Tested are the decision (unit tests over the run list and verdict
  files, no network), the previous-verdict lookup and the decide step run once each against stubbed
  `gh`, and `actionlint` on the workflow. Not observed: a real `gh workflow run` from the job,
  whether the Model pipeline run it starts then triggers the deploy workflow (`workflow_run` after a
  run started with the job's token), `download-artifact` with a pattern, and any real breach.

### One-time setup (the owner runs these; nothing here was run)

Set `PROJECT_ID` in your shell first (the commands stop if it is empty). It reuses the workload-identity pool `github` and its provider from the
[deploy setup](#one-time-setup-the-owner-runs-these-nothing-here-ran-against-a-real-project), so its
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

Three policies for each worker service (5xx rate, p95 request latency, and an optional uptime check
on `/healthz`). They are configuration, not code, and **not run and not verified**: the `gcloud`
command groups and flags below are written from memory of the Cloud Monitoring CLI and the
AlertPolicy JSON, and the thresholds are **placeholders chosen without measurement**, not tuned
values (the services scale to zero and a cold start takes several seconds, so the latency threshold
in particular may alert on cold starts). Check each command with `--help` and the
[AlertPolicy reference](https://cloud.google.com/monitoring/api/ref_v3/rest/v3/projects.alertPolicies)
before running it; `gcloud alpha monitoring policies create` may be `gcloud monitoring policies
create` in a current `gcloud` (unverified), and `--policy` (an inline JSON string) is the part I am
least sure of, with `--policy-from-file=FILE` the alternative.

```sh
# A notification channel must exist first. Email is shown; Slack needs an OAuth step in the console.
# Set NOTIFY_EMAIL in your shell before this block; each guard stops the paste if its value is unset.
# (unverified flags)
: "${PROJECT_ID:?set PROJECT_ID first}" "${LOCATION:?set LOCATION first}"
: "${NOTIFY_EMAIL:?set NOTIFY_EMAIL first}"
gcloud beta monitoring channels create --project="${PROJECT_ID}" --display-name="AgentWatch alerts" \
  --type=email --channel-labels=email_address="${NOTIFY_EMAIL}"
gcloud beta monitoring channels list --project="${PROJECT_ID}" --format='value(name)'
# Set CHANNEL to the full name printed above (projects/.../notificationChannels/ID), then continue.
: "${CHANNEL:?set CHANNEL first}"

for SERVICE in agentwatch-worker agentwatch-worker-candidate; do
  # 4. 5xx request rate above 0.02 per second for 5 minutes (placeholder threshold)
  POLICY=$(cat <<JSON
{
  "displayName": "${SERVICE} 5xx rate",
  "combiner": "OR",
  "conditions": [{
    "displayName": "5xx responses",
    "conditionThreshold": {
      "filter": "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${SERVICE}\" AND metric.type=\"run.googleapis.com/request_count\" AND metric.labels.response_code_class=\"5xx\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_RATE"}],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 0.02,
      "duration": "300s"
    }
  }]
}
JSON
)
  gcloud alpha monitoring policies create --project="${PROJECT_ID}" \
    --notification-channels="${CHANNEL}" --policy="${POLICY}"

  # 5. p95 request latency above 5000 ms for 10 minutes (placeholder threshold)
  POLICY=$(cat <<JSON
{
  "displayName": "${SERVICE} p95 latency",
  "combiner": "OR",
  "conditions": [{
    "displayName": "p95 request latency",
    "conditionThreshold": {
      "filter": "resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"${SERVICE}\" AND metric.type=\"run.googleapis.com/request_latencies\"",
      "aggregations": [{"alignmentPeriod": "300s", "perSeriesAligner": "ALIGN_PERCENTILE_95"}],
      "comparison": "COMPARISON_GT",
      "thresholdValue": 5000,
      "duration": "600s"
    }
  }]
}
JSON
)
  gcloud alpha monitoring policies create --project="${PROJECT_ID}" \
    --notification-channels="${CHANNEL}" --policy="${POLICY}"

  # 6. OPTIONAL: an uptime check on /healthz (public on the worker, no bearer needed) and a policy
  #    on it. Uptime checks poll from several regions, so a 5 minute period means a request every
  #    1 to 2 minutes; that may keep the service from scaling to zero, which costs money and keeps
  #    instances warm, and it removes the cold start the latency policy would otherwise see. Skip
  #    this step if that is not wanted. (unverified flags)
  URL=$(gcloud run services describe "${SERVICE}" --project="${PROJECT_ID}" --region="${LOCATION}" \
    --format='value(status.url)')
  gcloud monitoring uptime create "${SERVICE} healthz" --project="${PROJECT_ID}" \
    --resource-type=uptime-url --resource-labels="host=${URL#https://},project_id=${PROJECT_ID}" \
    --protocol=https --path=/healthz --period=5
  gcloud monitoring uptime list-configs --project="${PROJECT_ID}" \
    --format='table(name,displayName)'
  # Set CHECK_ID to the id after /uptimeCheckConfigs/ for this check, then continue.
  : "${CHECK_ID:?set CHECK_ID first}"
  POLICY=$(cat <<JSON
{
  "displayName": "${SERVICE} healthz uptime",
  "combiner": "OR",
  "conditions": [{
    "displayName": "healthz check failing",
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
)
  gcloud alpha monitoring policies create --project="${PROJECT_ID}" \
    --notification-channels="${CHANNEL}" --policy="${POLICY}"
done
```

Step 6 needs a `CHECK_ID` for each worker's own uptime check, so run the loop one service at a time
(change the `for` line to name one service); it stops at the `CHECK_ID` guard until you set the
value, then run the rest from that line on. Unset `CHECK_ID` before the next service.

### Limits and unverified assumptions

- The workflow, its schedule and identity, the previous-verdict lookup, the retrain job, the
  Monitoring write and the alert policies have never run. The first scheduled or dry run is the first evidence.
- The scheduled check reads at most 200 runs of the last 24 hours; a read that hit that limit or the
  worker's deadline is marked truncated in the verdict.
- A check wakes both workers every 6 hours (a cold start of several seconds each) and reads the
  candidate worker's own empty database; real checks need traffic recorded into the lane.
- Reference backfill for a model version registered before references existed is not built (open).
- Weekly decay re-scoring (the design's section 5) is not part of this workflow.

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

- The worker's `/docs` and `/openapi.json` are public (the API shape is visible; data is not).
- The web image runs `next start` from the full workspace (about 1.9 GB), not a standalone build.
- Scale to zero means a cold start of several seconds on the first request.
- The SDK wheel is not in the web image (`make sdk-wheel` needs git), so Settings > SDK has no
  download. Pages that read local files (experiments, data quality, controls) have no data here
  and show their setup instructions.
- The model pair is `m-008af1ca3879`, trained on `step-features-v2`; its test split is development
  evidence and it is not promotable ([model pipeline](model-pipeline.md)). The calibration baked in
  is the registry's `calibration/calibration.json` (SHA-256
  `4e6fe572cbeaaaaf16811576ef38fc38e5c5e985fd216bd3007a30491ff9a3c8`, `blocks_promotion: true`,
  fitted on the validation split of `training-v3+71c4dd58`). It is not the
  [2026-12-04 calibration](model-evaluation/2026-12-04/README.md), which records
  `blocks_promotion: false` and must not be served; the build refuses it.
- The step-features-v5 pair from #146 is not in the registry yet, so the demo still serves the
  step-features-v2 pair. The images are built by hand; the workflow that builds them in CI
  ([Automatic deploys](#automatic-deploys)) has deployed the candidate lane once (2026-12-07), and
  nothing here is a required check.
- The database is one zonal `db-f1-micro` instance with the default daily backup.

## Cost and teardown

The main cost is the Cloud SQL instance (billed while it exists, even idle); Cloud Run scales to
zero. To stop paying, delete the instance and the services:

```sh
gcloud run services delete agentwatch-web --project=$P --region=$R
gcloud run services delete agentwatch-worker --project=$P --region=$R
gcloud sql instances delete agentwatch-db --project=$P
```

Deleting the instance deletes the run history and every account in it.
