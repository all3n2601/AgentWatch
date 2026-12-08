# Bootstrap a new Google Cloud project

[`deploy/gcp/bootstrap.sh`](../deploy/gcp/bootstrap.sh) creates the whole AgentWatch Cloud Run
environment in a **new** Google Cloud project: APIs, registries, service accounts and roles, Cloud
SQL, secrets, the first web and worker services, workload identity federation for GitHub Actions,
and the repository variables and secrets the workflows read. It is the from-scratch path (path B)
of the [deployment submission guide](deployment-submission.md#3-replicate-from-a-fresh-machine);
the [Cloud Run runbook](cloud-run-deployment.md) stays the reference for each piece.

**Status: written, never run against a fresh project.** It was written on 2026-12-07 from a
read-only discovery of the existing project `agentwatch-512815` (the source of truth for what a
complete environment contains) and the runbooks. What was checked: `bash -n`, `shellcheck` 0.11.0
(clean), a dry run with fake `gcloud`, `gh`, `openssl` and `curl` binaries that fail if called, and
19 tests against fakes that model the tools
([`deploy/gcp/tests/test_bootstrap.py`](../deploy/gcp/tests/test_bootstrap.py)). Every `gcloud`
and `gh` flag it uses was found in the local `--help` (gcloud 590.0.1, gh 2.102.0). Two REST calls
have not been run by anyone in this form: the Cloud SQL users insert and update, and the Monitoring
notification channel list (the channel create was run live through the same API on 2026-12-08 for
the existing project). Treat the first real run as the test.

## What it creates

The names are the ones the deploy and monitor drivers use (`deploy/model-deploy/run.py`,
`deploy/model-monitor/run.py`) and the existing project has.

| Stage | Resource | Name and settings |
|---|---|---|
| 1 | Project and billing (only with `CREATE_PROJECT=true`) | `PROJECT_ID`, linked to `BILLING_ACCOUNT` |
| 2 | APIs | Artifact Registry, Cloud Build, Cloud Resource Manager, Compute Engine, IAM, IAM Credentials, Logging, Monitoring, Cloud Run, Secret Manager, Service Usage, Cloud SQL Admin, Cloud Storage, Security Token Service |
| 3 | Artifact Registry | `agentwatch-images` (Docker), `agentwatch-models` (generic), in `REGION`, no cleanup policy |
| 3 | Cloud Build staging bucket | `gs://<project>_cloudbuild` (location `US`, uniform bucket-level access) |
| 4 | Service accounts | `agentwatch-run` (the services), `agentwatch-model-ci` (Model pipeline push), `agentwatch-model-deploy` (deploy workflow), `agentwatch-model-monitor` (drift and decay monitors) |
| 4 | Roles | see [Roles](#roles) |
| 5 | Cloud SQL | `agentwatch-db`: PostgreSQL 16, Enterprise edition, `db-f1-micro`, zonal, 10 GB HDD with auto-increase, daily backup at 08:00 UTC keeping 7, 7 days of transaction logs, public IP with no authorized networks, deletion protection off |
| 5 | Databases and users | `agentwatch` (user `agentwatch`), `agentwatch_candidate` (user `agentwatch_candidate`) |
| 5 | Secrets | `agentwatch-db-password`, `agentwatch-database-url`, `agentwatch-candidate-database-url` |
| 6 | Secrets | `agentwatch-worker-service-token`, `agentwatch-candidate-worker-service-token` |
| 7 | Images | `agentwatch-images/worker:bootstrap` ([`worker-bootstrap.yaml`](../deploy/cloudbuild/worker-bootstrap.yaml), no model), `agentwatch-images/web:latest` ([`web.yaml`](../deploy/cloudbuild/web.yaml)) |
| 7 | Cloud Run | `agentwatch-worker` and `agentwatch-web`: 1 CPU, 1 GiB, CPU boost, 0 to 2 instances, port 8080, concurrency 80, timeout 300 s, ingress all, `--allow-unauthenticated`, account `agentwatch-run`; the worker mounts `DATABASE_URL` and `AGENTWATCH_SERVICE_TOKEN` and connects to `agentwatch-db`; the web app gets `AGENTWATCH_API_URL` and `AGENTWATCH_WEB_PUBLIC_URL` |
| 8 | Workload identity | pool `github`, OIDC provider `github` (issuer `https://token.actions.githubusercontent.com`, mapping `google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref`, condition `assertion.repository=='<GITHUB_REPO>' && assertion.ref=='refs/heads/main'`) |
| 9 | GitHub variables | `GCP_PROJECT_ID`, `GCP_LOCATION`, `GCP_ARTIFACT_REPOSITORY`, `GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT`, `GCP_DEPLOY_SERVICE_ACCOUNT`, `GCP_MONITOR_SERVICE_ACCOUNT` |
| 9 | GitHub secrets | `AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION`, `AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE` (the same values as the two token secrets) |
| 10 | Monitoring (only with `MONITORING=true`) | email channel "AgentWatch alerts" (with `ALERT_EMAIL`), the alert policies and the dashboard of `deploy/monitoring/` when that folder exists; without it, the runbook's 5xx and p95 latency policies for the two workers and no dashboard |

What it deliberately does **not** create:

- **`agentwatch-worker-candidate`.** The deploy driver's candidate lane creates it when it is
  missing (and deletes it again if its first check fails), so the first candidate deploy makes it
  ([ADR 0028](adr/0028-two-lane-model-deploy.md)). Re-run the script afterwards: stage 7 then grants
  the monitor account `run.viewer` on it.
- **A model.** A new registry is empty, and `deploy/cloudbuild/worker.yaml` refuses to build without
  a model version, so the first production worker is built by `worker-bootstrap.yaml` with no model.
  It reports attribution model state `load_failed` and serves the rules verdict only, until the
  production lane deploys a champion. The production lane never creates its service and fails if it
  is missing, which is why the script creates it.
- **A web session secret.** The web app mounts no secret: sign-in sessions are the worker's, stored
  in the database. The existing `agentwatch-web` has two plain variables and no secret.
- **The Slack webhook**, **the first platform admin**, **uptime checks** and **the DVC remote**
  (the datasets are read from the existing public `gs://agentwatch-dvc` over HTTPS; nothing in this
  project writes to it).

### Roles

| Account | Role | On |
|---|---|---|
| `agentwatch-run` | `roles/cloudsql.client`, `roles/secretmanager.secretAccessor`, `roles/monitoring.viewer` | project |
| `agentwatch-model-ci` | `roles/artifactregistry.writer` | `agentwatch-models` |
| `agentwatch-model-deploy` | `roles/run.admin`, `roles/cloudbuild.builds.editor`, `roles/serviceusage.serviceUsageConsumer` | project |
| `agentwatch-model-deploy` | `roles/iam.serviceAccountUser` | `agentwatch-run` and the build account |
| `agentwatch-model-deploy` | `roles/artifactregistry.reader` / `roles/artifactregistry.writer` | `agentwatch-models` / `agentwatch-images` |
| `agentwatch-model-deploy` | `roles/storage.objectAdmin`, `roles/storage.legacyBucketReader` | `gs://<project>_cloudbuild` |
| `agentwatch-model-monitor` | `roles/monitoring.metricWriter` | project |
| `agentwatch-model-monitor` | `roles/artifactregistry.reader` | `agentwatch-models` |
| `agentwatch-model-monitor` | `roles/run.viewer` | `agentwatch-worker`, `agentwatch-worker-candidate` |
| build account (Compute Engine default, `<number>-compute@developer.gserviceaccount.com`) | `roles/cloudbuild.builds.builder` (project), `roles/artifactregistry.reader` (`agentwatch-models`), `roles/artifactregistry.writer` (`agentwatch-images`) | see below |
| `agentwatch-model-ci`, `agentwatch-model-deploy`, `agentwatch-model-monitor` | `roles/iam.workloadIdentityUser` for `principalSet://.../workloadIdentityPools/github/attribute.repository/<GITHUB_REPO>` | each account |

Every row except the build account matches the existing project (read on 2026-12-07). There, Cloud
Build runs as the Compute Engine default account, which holds the legacy project `roles/editor`
that older projects granted automatically. A new project may not get that grant, so the script
gives the build account the documented builder role and the two repositories instead; whether that
is enough for `worker.yaml`'s model download is **unverified**. The
[runbook's role notes](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07)
explain the deploy account's broad `run.admin` and the open follow-up to narrow it.

## Generated or supplied

| Value | Where it comes from |
|---|---|
| Database passwords (`agentwatch`, `agentwatch_candidate`) | generated: `openssl rand -hex 24` |
| `DATABASE_URL` secrets | composed from the generated password: `postgresql://<user>:<password>@/<database>?host=/cloudsql/<project>:<region>:agentwatch-db` |
| Service tokens (production and candidate) and the two GitHub deploy-check secrets | generated: `openssl rand -hex 24` (48 characters; the worker requires 16 or more) |
| `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL` | **the owner**: an incoming-webhook URL from your Slack workspace, `gh secret set AGENTWATCH_ALERT_SLACK_WEBHOOK_URL --repo <owner/name>` (paste at the prompt). Without it the workflows run and post nothing |
| Notification channel address | **the owner**: `ALERT_EMAIL` |
| First platform admin password | **the owner**, after the run ([First platform admin](cloud-run-deployment.md#first-platform-admin)) |
| Billing account | **the owner**: `BILLING_ACCOUNT`, or link one before the run |

How secrets are handled: generated values live only in shell variables that are never exported,
and reach `gcloud secrets create`, `gh secret set` and `curl` on stdin; the access token for the two
REST calls reaches `curl` on file descriptor 3. None is in a command line (so not in the process
list), a file or the output; the tests check all three against the fakes. `gcloud sql users create
--password` has no stdin form (checked with `--help`), so the database users are created through
the Cloud SQL Admin REST API instead, which avoids the brief process-list exposure the
[candidate database setup](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07)
accepts. A `DATABASE_URL` is composed with `printf` and braced variables: an unbraced `$VAR:text`
corrupted the candidate secret in zsh on 2026-12-07.

## Prerequisites

- `bash` (macOS `/bin/bash` 3.2 works), `gcloud`, `gh` (unless `SKIP_GITHUB=true`), `openssl`,
  `curl`, `python3` (only to read JSON responses) and `timeout` (optional; without it the external
  commands are not time-bounded and the script says so).
- `gcloud auth login` with an account that can create projects (for `CREATE_PROJECT=true`) or owns
  the project, and `gh auth login` with admin rights on the repository (variables and secrets).
- A billing account. Run from the repository root of a clean checkout of `main`: Cloud Build
  uploads the working tree (minus `.gitignore`d files).
- **Use your own fork** for `GITHUB_REPO`. The default, `all3n2601/AgentWatch`, already points at
  `agentwatch-512815`; stage 9 reads every variable and secret first and stops **before writing
  anything** when one already holds another value, unless `GITHUB_OVERWRITE=true`.

## Run it

Always in `bash`, never `zsh`, and dry-run first. A dry run prints every command (`+` changes
something, `?` is a read-only check), runs none and needs no credentials:

```sh
DRY_RUN=true PROJECT_ID=<new-project-id> GITHUB_REPO=<you>/AgentWatch bash deploy/gcp/bootstrap.sh
```

Then the real run, either into a project you created with billing linked:

```sh
PROJECT_ID=<new-project-id> GITHUB_REPO=<you>/AgentWatch bash deploy/gcp/bootstrap.sh
```

or letting the script create the project:

```sh
CREATE_PROJECT=true BILLING_ACCOUNT=<XXXXXX-XXXXXX-XXXXXX> PROJECT_ID=<new-project-id> \
  GITHUB_REPO=<you>/AgentWatch bash deploy/gcp/bootstrap.sh
```

Add `MONITORING=true ALERT_EMAIL=<address>` for stage 10. Other settings: `REGION` (default
`us-central1`), `SKIP_GITHUB=true`, and `CLOUDSDK_CORE_ACCOUNT=<email>` to pick a `gcloud`
account. `bash deploy/gcp/bootstrap.sh --help` prints the full list.

Every stage checks before it creates, so a run that stopped halfway can simply be run again. Two
cases are repaired rather than skipped: a database user whose `DATABASE_URL` secret is missing gets
a new password and a new secret version; a GitHub deploy-check secret that is missing is copied
from its Secret Manager secret. A service token that already exists is never regenerated. Expect
the first run to take a while: the Cloud SQL instance (several minutes) and two image builds
(the web image is about 1.9 GB).

The script refuses `PROJECT_ID=agentwatch-512815` unless `ALLOW_EXISTING=true`; with it, it only
adds what is missing. Note that on that project it would add the build-account roles above, which
the existing project does not have. It would also add `roles/monitoring.viewer` for `agentwatch-run`
(the Our stack page's Google Cloud panel); for the existing project the one grant alone is:

```sh
gcloud projects add-iam-policy-binding agentwatch-512815 --member="serviceAccount:agentwatch-run@agentwatch-512815.iam.gserviceaccount.com" --role=roles/monitoring.viewer --condition=None
```

## After the run

The summary prints the service URLs and these steps:

1. Wait a few minutes (IAM propagation made two monitor dry runs fail on 2026-12-07), then run the
   Model pipeline on `main` so the registry has a version: `gh workflow run model.yaml --ref main`.
2. Dry-run, then run, the candidate deploy; it creates `agentwatch-worker-candidate`
   ([Dry run and run](cloud-run-deployment.md#dry-run-and-run)). Re-run the bootstrap so the monitor
   account can read it.
3. The production lane deploys only an `attribution-champion` version. As committed, the pipeline
   produces a candidate that is not eligible, so production reports "no champion" and keeps the
   rules-only image; the existing project's champion was uploaded by hand
   ([gap a](deployment-submission.md#known-gaps-stated-first)).
4. Create the first platform admin with the one-off Cloud Run job
   ([First platform admin](cloud-run-deployment.md#first-platform-admin)), then sign in at the web URL.
5. Set the Slack webhook secret if you want messages.

## Verification checklist

None of this has been observed on a fresh project. After a real run, check:

- [ ] `gcloud services list --enabled --project=<id>` lists the stage 2 APIs.
- [ ] `gcloud artifacts repositories list --location=<region> --project=<id>` shows both
  repositories; `gcloud iam service-accounts list --project=<id>` shows the four accounts.
- [ ] `gcloud sql databases list --instance=agentwatch-db --project=<id>` shows `agentwatch` and
  `agentwatch_candidate`; `gcloud secrets list --project=<id>` shows the five secrets (names only;
  do not print values).
- [ ] `curl -s -o /dev/null -w '%{http_code}\n' <worker URL>/v1/runs` prints `401`, and the web URL
  redirects to `/login` (both services refuse anonymous use).
- [ ] The worker log shows the schema migration finishing (it migrates at start-up) and attribution
  model state `load_failed`; `GET /v1/live/attribution/model` with the production token reports it.
- [ ] `gcloud iam workload-identity-pools providers describe github --workload-identity-pool=github
  --location=global --project=<id> --format='value(attributeCondition)'` names your repository and
  `refs/heads/main`.
- [ ] `gh variable list --repo <you>/AgentWatch` shows the seven variables; `gh secret list` shows
  the two deploy-check tokens.
- [ ] A dry run of the deploy workflow, then of the monitor workflow, authenticates (after the IAM
  propagation wait).
- [ ] A re-run of the bootstrap prints `exists, skipped` for everything and changes nothing.

## Cost and teardown

The Cloud SQL instance bills while it exists, even idle; Cloud Run scales to zero, but the images
and the instance's storage and backups also cost a little. Nothing here runs an always-on instance
(`--min-instances=0`; uptime checks are not created, because they would keep the workers warm). For
a project made only for this, deleting the project removes everything:

```sh
gcloud projects delete <new-project-id>
```

To keep the project, mirror the [runbook's teardown](cloud-run-deployment.md#cost-and-teardown)
(the candidate service exists after its first deploy):

```sh
P=<new-project-id>; R=us-central1
gcloud run services delete agentwatch-web --project="${P}" --region="${R}"
gcloud run services delete agentwatch-worker --project="${P}" --region="${R}"
gcloud run services delete agentwatch-worker-candidate --project="${P}" --region="${R}"
gcloud sql instances delete agentwatch-db --project="${P}"
```

Deleting the instance deletes the run history and every account in it. Remove the repository
variables and secrets from your fork as well if you are done with it. Never run either block
against `agentwatch-512815`.

## How it relates to the runbooks

| Runbook section | Bootstrap stage |
|---|---|
| [Model CI one-time setup](model-ci.md#one-time-gcp-setup-you-run-these-nothing-here-ran-against-a-real-project) | 3 (models repository), 4 (`agentwatch-model-ci`), 8 (pool, provider), 9 (variables) |
| [Cloud Run build and deploy](cloud-run-deployment.md#build) | 7, with `worker-bootstrap.yaml` instead of `worker.yaml` (no model yet) and the two service secrets the deploy driver uses |
| [Deploy one-time setup](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07), steps 1 to 4 | 4, 8, 5 (candidate database, created with `gcloud sql databases create` like `agentwatch`; see below), 6 and 9 |
| [Monitor one-time setup](cloud-run-deployment.md#one-time-setup-for-the-monitor-the-owner-ran-these-on-2026-12-07) | 4, 7 (`run.viewer`), 8, 9 |
| [Service alert policies](cloud-run-deployment.md#service-alert-policies) | 10 |
| The base pieces created by hand on 2026-12-06 ([ADR 0027](adr/0027-cloud-run-demo-deployment.md)) | 2, 3, 4, 5, 7 |

**One difference to check on the first run:** the runbook has the candidate user create its own
database through `psql`, because a database made with `gcloud sql databases create` was expected
to be owned by `postgres`, and on PostgreSQL 16 an ordinary user cannot create tables in such a
database's `public` schema. The script instead creates both databases with `gcloud sql databases
create`, so it needs no `psql`, Cloud SQL proxy or temporary authorized network. The reason: the
existing `agentwatch` database, which the production worker migrated, is owned by
`cloudsqlsuperuser`, a role that users created through the Cloud SQL API belong to. Which owner
`gcloud sql databases create` gives on a new instance is **unverified**, so whether each worker can
migrate its database on first start is unverified too. If a worker's first start fails on a
permission error, drop that (empty) database and follow the runbook's `psql` step 3 with that
database's user.
