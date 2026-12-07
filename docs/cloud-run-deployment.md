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

The worker build downloads the model pair named by `_MODEL_VERSION` from the model registry and
refuses to build unless `candidates/classifier.txt`, `regressor.txt` and `preprocessing.json` match
the SHA-256 values the pair's own report records, and `calibration/calibration.json` matches
`_CALIBRATION_SHA256` and records `blocks_promotion: true`, and unless the version's `registration.json` agrees
with it, for the default `_LANE=candidate` (`deploy/cloudbuild/verify_model.py --lane`). The
worker labels predictions from that file, so the pin is what keeps the demo from presenting the
pair as promoted. To build
locally, put the pair under `./model/candidates` and `./model/calibration` (git-ignored) and run
`docker build -f deploy/docker/worker.Dockerfile .`.

## Deploy

```sh
P=agentwatch-512815; R=us-central1
gcloud run deploy agentwatch-worker --project=$P --region=$R \
  --image=$R-docker.pkg.dev/$P/agentwatch-images/worker:latest \
  --service-account=agentwatch-run@$P.iam.gserviceaccount.com \
  --add-cloudsql-instances=$P:$R:agentwatch-db \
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
  --set-cloudsql-instances=$P:$R:agentwatch-db \
  --set-secrets=DATABASE_URL=agentwatch-database-url:latest,AGENTWATCH_ADMIN_PASSWORD=agentwatch-admin-password:latest \
  --command=python --args=-m,agentwatch_worker.identity_cli,create-admin,--email,<email> \
  --max-retries=0
gcloud run jobs execute agentwatch-create-admin --project=$P --region=$R --wait
gcloud run jobs delete agentwatch-create-admin --project=$P --region=$R
gcloud secrets delete agentwatch-admin-password --project=$P
```

There is no command to reset the last admin's password when no admin session is left; see the
[enterprise accounts runbook](enterprise-accounts.md).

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
  step-features-v2 pair. The images are built by hand, not by CI, and nothing here is a required
  check.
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
