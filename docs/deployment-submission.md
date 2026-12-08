# Deployment submission guide

This is the course submission document for the model deployment assignment
(`Deployment_pipeline.pdf`): what is deployed and where, how to replicate it from a fresh machine,
how to verify it with an inference call, how monitoring and retraining work, and an honest list of
what is and is not verified. It points to the runbooks for the long owner-run command blocks
instead of copying them: [Cloud Run deployment](cloud-run-deployment.md) and
[Model CI](model-ci.md).

Facts here come from the repository, its runbooks, the ADRs and the GitHub Actions run history as
read on 2026-12-07, and updated with the live runs of 2026-12-07 and 2026-12-08 (each named by its
run id). Where something was not run, the text says so. No secret value appears in
this document, and none should be pasted into a shell history, a commit or a log.

**Contents.** [1 Summary and requirement map](#1-summary-and-requirement-map) |
[2 Architecture](#2-architecture-in-one-picture) |
[3 Replicate from a fresh machine](#3-replicate-from-a-fresh-machine) |
[4 Verify with inference](#4-verify-the-deployment-with-inference) |
[5 Monitoring and retraining](#5-monitoring-and-retraining-operations) |
[6 Environment configuration files](#6-environment-configuration-files) |
[Appendix: video outline](#appendix-video-outline)

## 1 Summary and requirement map

**Cloud, not edge.** The model is served on Google Cloud Platform (project `agentwatch-512815`,
region `us-central1`) by **Cloud Run** (the ingestion worker that loads and scores with the model),
built with **Cloud Build**, stored in **Artifact Registry** (a generic-format models repository and
a Docker images repository), with **Cloud SQL** (PostgreSQL 16) for run history, **Secret Manager**
for secrets and **Cloud Monitoring** for custom drift metrics. Orchestration is **GitHub Actions**.
GKE, Cloud Functions, Vertex AI, Helm and Terraform are not used: `deploy/helm/` and
`deploy/terraform/` hold only README placeholders. The choice is in
[ADR 0027](adr/0027-cloud-run-demo-deployment.md) and
[ADR 0028](adr/0028-two-lane-model-deploy.md). The edge sections of the assignment (4, 8.3) do not
apply.

Two model lanes run side by side:

| Lane | Cloud Run service | Registry package | Serves | Model today |
|---|---|---|---|---|
| Production | `agentwatch-worker` | `attribution-champion` | `ready_promoted` (build refuses an ineligible pair) | `m-a44672268ac2`, step-features-v5, 57 inputs |
| Candidate | `agentwatch-worker-candidate` | `attribution-candidate` | `ready_not_promoted` | `m-008af1ca3879`, step-features-v2, 18 inputs, pinned |

### Known gaps, stated first

Read these before the table. None is hidden below.

- **(a) Retraining does not pull new data.** The Model pipeline retrains from the DVC-pinned
  dataset (`pipelines/model/run_pipeline.sh` pulls a fixed release and checks the split's SHA-256),
  so it is reproducible by design and a retrain reproduces the same model. "Pull new data" means a
  new dataset version has to be recorded and committed first. What is automated is the trigger
  path, not an improved model. As committed, that pipeline produces the step-features-v2 candidate
  `m-008af1ca3879` (not eligible); the step-features-v5 champion was uploaded to the registry by
  hand, so a CI retrain today cannot produce a new champion. (Read from `run_pipeline.sh` and the
  runbook; not re-run by me.)
- **(b) "Deploy only if better than the serving champion" is enforced at push time (#160, merged
  as `b2d8d1a8`), but only its first read of the registry ran live.** MLflow's database does not
  outlive a CI run, so the Model pipeline now reads the registry's current champion and promotes an
  eligible model only if it is at least as good ([Model CI](model-ci.md#what-gets-pushed)). Live,
  Model pipeline run
  [47948240221](https://github.com/all3n2601/AgentWatch/actions/runs/47948240221) (a push, the
  merge of #160) read the real champion `m-a44672268ac2` (`CHAMPION_MODE: found`) and ran the
  decision step with `--current-champion`; the CI model is not eligible today, so nothing was
  promoted and the run succeeded. **Not exercised:** the promotion branch (an eligible model scored
  on the same dataset and split as the champion), and the `none`, `unknown` and `not_read` paths on
  GitHub. The registry read is a shell implementation in `model.yaml` that duplicates the deploy
  driver's Python logic (follow-up: move it into a tested `ci_report read-champion`). At deploy
  time the rule is still "newest version in the package"
  ([ADR 0028](adr/0028-two-lane-model-deploy.md)).
- **(c) The decay (F1) re-score is scheduled but has no real verdict.** The code
  (`pipelines/model/src/agentwatch_model/decay_rescore.py`, thresholds in `decay-v1.toml`, merged in
  #158) runs from `monitor-decay.yaml` (merged in #162, Mondays 05:23 UTC). It was dispatched once
  as a dry run on `main`: run
  [47953630198](https://github.com/all3n2601/AgentWatch/actions/runs/47953630198) succeeded
  (signed in as the monitor service account, read the serving model, downloaded the champion,
  pulled the public DVC data, ran the re-score and uploaded `decay-verdict-dry-run`). The verdict
  was `no_new_evidence` (no newer labelled evidence exists) and the retrain job was skipped. The
  schedule itself is not yet observed to have fired; an `ok` or `breach` decay verdict has never
  been produced and no decay metric has been published. Live traffic has no labels, so no F1 is
  reported on it.
- **(d) Alert policies have an email channel, but delivery is unverified.** Five Cloud Monitoring
  alert policies exist: 5xx rate and p95 latency for each of `agentwatch-worker` and
  `agentwatch-worker-candidate` (thresholds are unmeasured placeholders), and "agentwatch production
  drift: features breaching" (`breached_features` above 0 on the production lane). An email channel
  "AgentWatch alerts" was created on 2026-12-08 through the Cloud Monitoring REST API and attached to
  all five (confirmed with `gcloud monitoring policies list`: each has one enabled channel). **No
  alert has ever fired, so no notification has been delivered**; the optional uptime checks were
  not created. Slack is the only notification path that has run. The configuration is in
  [`deploy/monitoring/`](../deploy/monitoring/README.md).
- **(e) The Cloud Monitoring dashboard exists, but its drift charts hold only demo data.** The
  dashboard "AgentWatch model monitoring" (six charts: drift `psi_max`, `breached_features` and
  `rows` by lane; request counts of both workers; production request latency) was created on
  2026-12-08. Its drift charts show only the synthetic-demo and manual monitor runs so far; the
  candidate-lane `breach` in them is demo data.
- **(f) Drift detection was exercised end to end only on the candidate service with a labelled
  synthetic feed**, not on real traffic: baseline `ok` (run
  [47941131784](https://github.com/all3n2601/AgentWatch/actions/runs/47941131784)), then `breach`
  with retraining dispatched (run
  [47941597268](https://github.com/all3n2601/AgentWatch/actions/runs/47941597268)), which
  dispatched `model.yaml` with `GITHUB_TOKEN` and started Model pipeline run
  [47941812469](https://github.com/all3n2601/AgentWatch/actions/runs/47941812469).
- **(g) The production lane serves the step-features-v5 champion `m-a44672268ac2`** (deploy run
  [47909004663](https://github.com/all3n2601/AgentWatch/actions/runs/47909004663), rebuild
  [47927476889](https://github.com/all3n2601/AgentWatch/actions/runs/47927476889)). Its drift
  reference exists, but no live traffic has reached it, so its real verdicts are `insufficient_data`.
- **(h) The bootstrap script for a new GCP project is written, but has never run against a fresh
  project.** [`deploy/gcp/bootstrap.sh`](../deploy/gcp/bootstrap.sh)
  ([GCP project bootstrap](gcp-bootstrap.md)) creates the APIs, registries, service accounts and
  roles, Cloud SQL, secrets, the first web and worker services, workload identity and the GitHub
  variables and secrets, from a read-only discovery of `agentwatch-512815` on 2026-12-07 (the base
  pieces there were created by hand on 2026-12-06, [ADR 0027](adr/0027-cloud-run-demo-deployment.md)).
  It was checked only by a dry run, `shellcheck` and tests against fake `gcloud`, `gh`, `openssl`
  and `curl`; its two REST calls and the build account's roles are unverified. So replication
  means operating the existing project (path A in step 3), or running the bootstrap in your own
  project (path B), which nobody has done from zero.
- **(i) The video is not recorded.** Appendix A is the shot list.
- **(j) An automatic redeploy of a new model version has not happened, and the redeploy after a
  retrain is fixed but unverified live.** The automatic Deploy model run after the Model pipeline
  was observed for pushes (runs 47941078179 and 47949210766, both lanes skipped because nothing new
  existed). Found live: the pipeline run a drift `breach` dispatched with `GITHUB_TOKEN`
  (47941812469) did not start Deploy model, because GitHub does not fire `workflow_run` for runs a
  `GITHUB_TOKEN` creates. Fixed by #163 (merged as `418cc927`); not yet exercised on GitHub (it
  needs a real retrain). See row 3.3 and
  [how retraining and the deploy chain work](#how-retraining-and-the-deploy-chain-work).

- **(k) The web app's deploy is automated in the repository but has never run.**
  `.github/workflows/deploy-web.yaml` and `deploy/web-deploy/` bring `agentwatch-web` under the same
  checked, reversible pattern as the workers ([ADR 0030](adr/0030-web-deploy-workflow.md),
  [runbook](cloud-run-deployment.md#automatic-web-deploys)), so the web app is now covered by CI/CD
  on paper. No GitHub run exists, and `agentwatch-web` still serves revision
  `agentwatch-web-00003-t5t` (built by hand on 2026-12-06) without the admin console, logo and
  fixes merged since. Verified so far: unit tests with a stubbed `gcloud`, HTTP and clock, and
  `actionlint`. Not verified: the build's report of the image digest, the labels on this service,
  the check against the new code, a rollback, and the job and build time limits. Its check covers
  the sign-in page and the auth redirect only, not a signed-in page or the worker connection.

### Requirement map

Status words: `done and verified live (date, run id)`, `done, not verified live`, `partly`,
`not done`. "Verified live" means a recorded GitHub Actions run against the real project.

| Requirement | How it is met | Where | Status |
|---|---|---|---|
| **3.1** State cloud vs edge and the provider and service | Cloud. GCP: Cloud Run (worker) plus Cloud Build, Artifact Registry, Cloud SQL, Secret Manager, Cloud Monitoring | [Summary above](#1-summary-and-requirement-map), [ADR 0027](adr/0027-cloud-run-demo-deployment.md), [Cloud Run runbook](cloud-run-deployment.md) | done and verified live (2026-12-07, candidate run 47784179033, production run 47909004663) |
| **3.2a** Script pulls the latest model from the registry | `decide.py` picks the newest version in the lane's package; `deploy/cloudbuild/worker.yaml` downloads it and `verify_model.py` hash-checks it before building | `deploy/model-deploy/decide.py`, `deploy/cloudbuild/worker.yaml`, `deploy/cloudbuild/verify_model.py`, [two lanes](cloud-run-deployment.md#the-two-lanes) | done and verified live (2026-12-07, runs 47784179033 and 47909004663) |
| **3.2b** Script deploys or updates the model on the service | `deploy-model.yaml` runs `run.py`: Cloud Build image, tagged no-traffic Cloud Run revision, check the revision, move traffic, check again, return traffic on failure. `deploy-web.yaml` does the same for the web service with its own driver, checking the sign-in page and the auth redirect | `.github/workflows/deploy-model.yaml`, `deploy/model-deploy/run.py`, [Automatic deploys](cloud-run-deployment.md#automatic-deploys); the web app: `.github/workflows/deploy-web.yaml`, `deploy/web-deploy/run.py`, [Automatic web deploys](cloud-run-deployment.md#automatic-web-deploys) | Worker lanes: done and verified live (2026-12-07, runs 47784179033 candidate, 47909004663 production, rebuilds 47926478669 and 47927476889). Not observed: a failed check after a traffic move and the return to the previous revision. **Web app: done, not verified live.** `deploy-web.yaml` follows the same pattern for `agentwatch-web` (checked no-traffic revision, traffic by name, rollback by name) and has never run on GitHub (gap k) |
| **3.2c** Script monitors and logs the deployment status | Job summary, `model-deploy-<lane>-<run id>` artifact (`result.json`, `summary.md`, `slack.json`), revision labels, Slack message, Cloud Logging | [Read a result](cloud-run-deployment.md#read-a-result) | done and verified live (2026-12-07, run 47941078179 wrote the artifacts and its Slack step succeeded) |
| **3.3** Repository connection that redeploys on new model versions | Push to `main` touching model code starts `model.yaml`; its successful completion starts `deploy-model.yaml` through `workflow_run` | `.github/workflows/model.yaml`, `.github/workflows/deploy-model.yaml`, [What triggers it](cloud-run-deployment.md#what-triggers-it) | partly. Automatic deploy after the Model pipeline observed twice for pushes: pipeline run 47940367418 started Deploy model run 47941078179, and pipeline run 47948240221 (merge of #160) started 47949210766, both through `workflow_run`; each skipped both lanes (production: newest `m-a44672268ac2` already serving; candidate: pinned to `m-008af1ca3879`). Earlier `workflow_run` deploy runs for pull-request and non-`main` pipeline runs were skipped by design (47930950898, 47935111731). A new version deployed automatically through this chain has not happened. Redeploy after a retrain the monitor dispatched: found not firing (run 47941812469), fixed by #163, unverified live. **Web app:** a push to `main` that changes the web image starts `deploy-web.yaml` (path list in [Automatic web deploys](cloud-run-deployment.md#automatic-web-deploys)); it has never run, so that connection is configured and tested against stubs only (gap k) |
| **3.4** Detailed replication steps: setup, running scripts, verifying with inference | Sections [3](#3-replicate-from-a-fresh-machine) and [4](#4-verify-the-deployment-with-inference) of this document | this file | partly. Written from the runbooks. The inference script (`verify_inference.py`, extracted from section 4) ran against the **deployed candidate service** on 2026-12-08: verified live (see [4.3](#43-what-i-ran-while-writing-this-guide-and-what-i-did-not)); the production form was not run. Nobody has followed the guide on a clean machine |
| **5.1** Monitor decay and data shift over time | Input drift: scheduled `monitor-model.yaml`, PSI per input, Cloud Monitoring metrics. Decay: `decay_rescore.py` on newer labelled evidence | `.github/workflows/monitor-model.yaml`, `deploy/model-monitor/`, `pipelines/model/src/agentwatch_model/decay_rescore.py`, [Monitoring](cloud-run-deployment.md#monitoring), [ADR 0029](adr/0029-model-drift-monitoring.md) | partly. Drift: done and verified live on a synthetic feed (2026-12-07, runs 47941131784 and 47941597268). Decay: scheduled (Mondays 05:23 UTC, #162) and dispatched once as a dry run (run 47953630198, `no_new_evidence`); neither schedule (the 6-hourly drift check, the weekly decay check) is yet observed to have fired, and no real `ok` or `breach` decay verdict exists (gap c, [verification checks](#verification-checks-still-to-run)) |
| **5.2** Detect data shift against the training distribution | Live feature rows binned by the worker (`POST /v1/live/drift`), compared with the model's training reference (`attribution-reference` package) by population stability index | `deploy/model-monitor/decide.py`, `pipelines/model/src/agentwatch_model/reference_stats.py`, `services/worker/src/agentwatch_worker/drift.py` | done and verified live on a synthetic feed (2026-12-07, runs 47941131784 `ok`, 47941597268 `breach`); not on real traffic (gaps f, g) |
| **5.3** Thresholds that trigger retraining | `drift-v1.toml` (PSI warn 0.10, breach 0.25, 3 breaching inputs, at least 500 steps from 10 runs); a production `breach` dispatches the Model pipeline. A decay `breach` (`decay-v1.toml`, 0.05 macro F1 drop) takes the same path through its own job in `monitor-decay.yaml` | `deploy/model-monitor/drift-v1.toml`, `deploy/model-monitor/retrain.py`, [Retraining](cloud-run-deployment.md#retraining) | partly. Drift trigger verified live from the candidate lane with `retrain_on_candidate` (2026-12-07, run 47941597268: retrain decision `trigger=true`, `model.yaml` dispatched, Model pipeline run 47941812469 completed success). The production-lane trigger has not fired (no traffic). The decay threshold is wired but has never judged a real verdict, so its trigger has not fired |
| **5.4** Automated retraining pipeline: pull data, train, validate, deploy if better, else keep | `model.yaml`: pull the pinned dataset, rebuild the split (hash-checked), train, calibrate, bias-check, reference stats, register; `deploy-model.yaml` deploys what was pushed | `.github/workflows/model.yaml`, `pipelines/model/run_pipeline.sh`, [Model CI](model-ci.md) | partly. Pipeline ran live (2026-12-07, runs 47941812469 and, on a push, 47948240221, both success). The champion rule (#160) read the real champion in run 47948240221 and promoted nothing because the CI model is not eligible; its promotion branch has not run (gap b). Not met: new data (gap a), a redeploy after the retrain verified live (gap j). Eligibility gates and the champion rule decide what is pushed to the champion package |
| **5.5** Notifications when retraining triggers or a model deploys | Slack incoming webhook: drift verdict changes, retrain dispatched, deploy outcomes, pipeline verdict, failures | `deploy/model-monitor/alert.py`, `deploy/model-monitor/retrain.py`, `deploy/model-deploy/run.py`, [Slack alerts](model-ci.md#slack-alerts) | done and verified live for Slack (2026-12-07: "Alert Slack with the drift verdict" and "Tell Slack that retraining was dispatched" succeeded in run 47941597268; the deploy Slack step succeeded in run 47941078179). Email from the Cloud Monitoring alert policies: five policies exist with an email channel attached (2026-12-08), but none has ever fired, so delivery is unverified (gap d) |
| **6.1** Deployment scripts | `deploy/model-deploy/{run,decide,smoke}.py`, `deploy/cloudbuild/{worker.yaml,web.yaml,verify_model.py}`, the workflow | listed in [section 6](#6-environment-configuration-files) | done and verified live (2026-12-07, runs 47784179033, 47909004663) |
| **6.2** Connection between repository and deployment environment | Workflows with workload identity federation (no key file), restricted to this repository on `main` | `.github/workflows/{model,deploy-model,deploy-web,monitor-model}.yaml`, [one-time setup](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07) | partly (as 3.3) |
| **6.3** Monitoring and retraining scripts | `deploy/model-monitor/{run,decide,alert,registry,retrain,publish_metrics,decay}.py`, `redeploy-after-retrain.sh`, `drift-v1.toml`, `deploy/diagnostics/demo_drift.py` | [section 5](#5-monitoring-and-retraining-operations) | done and verified live on a synthetic feed (2026-12-07, runs 47941131784, 47941597268). `decay.py` ran in the decay dry run 47953630198; `redeploy-after-retrain.sh` (#163) has run only against a fake `gh` |
| **6.4** Environment configuration files | Dockerfiles, Cloud Build configs, Compose file, `.env.example`, workflows. No Kubernetes or Terraform | [section 6](#6-environment-configuration-files) | partly. The alert policies and the dashboard are committed as JSON in [`deploy/monitoring/`](../deploy/monitoring/README.md) (created from those files on 2026-12-08). Cloud Run is configured by `gcloud` commands in the runbooks, not by a declarative file, and the project bootstrap is scripted in `deploy/gcp/bootstrap.sh`, which has never run against a fresh project (gap h) |
| **6.5** Logs and monitoring after deployment | Cloud Run request logs in Cloud Logging, job summaries and artifacts, revision labels, three custom metrics (`psi_max`, `breached_features`, `rows`), Slack | [Read a result](cloud-run-deployment.md#read-a-result), [Verdicts](cloud-run-deployment.md#verdicts) | partly. `rows` was read back from the Monitoring API (2026-12-07, run 47928714475); the metric-publish step succeeded in the later runs. The dashboard "AgentWatch model monitoring" exists (2026-12-08) but its drift charts show only demo and manual runs (gap e); five alert policies exist with an email channel attached, none has fired, delivery unverified (gap d) |
| **7** Video from a fresh machine, 5 to 10 minutes | [Appendix A](#appendix-video-outline) is the shot list | this file | not done |
| **8.1** Correctness and completeness, automated without manual intervention | Deploys, drift checks and the retrain dispatch run from workflows. The one-time IAM and secret setup is owner-run by hand | [one-time setup](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07) | partly (gaps a, b, h) |
| **8.2** Documentation and replication steps | This file, the runbooks and [`deploy/monitoring/README.md`](../deploy/monitoring/README.md) | this file | partly (as 3.4) |
| **8.3** Edge optimisation | Not applicable: cloud deployment | n/a | not applicable |
| **8.4** Automated CI/CD on new model versions | See 3.3. The web app, which is not a model, also has a push-triggered, checked deploy (`deploy-web.yaml`), so no deployed service is left outside CI/CD by design | see 3.3 | partly (the web workflow has never run; gap k) |
| **8.5** Logging and monitoring | See 6.5: logs, job summaries, custom metrics, a dashboard, five alert policies with an email channel | see 6.5 | partly (dashboard drift charts hold demo data only; alert delivery unverified) |
| **8.6** Monitoring for decay or shift, automatic retrain and redeploy | See 5.1 to 5.4. After the dispatched retrain (run 47941812469) no Deploy model run started, found live; #163 now has the retrain job dispatch the deploy itself, unverified until the next real retrain (see [section 5](#how-retraining-and-the-deploy-chain-work)) | see 5.x | partly |
| **8.7** Video demonstration | See 7 | see 7 | not done |

## 2 Architecture in one picture

```text
 GitHub repository all3n2601/AgentWatch
 push to main (model code, data pointers, uv.lock)      manual dispatch
        |                                                    |
        v                                                    v
 +--------------------- Model pipeline (model.yaml) -------------------------+
 | pull pinned dataset -> rebuild split (hash-checked) -> train -> calibrate |
 | -> bias check -> training reference stats -> register (MLflow, per run)   |
 +-------------------------------+--------------------------------------------+
                                 | gcloud artifacts generic upload (workload identity, main only)
                                 v
 +-------- Artifact Registry  agentwatch-models  (us-central1, generic) -------+
 |  attribution-candidate   every evaluated model        m-<12 hex> versions   |
 |  attribution-champion    only an eligible model                             |
 |  attribution-reference   training bins, same version as the model           |
 +-------------------------------+--------------------------------------------+
                                 | workflow_run (success on main) or manual dispatch
                                 v
 +-------------- Deploy model (deploy-model.yaml, one job per lane) ----------+
 | decide version -> Cloud Build (fetch, verify_model.py, docker build)       |
 | -> deploy tagged revision with no traffic -> check it -> move traffic      |
 | -> check again -> roll back traffic on failure -> job summary, Slack       |
 +---------------+-------------------------------------------+----------------+
                 v                                           v
   Cloud Run  agentwatch-worker                 Cloud Run  agentwatch-worker-candidate
   production lane, ready_promoted              candidate lane, ready_not_promoted
   DB secret agentwatch-database-url            DB secret agentwatch-candidate-database-url
                 ^                                           ^
                 | POST /v1/live/drift (service token, counts only)
 +---------------+-------------------------------------------+----------------+
 | Monitor model (monitor-model.yaml), every 6 h and by hand                  |
 | read serving version -> fetch reference -> count live steps -> PSI verdict |
 | (ok / warn / breach / insufficient_data / no_reference)                    |
 +-----+--------------------------+--------------------------+---------------+
       v                          v                          v
 Cloud Monitoring           Slack incoming webhook     retrain job: on a breach,
 custom.googleapis.com/     (verdict changes, daily    gh workflow run model.yaml
 agentwatch/drift/*         while warn or breach)      --ref main  (once per 24 h)
                                                         |
                                                         +--> back to Model pipeline
```

The web app has its own, separate deploy (it has never run, gap k):

```text
 push to main touching apps/web, packages/ui, packages/sdk-typescript, lock files,
 the web Dockerfile or build config, deploy/web-deploy, or the workflow     manual dispatch
        |                                                                   (dry_run, force)
        v
 +-------------- Deploy web (deploy-web.yaml, one job) ----------------------+
 | read git-sha of the serving revision -> skip if it is this commit          |
 | -> Cloud Build (web.yaml, tag = commit) -> deploy tagged revision, no      |
 | traffic -> GET /login 200, GET / 200 (landing), GET /runs 307 to /login    |
 | on the tagged URL                                                          |
 | -> move traffic by revision name -> check the service URL -> roll back by  |
 | name on failure -> job summary, artifact, Slack                            |
 +-------------------------------+--------------------------------------------+
                                 v
                    Cloud Run  agentwatch-web  (existing service, never created)
```

Project `agentwatch-512815`, region `us-central1`. Services: `agentwatch-worker`,
`agentwatch-worker-candidate`, `agentwatch-web` (the web app: still revision
`agentwatch-web-00003-t5t` from the by-hand deploy of 2026-12-06; the model deploys never touch it
and `deploy-web.yaml` has not yet deployed to it). Cloud
SQL instance `agentwatch-db`. Docker repository `agentwatch-images`, models repository
`agentwatch-models`. Identities (all keyless through the workload identity pool `github`):
`agentwatch-model-ci` (push to the registry), `agentwatch-model-deploy` (build and deploy, for the worker lanes and the web app),
`agentwatch-model-monitor` (read services and the registry, write metrics); the services run as
`agentwatch-run`. Decisions: [ADR 0013](adr/0013-model-ci-and-gcp-artifact-registry.md),
[0027](adr/0027-cloud-run-demo-deployment.md), [0028](adr/0028-two-lane-model-deploy.md),
[0029](adr/0029-model-drift-monitoring.md), [0030](adr/0030-web-deploy-workflow.md).

## 3 Replicate from a fresh machine

Two paths. **Path A (recommended, the one a grader can follow):** operate the existing deployment
in `agentwatch-512815`. It needs the owner to give you access (below) and nothing else; the cloud
work runs in GitHub Actions, so your machine needs only `git`, `gh` and, for verification,
`gcloud`. **Path B:** stand it up in your own project with the
[bootstrap script](gcp-bootstrap.md), which has never run against a fresh project (gap h).

None of the commands in this section were run on a clean machine by me. The workflow runs they
trigger were run by the owner on 2026-12-07 (see the requirement map).

### Step 1. Install the prerequisites (macOS or Linux)

| Tool | Why | macOS | Linux |
|---|---|---|---|
| git | clone the repository | `brew install git` | `sudo apt-get install -y git` |
| gh (GitHub CLI) | dispatch and watch workflows | `brew install gh` | [cli.github.com install steps](https://github.com/cli/cli/blob/trunk/docs/install_linux.md) |
| gcloud SDK | read services, secrets and the registry | `brew install --cask gcloud-cli` (check the current cask name) | [cloud.google.com/sdk/docs/install](https://cloud.google.com/sdk/docs/install) |
| uv | provides Python 3.13 and runs the scripts | `brew install uv` | `curl -LsSf https://astral.sh/uv/install.sh \| sh` |
| Docker | only to build images or run local Postgres | Docker Desktop | Docker Engine |

CI pins uv 0.13.1; a newer uv should read the same lockfile (not tested by me). Python 3.13 comes
from uv, so there is nothing to install by hand:

```sh
uv python install 3.13
git --version && gh --version && gcloud --version | head -1 && uv --version
```

You should see a version line for each tool. Docker is needed only for step 4's local alternative
and for the local rehearsal in section 4.

### Step 2. Clone and authenticate

```sh
git clone https://github.com/all3n2601/AgentWatch.git
cd AgentWatch
gh auth login                       # choose GitHub.com, HTTPS, log in with the browser
gcloud auth login                   # browser sign-in with the account the owner granted
gcloud config set project agentwatch-512815
gh auth status                      # expect: Logged in to github.com
gcloud config get-value project     # expect: agentwatch-512815
gh workflow list                    # expect: Deploy model, Model pipeline, Monitor model (and CI)
```

Clone into a folder whose path has no spaces: `make` targets that call the data tooling failed in
a checkout under a path containing a space.

Access the owner must grant for path A: GitHub write access to `all3n2601/AgentWatch` (running a
workflow needs it), and on the GCP project at least `roles/run.viewer`,
`roles/artifactregistry.reader` and, for step 4's token, `roles/secretmanager.secretAccessor` on the
two service-token secrets. The workflows themselves run with their own service accounts, so you
need no deploy rights on GCP.

### Step 3. The one-time GCP and GitHub setup

On the existing project this was done on 2026-12-07 and **you do not repeat it** (path A). Check
that it is in place, names only:

```sh
gh variable list
gh secret list
```

You should see these names. The workflows read nothing else (derived from `vars.` and `secrets.`
in the three workflows):

| Kind | Name | Read by |
|---|---|---|
| Variable | `GCP_PROJECT_ID`, `GCP_LOCATION`, `GCP_WORKLOAD_IDENTITY_PROVIDER` | all three workflows |
| Variable | `GCP_ARTIFACT_REPOSITORY`, `GCP_SERVICE_ACCOUNT` | Model pipeline (push to the registry) |
| Variable | `GCP_DEPLOY_SERVICE_ACCOUNT` | Deploy model |
| Variable | `GCP_MONITOR_SERVICE_ACCOUNT` | Monitor model |
| Secret | `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL` | all three (without it they run and post nothing) |
| Secret | `AGENTWATCH_DEPLOY_CHECK_TOKEN_CANDIDATE`, `AGENTWATCH_DEPLOY_CHECK_TOKEN_PRODUCTION` | Deploy model (the model check) and Monitor model (the drift route); the same values as the two Secret Manager service-token secrets |

`gh secret list` shows names only. GCP-side objects the setup created: service accounts
`agentwatch-model-ci`, `agentwatch-model-deploy`, `agentwatch-model-monitor`, `agentwatch-run`;
workload identity pool `github` with a condition that admits only this repository on
`refs/heads/main`; Secret Manager secrets `agentwatch-db-password`, `agentwatch-database-url`,
`agentwatch-candidate-database-url`, `agentwatch-worker-service-token` and
`agentwatch-candidate-worker-service-token`; Cloud SQL `agentwatch-db` with databases `agentwatch`
and `agentwatch_candidate`.

For **path B**, run the [GCP project bootstrap](gcp-bootstrap.md) in bash, dry run first, with
your own fork as `GITHUB_REPO` (stage 9 refuses to re-point a repository that already holds other
values):

```sh
DRY_RUN=true PROJECT_ID=<new-project-id> GITHUB_REPO=<you>/AgentWatch bash deploy/gcp/bootstrap.sh
PROJECT_ID=<new-project-id> GITHUB_REPO=<you>/AgentWatch bash deploy/gcp/bootstrap.sh
```

It covers steps 1 to 5 below in one idempotent script (it has never run against a fresh project,
gap h) and prints the remaining manual steps: the first Model pipeline run, the first candidate
deploy, the first platform admin and the Slack webhook secret. The steps are kept here as the map
from the script to the runbooks:

1. The base pieces (bootstrap stages 1 to 7): a project with billing; the APIs; the Cloud SQL
   instance and `agentwatch` database; the `agentwatch-images` Docker repository; the
   `agentwatch-run` service account with `cloudsql.client` and `secretmanager.secretAccessor`; the
   secrets `agentwatch-db-password` and `agentwatch-database-url`. The names and shapes are in the
   [runbook table](cloud-run-deployment.md) and [ADR 0027](adr/0027-cloud-run-demo-deployment.md).
2. [Model CI one-time setup](model-ci.md#one-time-gcp-setup-you-run-these-nothing-here-ran-against-a-real-project):
   the models repository, `agentwatch-model-ci`, the workload identity pool and provider, and the
   variables. Then [Slack alerts](model-ci.md#slack-alerts) for the webhook secret.
3. [Cloud Run one-time setup](cloud-run-deployment.md#one-time-setup-the-owner-runs-these-run-against-the-real-project-on-2026-12-07):
   the deploy service account, the candidate database, both service tokens and their GitHub
   secrets.
4. The first worker by hand: [Build and Deploy](cloud-run-deployment.md#build) (the production
   service must exist; the deploy workflow never creates it).
5. [Monitor setup](cloud-run-deployment.md#one-time-setup-for-the-monitor-the-owner-ran-these-on-2026-12-07)
   (wait a few minutes after the workload identity binding before the first run: IAM propagation
   made the first two dry runs fail on 2026-12-07).
6. Push the model once so the registry has packages: run the Model pipeline (step 4).

Do not change `AGENTWATCH_AUTH_MODE` or `AGENTWATCH_WEB_AUTH` on a deployed service; the runbook
forbids it.

### Step 4. Trigger a deployment

A deployment runs in GitHub Actions. There are three ways to start one.

**(1) By pushing a model change (automatic).** A merge to `main` that touches `pipelines/model`,
`pipelines/data`, `pipelines/versioning`, `data/*.dvc`, `Makefile`, `uv.lock` or `model.yaml`
starts **Model pipeline**; when it succeeds, **Deploy model** starts by itself for both lanes
(`workflow_run`). Observed on 2026-12-07: push run 47940367418 took about 4 minutes and started
Deploy model run 47941078179, whose two lanes ended `skipped` ("newest version `m-a44672268ac2` is
already serving" for production; "service is pinned to `m-008af1ca3879`" for the candidate),
because the pipeline reproduced a version that was already deployed. The merge of #160 repeated it
(push run 47948240221 started Deploy model run 47949210766, the same two skips). Earlier
`workflow_run` deploy runs for pull-request and non-`main` pipeline runs were skipped by design
(47930950898, 47935111731). A new model version deploys only when the pipeline pushes one (gap a);
that has not happened. `gh run list --workflow deploy-model.yaml --limit 3` shows it.

**(2) By hand, safe first: a dry run.** It reads the registry and the service, changes nothing,
posts to no Slack and needs no token:

```sh
gh workflow run deploy-model.yaml --ref main -f lane=candidate -f dry_run=true
gh workflow run deploy-model.yaml --ref main -f lane=production -f dry_run=true
gh run list --workflow deploy-model.yaml --limit 2
```

Expect the run to succeed and the job summary to say what it would do: `skipped` with a reason
such as "already serving" or "dry run, nothing changed; would deploy m-...". The summary is on the
run page, or `gh run view <run id>`.

**(3) By hand, a real deploy.** From `main` only. Inputs: `lane` (`candidate` or `production`),
`version` (`m-<12 hex>`; empty means the newest), `dry_run`, `unpin`, `rebuild`:

```sh
# Redeploy the production model with the current main code (about 4 to 5 minutes of Cloud Build)
gh workflow run deploy-model.yaml --ref main -f lane=production -f rebuild=true
# The candidate needs an explicit version: the newest candidate is the champion, which the
# candidate lane skips as eligible
gh workflow run deploy-model.yaml --ref main -f lane=candidate -f rebuild=true -f version=m-008af1ca3879
# Deploy a chosen earlier version (pins the lane; see step 6)
gh workflow run deploy-model.yaml --ref main -f lane=production -f version=m-<12 hex>
```

Live evidence for these forms: rebuilds 47926478669 (candidate, explicit version) and 47927476889
(production), both 2026-12-07; the first candidate deploy took 4 min 1 s of deploy step. `rebuild`
is manual only. **Cost and side effects:** a real run builds an image, creates a revision and
moves traffic on a shared service; do not run it against the owner's project without asking.

Start the model pipeline by hand (`gh workflow run model.yaml --ref main`) only if you mean it:
a manual dispatch of that workflow also starts the 24 hour retrain cooldown of section 5.

### Step 5. Watch it

```sh
gh run list --workflow deploy-model.yaml --limit 3     # find the run id
gh run watch <run id> --exit-status                    # live progress; exit code 1 if it failed
gh run view <run id> --log                             # full log
gh run download <run id> -D deploy-record              # artifacts: model-deploy-<lane>-<run id>
```

Where the records are: the **job summary** (outcome, version, reason), the artifact
`model-deploy-<lane>-<run id>` (`result.json`, `summary.md`, `slack.json`, kept 30 days), Slack, and
Cloud Run revision labels. Outcomes are `deployed`, `skipped`, `rolled_back` (job red) and `failed`
(job red) ([Read a result](cloud-run-deployment.md#read-a-result)). Cloud-side:

```sh
P=agentwatch-512815; R=us-central1
gcloud run revisions list --service=agentwatch-worker-candidate --project=$P --region=$R \
  --format='table(metadata.name,metadata.labels)'
gcloud logging read 'resource.type="cloud_run_revision" AND resource.labels.service_name="agentwatch-worker-candidate"' \
  --project=$P --limit=20 --format='value(timestamp,textPayload)'
```

The revision list shows the labels `model-package`, `model-version`, `deploy-run` and `pinned`. (The
`gcloud logging read` form is standard `gcloud` and was not run by me.)

### Step 6. Roll back

To an earlier champion version (rebuilds it through the same build and checks, can take up to about
half an hour, and **pins** the lane so automatic runs skip it):

```sh
gcloud artifacts versions list --package=attribution-champion --repository=agentwatch-models \
  --location=us-central1 --project=agentwatch-512815
gh workflow run deploy-model.yaml --ref main -f lane=production -f version=m-<12 hex>
# later, to follow the newest version again:
gh workflow run deploy-model.yaml --ref main -f lane=production -f unpin=true
```

A failed check never moves traffic, and a failure after the move sends traffic back to the previous
revision ([Roll back](cloud-run-deployment.md#roll-back)). A pin by `version=` ran live only on the
candidate lane (run 47926478669); production has had one champion, so a production rollback has
not run.

### Step 7. Clean up

Path A leaves nothing to clean on your machine except the clone. In the shared project, the
synthetic runs posted in section 4 stay in that service's database (there is no delete), and the
breach demo of section 5 leaves the candidate in `breach` for 24 hours. In **your own** project,
tear down with the [runbook's teardown](cloud-run-deployment.md#cost-and-teardown): delete the Cloud
Run services and the Cloud SQL instance (the instance bills while it exists). Never delete
`agentwatch-512815` resources as part of a replication.

## 4 Verify the deployment with inference

The assignment asks for access to a deployed endpoint for model inference. Here "inference" means:
post a small live run to the worker, which scores each completed step with the served model in the
background, then read the scored rows back. The routes are in
[live ingestion](live-ingestion.md) and [attribution serving](attribution-serving.md).

### 4.1 Find the service and check the served model

The worker is public at the Cloud Run level but answers 401 to every route except sign-in without a
bearer. The bearer is the service's platform service token, kept in Secret Manager. Fetch it into
a shell variable without printing it, and hand it to `curl` through a config on standard input so
it never appears in the process list:

```sh
P=agentwatch-512815; R=us-central1
URL=$(gcloud run services describe agentwatch-worker-candidate --project=$P --region=$R \
  --format='value(status.url)')
TOKEN=$(gcloud secrets versions access latest --secret=agentwatch-candidate-worker-service-token --project=$P)

curl -sS -o /dev/null -w '%{http_code}\n' "$URL/v1/live/attribution/model"        # expect 401, no bearer
printf 'header = "Authorization: Bearer %s"\n' "$TOKEN" | curl -sS -K - "$URL/v1/live/attribution/model" | python3 -m json.tool
```

`printf` is a shell builtin, so the token is not in any process argument list, and `-K -` reads the
header from standard input. For production use `agentwatch-worker` and
`agentwatch-worker-service-token`. An alternative with no `curl`:

```sh
URL="$URL" TOKEN="$TOKEN" python3 -c "
import json, os, urllib.request
r = urllib.request.Request(os.environ['URL'] + '/v1/live/attribution/model',
                           headers={'Authorization': 'Bearer ' + os.environ['TOKEN']})
print(json.dumps(json.load(urllib.request.urlopen(r, timeout=60)), indent=2))"
```

The first request after the service scaled to zero takes several seconds (cold start). A brand-new
service answers 401 to bearer requests for about 80 seconds ([the two lanes](cloud-run-deployment.md#the-two-lanes));
an existing one does not. **Expected response.** The candidate: `"state": "ready_not_promoted"`,
`"not_promoted": true`, `"feature_version": "step-features-v2"`. The production worker:
`"state": "ready_promoted"`, `"not_promoted": false`, `"feature_version": "step-features-v5"`. In
both, `identity.classifier_sha256` must equal the one in that version's `registration.json`;
this is exactly what the deploy workflow's check compares on every deploy, so a green
Deploy model run already means the route answered with the right identity (runs 47784179033 and
47909004663). The response carries no token.

### 4.2 Post a run and read back its attributions

[`packages/sdk-python`](../packages/sdk-python/README.md) is the producer client (`LiveClient`; its
only dependency is pydantic). It has no method for the two read routes, so the script below adds
them in a three-line subclass and reuses the client's bearer handling and size limits. It records
one run of three **synthetic** steps (task and model label `submission-guide-synthetic`, made-up CPU
readings: a demonstration of the scoring path, not evidence and not a diagnosis), then polls
`GET /v1/live/runs/{run_id}/attributions` until every step has a row.

Save it as `verify_inference.py`. The bearer comes from the environment, never from the command line:

```python
"""Record one small synthetic run through the live API and print the model's attributions.

    AGENTWATCH_API_URL=http://127.0.0.1:8090 python verify_inference.py

Against a worker in `required` mode (every deployed worker), put the worker's service token in
AGENTWATCH_API_KEY first; the SDK sends it as the bearer and never prints it.
"""

import os
import sys
import time
from datetime import UTC, datetime
from uuid import UUID, uuid4

from agentwatch_sdk import LiveBatch, LiveClient, ResourceSample, RunChange, RunCreate, StepEvent
from agentwatch_sdk.attribution import AttributionPage, ModelStatusView
from agentwatch_sdk.live import ResourceRegistration

TASK = "submission-guide-synthetic"  # marks the run as made up, never evidence
CLOCK, RESOURCE, SERVICE = "guide-clock", "guide-cpu", "guide-service"
STEPS, STEP_SECONDS, SAMPLES_PER_STEP = 3, 0.4, 4
POLL_SECONDS, VISIBLE_TIMEOUT_SECONDS = 1.0, 30.0


class GuideClient(LiveClient):
    """The SDK client plus the two read routes it has no method for (same auth and size bounds)."""

    def model_status(self) -> ModelStatusView:
        return self._request("/v1/live/attribution/model", ModelStatusView)

    def attributions(self, run_id: UUID, after: int = 0) -> AttributionPage:
        return self._request(f"/v1/live/runs/{run_id}/attributions?after={after}&limit=50", AttributionPage)


def step_event(run_id, step_id, trace, span, sequence, state, submitted, started=None, finished=None):
    return StepEvent(
        contract_version="live-contracts-v1", record_type="step_event", run_id=run_id,
        task_id=TASK, event_id=uuid4(), step_id=step_id, step_type="tool", parent_step_id=None,
        trace_id=trace, span_id=span, resource_id=RESOURCE, service_id=SERVICE, sequence=sequence,
        state=state, observed_at=datetime.now(UTC), clock_id=CLOCK, submitted_tick_ns=submitted,
        started_tick_ns=started, finished_tick_ns=finished, cpu_seconds=None, cpu_scope=None,
        reason=None,
    )


def sample(run_id, metric, unit, tick, value):
    return ResourceSample(
        contract_version="live-contracts-v1", record_type="resource_sample", run_id=run_id,
        task_id=TASK, sample_id=uuid4(), resource_id=RESOURCE, service_id=SERVICE,
        resource_class="cpu_sandbox", observed_at=datetime.now(UTC), clock_id=CLOCK, tick_ns=tick,
        metric=metric, unit=unit, value=value, availability="measured", reason=None,
    )


def record_run(client: GuideClient) -> UUID:
    registration = RunCreate(
        contract_version="live-contracts-v1", request_id=uuid4(), task_id=TASK,
        configuration_digest="0" * 64, clock_ids=[CLOCK], model=TASK,
        resources=[ResourceRegistration(resource_id=RESOURCE, service_id=SERVICE, resource_class="cpu_sandbox")],
        sampling_interval_seconds=STEP_SECONDS / SAMPLES_PER_STEP,
    )
    run_id = client.create_run(registration).run_id
    client.change_state(run_id, RunChange(change_id=uuid4(), expected_revision=0, state="running", reason=None))
    origin = time.monotonic_ns()
    now = lambda: time.monotonic_ns() - origin  # noqa: E731  one clock for every tick
    for index in range(STEPS):
        step_id, trace, span = f"guide-step-{index}", uuid4().hex, uuid4().hex[:16]
        submitted = now()
        client.ingest(run_id, LiveBatch(records=[step_event(run_id, step_id, trace, span, 0, "queued", submitted)]))
        started = now()
        client.ingest(run_id, LiveBatch(records=[step_event(run_id, step_id, trace, span, 1, "running", submitted, started)]))
        readings = []
        for reading in range(SAMPLES_PER_STEP):
            time.sleep(STEP_SECONDS / SAMPLES_PER_STEP)
            tick = now()
            readings.append(sample(run_id, "cpu.psi.some.avg10.v1", "percent", tick, 5.0))
            readings.append(sample(run_id, "cpu.cgroup.throttled_usec.v1", "microseconds", tick, 100.0 * (index * SAMPLES_PER_STEP + reading)))
        finished = now()
        client.ingest(run_id, LiveBatch(records=readings))
        client.ingest(run_id, LiveBatch(records=[step_event(run_id, step_id, trace, span, 2, "completed", submitted, started, finished)]))
    client.change_state(run_id, RunChange(change_id=uuid4(), expected_revision=1, state="completed", reason=None))
    return run_id


def main() -> int:
    if not os.environ.get("AGENTWATCH_API_URL", "").strip():
        print("Set AGENTWATCH_API_URL to the worker address.", file=sys.stderr)
        return 2
    client = GuideClient(timeout_seconds=60)  # reads AGENTWATCH_API_URL, and AGENTWATCH_API_KEY if set
    identity = client.whoami()
    status = client.model_status()
    print(f"caller: {identity.kind}; model state: {status.state}; features: {status.feature_version}")
    if status.identity is not None:
        print(f"classifier sha256: {status.identity.classifier_sha256[:16]}...  not_promoted: {status.not_promoted}")
    run_id = record_run(client)
    print(f"recorded run {run_id} ({STEPS} synthetic steps)")
    deadline, rows, cursor = time.monotonic() + VISIBLE_TIMEOUT_SECONDS, {}, 0
    while len(rows) < STEPS and time.monotonic() < deadline:
        page = client.attributions(run_id, cursor)
        for item in page.attributions:
            rows[item.record.step_id] = item
            cursor = max(cursor, item.sequence)
        if len(rows) < STEPS:
            time.sleep(POLL_SECONDS)
    for step_id, item in sorted(rows.items()):
        model = item.record.model
        print(
            f"{step_id}: rules={item.record.rules.verdict} model={model.outcome} "
            f"class={model.predicted_class} confidence={model.confidence} "
            f"missing_inputs={len(item.record.missing_inputs)} state={model.state}"
        )
    predicted = [row for row in rows.values() if row.record.model.outcome in ("predicted", "abstained")]
    if len(predicted) < STEPS:
        print(f"FAILED: {len(predicted)} of {STEPS} steps have a model outcome", file=sys.stderr)
        return 1
    print("OK: the served model scored every step")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
```

Run it against the deployed **candidate** service with the SDK installed on the fly (nothing is
installed globally):

```sh
export AGENTWATCH_API_URL="$URL"                     # from 4.1
export AGENTWATCH_API_KEY="$TOKEN"                   # from 4.1; the SDK sends it as the bearer
uv run --no-project --python 3.13 --with ./packages/sdk-python python verify_inference.py
unset AGENTWATCH_API_KEY TOKEN
```

Run it from the repository root so `./packages/sdk-python` resolves. Use the candidate service for
this: a run posted to the production worker becomes permanent history in the production database
and is counted by its drift window. **Expected output** (the shape; the ids and numbers vary):

```text
caller: platform_service; model state: ready_not_promoted; features: step-features-v2
classifier sha256: <16 hex>...  not_promoted: True
recorded run <uuid> (3 synthetic steps)
guide-step-0: rules=... model=predicted class=... confidence=0.xx missing_inputs=N state=ready_not_promoted
guide-step-1: ...
guide-step-2: ...
OK: the served model scored every step
```

`model=predicted` (or `abstained`) means the served model scored the step; `missing_inputs` lists
model inputs the producer did not supply, which are passed to the model as missing, never as zero.
The predicted classes of made-up readings mean nothing about any real system. The script exits 1
if a step has no model outcome within 30 seconds. A wrong or missing token ends with a traceback
whose last line reads `AgentWatchAuthError: HTTP Error 401` (each service has its own token); a
403 means the credential is not a platform principal.

**The same call against the production worker** is the same two exports with
`agentwatch-worker`'s URL and `agentwatch-worker-service-token`; it expects `ready_promoted`. It
was not run, and I advise against it for the reason above.

### 4.3 What I ran while writing this guide, and what I did not

Run locally by me (2026-12-07, macOS, no cloud call made by the commands below):

- A throwaway database `agentwatch_guide` in the local Docker Postgres container
  `agentwatch-postgres-1` (`CREATE DATABASE`, later `DROP DATABASE`).
- A local worker (`uvicorn agentwatch_worker.app:app --port 8092` through `uv run --package
  agentwatch-worker`, as `make dev-worker` does but on another port) with `AGENTWATCH_AUTH_MODE=open`, a dummy
  `AGENTWATCH_SERVICE_TOKEN` and `AGENTWATCH_MODEL_CANDIDATES_DIR` / `AGENTWATCH_MODEL_CALIBRATION_DIR`
  pointing at the staged copy of the step-features-v5 champion pair (the folders the champion upload
  was staged from). It reported `ready_promoted`, `step-features-v5`, classifier hash prefix
  `3ce27601ec3b`. I did not compare that hash with the registry's `registration.json`.
- The script above, extracted from this document by a script and run from the repository root with
  the SDK installed by `uv run --no-project --with ./packages/sdk-python`, once without a key and
  once with `AGENTWATCH_API_KEY` set to the dummy token; a third run with a wrong token ended in
  `AgentWatchAuthError: HTTP Error 401`. The first two printed `caller: platform_service; model
  state: ready_promoted; features: step-features-v5`, three rows with `model=predicted` (classes `none` and `retrieval`, confidences
  about 0.70 to 0.96, 42 to 46 of the model's inputs missing for these timing-only synthetic steps)
  and `OK: the served model scored every step`.
- After the script was simplified to `GuideClient(timeout_seconds=60)`, which reads
  `AGENTWATCH_API_URL` itself, I extracted it again the same way and ran it once against a new
  throwaway database and local worker (same champion pair, port 8093, open mode, no key): the same
  `caller`, three `model=predicted` rows and `OK` lines; with the variable unset it printed
  `Set AGENTWATCH_API_URL to the worker address.` and exited 2. The runs with a key and with a
  wrong token were not repeated after that edit; the unit tests cover key handling.
- The `curl -K -` and the `python3 -c` token patterns against that local worker: both returned the
  model status. A wrong bearer returned 401, which shows the header reaches the server and is
  checked even in open mode.
- `uv run --package agentwatch-model python deploy/diagnostics/demo_drift.py --help` (output used in
  section 5). No demo phase was posted by me.
- `gh run list`, `gh run view` and `gh run download` (read-only) to read run results and the
  verdict artifacts of runs 47941131784, 47941597268 and 47941078179.
- The local database was dropped and the worker stopped afterwards.

**Run live against the deployed candidate service (2026-12-08, after this guide was first
written).** The script of 4.2, extracted from this document, ran against `agentwatch-worker-candidate`
with the platform service token read from Secret Manager into `AGENTWATCH_API_KEY` (never printed).
Output: `caller: platform_service; model state: ready_not_promoted; features: step-features-v2`; a
recorded run (task `submission-guide-synthetic`); three steps, each `model=predicted class=retrieval`
with confidence about 0.91 to 0.93 and `missing_inputs=8`; final line `OK: the served model scored
every step`. So a scored prediction was read back from a deployed service, on the candidate. The
**production** service was deliberately not exercised this way: it would add a test run to the
production demo database. The run stays in the candidate database (there is no delete). The predicted
class of made-up readings says nothing about any real system, and a prediction on synthetic steps is
not evidence of prediction quality.

**Not run by me in the first draft, and still not run:** step 1 and step 2 on a clean machine; the
path B setup; the production form of the script. I did not post the synthetic demo phases myself
(section 5 names the runs that did).

### 4.4 Local rehearsal of the same script (optional, free)

For a grader without cloud access. It needs Docker and the model pair, which comes from the
registry (so it needs `gcloud` access) or from `make train-candidates` and `make calibrate`:

```sh
make infra-up                                                      # local Postgres on port 5432
docker exec agentwatch-postgres-1 psql -U agentwatch -d postgres -c "CREATE DATABASE agentwatch_guide"
# fetch the champion pair as deploy/cloudbuild/worker.yaml does
mkdir -p .data/guide-pair && for f in candidates/classifier.txt candidates/regressor.txt \
  candidates/preprocessing.json calibration/calibration.json; do
  mkdir -p ".data/guide-pair/$(dirname "$f")"
  gcloud artifacts generic download --package=attribution-champion --version=m-a44672268ac2 \
    --repository=agentwatch-models --location=us-central1 --project=agentwatch-512815 \
    --name="$f" --destination=".data/guide-pair/$(dirname "$f")"
done
DATABASE_URL=postgresql://agentwatch:agentwatch_dev@localhost:5432/agentwatch_guide \
AGENTWATCH_AUTH_MODE=open \
AGENTWATCH_MODEL_CANDIDATES_DIR="$PWD/.data/guide-pair/candidates" \
AGENTWATCH_MODEL_CALIBRATION_DIR="$PWD/.data/guide-pair/calibration" \
uv run --package agentwatch-worker uvicorn agentwatch_worker.app:app --port 8092   # leave running
# second terminal, repository root:
AGENTWATCH_API_URL=http://127.0.0.1:8092 \
  uv run --no-project --python 3.13 --with ./packages/sdk-python python verify_inference.py
# afterwards: stop the worker, then
docker exec agentwatch-postgres-1 psql -U agentwatch -d postgres -c "DROP DATABASE agentwatch_guide"
```

Use a dedicated throwaway database, as above; never point a rehearsal at a database with history
you want to keep. Open mode is for local development only. The `gcloud` download loop is the same
command the Cloud Build step uses; the loop as written here I did not run (I used a staged copy of
the pair). The champion pair is `blocks_promotion: false`, so no
`AGENTWATCH_ALLOW_UNPROMOTED_MODEL` is needed; the candidate pair would need it set to `1`.

## 5 Monitoring and retraining operations

What is monitored and why it is limited: live runs carry no labels, so the scheduled check measures
**input drift** (whether live inputs still look like the training data), not accuracy
([ADR 0029](adr/0029-model-drift-monitoring.md)). A PSI says inputs moved, not that predictions got
worse, and an uncontrolled comparison does not say why.

### How the 6-hourly monitor works

`monitor-model.yaml` is scheduled at minute 17 of every sixth hour (UTC; GitHub may delay it) for
both lanes, and runs by hand. **The schedule is not yet observed to have fired** (see
[verification checks](#verification-checks-still-to-run)); every run so far was dispatched by hand. Per lane: read the model version from the label `model-version` of the Cloud
Run revision that takes traffic; download that version's training reference from the
`attribution-reference` package; ask the lane's worker to count its live steps of the last 24 hours
into the reference's bins (`POST /v1/live/drift`, platform token, counting only); compute a PSI per
input and decide a verdict in `deploy/model-monitor/decide.py`. It publishes
`custom.googleapis.com/agentwatch/drift/psi_max`, `.../breached_features` and `.../rows` (labels
`lane`, `model_version`), keeps `drift-verdict-<lane>` as an artifact for 30 days (the next run's
previous state), and posts to Slack when the verdict changes and once a day while `warn` or
`breach` persists. Full detail: [Monitoring](cloud-run-deployment.md#monitoring).

### How to read a verdict

| Verdict | Meaning | Slack |
|---|---|---|
| `ok` | every input's PSI is below 0.10 | only as a return from `warn` or `breach` |
| `warn` | at least one input at PSI 0.10 or more, fewer than 3 at 0.25 or more | when entered, then daily |
| `breach` | at least 3 inputs at PSI 0.25 or more | when entered, then daily |
| `insufficient_data` | fewer than 500 live steps or 10 runs in the window | quiet |
| `no_reference` | no model version label, no registered reference, a reference that does not match the serving classifier, or a worker that refused to count | quiet |

`insufficient_data` and `no_reference` are not "no drift". Read a verdict in the job summary of the
"Monitor <lane>" job, in the artifact `drift-verdict-<lane>` (`drift-verdict.json`), in Slack, and
in Metrics Explorer under the three custom metrics. Real runs of 2026-12-07 on the champion
and candidate with no traffic read `insufficient_data` (run 47928714475).

### Thresholds

Declared before any live evaluation and not tuned; a change is a new file with a new version
([`deploy/model-monitor/drift-v1.toml`](../deploy/model-monitor/drift-v1.toml), version `drift-v1`):

| Setting | Value |
|---|---|
| `psi_warn`, `psi_breach` (per input) | 0.10, 0.25 |
| `breach_feature_count` (inputs needed for a model `breach`) | 3 |
| `min_steps`, `min_runs` (needed for any verdict) | 500, 10 |
| `max_runs` read per check | 200 |
| `window_hours`, `check_every_hours` | 24, 6 |
| `psi_floor` (empty-bin share floor) | 0.0001 |

The decay rule, `decay-v1.toml` (breach when the re-scored macro F1 is more than 0.05 below the
registered test F1, judged only with at least 1000 labelled steps from 3 experiments of task groups
the model never saw), runs weekly from `monitor-decay.yaml` (Mondays 05:23 UTC). It has been
dispatched once as a dry run (run 47953630198, `no_new_evidence`); the schedule is not yet observed to have fired and
no real verdict exists (gap c).

### Run it by hand

```sh
gh workflow run monitor-model.yaml --ref main -f lane=candidate -f dry_run=true
gh run watch                 # pick the run; a monitor job takes about a minute
```

A dry run reads the service, the reference and the live counts, shows the verdict in the job
summary, and posts nothing, publishes no metric, records no state and never retrains. Inputs:
`lane` (`candidate`, `production`, `both`), `dry_run`, `retrain_on_candidate`. Drop `dry_run` for a
real run (it publishes, alerts and records state). The weekly decay check has its own workflow and
is run the same way (`gh workflow run monitor-decay.yaml --ref main -f dry_run=true`, as in run
47953630198); a dry run uploads `decay-verdict-dry-run`, publishes no metric and retrains nothing.

### The synthetic demo (`deploy/diagnostics/demo_drift.py`)

Real traffic does not reach either worker, so a labelled synthetic feed shows the verdicts. Every
run it posts is marked synthetic (task `agentwatch-demo-synthetic`, model label
`synthetic-drift-demo`). It accepts only the candidate service's one registered host or a loopback
worker, refuses production, reads the token from an environment variable you name (never the
command line), and refuses to post unless its planned runs score as intended under `drift-v1.toml`
(the acceptance criterion declared on 2026-12-07 is in the script's docstring). Its help:

```text
usage: demo_drift.py [-h] --worker-url WORKER_URL --token-env TOKEN_ENV
                     --reference REFERENCE --phase {baseline,shifted} --runs RUNS
  --worker-url    the candidate host https://agentwatch-worker-candidate-wpszzd7ura-uc.a.run.app
                  (the only one accepted) or a loopback worker URL
  --token-env     NAME of the environment variable holding the token
  --reference     reference-stats.json
  --phase         baseline | shifted
  --runs          runs to post, 1 to 50; use 30 or more for a baseline, since the monitor needs
                  500 steps and a run has 20
```

The flow, as run on 2026-12-07:

```sh
P=agentwatch-512815; R=us-central1
URL=$(gcloud run services describe agentwatch-worker-candidate --project=$P --region=$R --format='value(status.url)')
export AGENTWATCH_CANDIDATE_TOKEN=$(gcloud secrets versions access latest --secret=agentwatch-candidate-worker-service-token --project=$P)
gcloud artifacts generic download --package=attribution-reference --version=m-008af1ca3879 \
  --repository=agentwatch-models --location=$R --project=$P --name=reference-stats.json --destination=.
curl -s -o /dev/null "$URL/readyz"            # warm the cold service first; a cold start times out the first post

# 1. baseline: 30 runs drawn from the training reference
uv run --package agentwatch-model python deploy/diagnostics/demo_drift.py \
  --worker-url "$URL" --token-env AGENTWATCH_CANDIDATE_TOKEN --reference reference-stats.json --phase baseline --runs 30
# 2. monitor: expect ok (run 47941131784 read ok on 620 steps from 31 runs; no input above warn)
gh workflow run monitor-model.yaml --ref main -f lane=candidate
# 3. shifted: 30 runs with queue, execution and CPU time pushed to 2 to 3 times the top bin edge
uv run --package agentwatch-model python deploy/diagnostics/demo_drift.py \
  --worker-url "$URL" --token-env AGENTWATCH_CANDIDATE_TOKEN --reference reference-stats.json --phase shifted --runs 30
# 4. monitor again, allowing the candidate breach to retrain: expect breach, a Slack alert, a retrain dispatch
gh workflow run monitor-model.yaml --ref main -f lane=candidate -f retrain_on_candidate=true
unset AGENTWATCH_CANDIDATE_TOKEN
```

What the 2026-12-07 runs read: 47941131784 `ok` (620 steps, 31 runs, thresholds `drift-v1`, no
input above `ok`), then 47941597268 `breach` (1220 steps, 61 runs, 5 of 18 inputs at PSI 0.25 or
more and 1 at warn, read from that run's verdict artifact; top PSI about 1.05 on queue, execution
and duration seconds), which sent the Slack alert; its `retrain` job decided `trigger=true`, ran
"Start the Model pipeline workflow" (`model.yaml` dispatched with `GITHUB_TOKEN`) and "Tell Slack
that retraining was dispatched" successfully, and started Model pipeline run 47941812469
(`workflow_dispatch`, completed success). The `/readyz` warm-up (an earlier draft used `/healthz`, which Cloud Run answers with 404 before the request reaches the service) and the exact download command are my
reconstruction of what the script's docstring asks for; the commands in this block were not run by
me.

**Warnings before you run it.** (1) It leaves the candidate lane in `breach` for about 24 hours
(the synthetic runs stay in the window), so Slack gets a "breach persists" message once a day in
that time. (2) With `retrain_on_candidate=true` it starts a **real Model pipeline run** (about 4
to 5 minutes of GitHub Actions). (3) The retrain is declined while any manual dispatch of the Model
pipeline happened in the last 24 hours, so the demo cannot repeat inside a day of the last one
(the 2026-12-07 23:11 UTC dispatch included), and dispatching `model.yaml` by hand starts that
cooldown. (4) The posted runs are permanent rows in the candidate database. Do not run it against
the owner's project without asking.

### How retraining and the deploy chain work

A real `breach` on the **production** lane (or the candidate lane with `retrain_on_candidate`)
makes the separate `retrain` job run `gh workflow run model.yaml --ref main`, at most once per 24
hours (`deploy/model-monitor/retrain.py`; only that job holds `actions: write`, and it has no GCP
identity). The weekly decay workflow's own `retrain` job does the same on a decay `breach`, under
the same cooldown. The Model pipeline retrains from the pinned dataset (gap a), validates with its
gates and bias check, and pushes only what the gates and the champion rule admit. Nothing in the
monitor promotes or deploys a model by itself.

**Found live, fixed, not yet exercised on GitHub.** GitHub does not fire `workflow_run` for a run
that a workflow's `GITHUB_TOKEN` creates. The Model pipeline run the 2026-12-07 breach demo
dispatched (47941812469, `workflow_dispatch`) completed successfully and did not start Deploy
model, whereas push-triggered pipeline runs do (47940367418 started 47941078179; 47948240221
started 47949210766). #163 (merged as `418cc927`) therefore has the drift `retrain` job and the
weekly decay `retrain` job wait for the dispatched pipeline run and, only if it succeeded, dispatch
Deploy model for the candidate lane and then the production lane with `automatic=true`
(`deploy/model-monitor/redeploy-after-retrain.sh`). The deploy decides like any automatic run, so
it skips a pinned or already-serving lane and cannot promote what the pipeline refused. The change
is covered by tests with a fake `gh` and tests that read the workflows. **It has not run on
GitHub**: it needs a real retrain (a breach or a manual monitor run), so treat the redeploy after a
retrain as unverified until then. It matters only when a retrain pushes a new version, which gap
(a) makes unlikely today. [The runbook records it the same way.](cloud-run-deployment.md#retraining)

### Where the Slack messages come from

One incoming webhook, the repository secret `AGENTWATCH_ALERT_SLACK_WEBHOOK_URL`, posted by the
`slackapi/slack-github-action` step of each workflow. The text is written by the code: drift
verdicts by `deploy/model-monitor/alert.py`, the retrain dispatch by
`deploy/model-monitor/retrain.py` (posted only after the dispatch succeeded), deploy outcomes by
`deploy/model-deploy/run.py`, the Model pipeline verdict by `agentwatch_model.ci_report message`.
Fixed fallback messages say a job broke before an outcome. A dry run posts none. Without the secret
the workflows run and post nothing.

### Verification checks still to run

These are open, not failures. Each check names the command that settles it.

- **The 6-hourly schedule has not been observed.** `monitor-model.yaml` is on `main` since #154
  (merged 2026-12-07 21:15 UTC) and its cron is `17 */6 * * *`. By 2026-12-08 00:50 UTC the 00:17
  window had passed with no `schedule`-event run; every run so far is a `workflow_dispatch`.
  GitHub can delay or drop scheduled runs, so this is one missed window, not a conclusion. Check:
  `gh run list --workflow monitor-model.yaml --event schedule`.
- **The weekly decay schedule (Mondays 05:23 UTC) has not fired either.** Check:
  `gh run list --workflow monitor-decay.yaml --event schedule`.
- **Alert delivery.** Five alert policies have an email channel attached; none has ever fired, so no
  notification has been seen to arrive.
- **The redeploy after a retrain (#163)** and **the champion rule's promotion branch** need a real
  retrain and an eligible model (gaps b and j).

### Troubleshooting notes

- The web end-to-end suite has flaky tests (`keyboard.spec.ts:94`, `live-run-page.spec.ts:160`,
  `home-live.spec.ts:159` and `:458`) that fail intermittently on unrelated changes. Rerunning the
  failed job passes. That is the workaround; fixing them is a web-team follow-up. They do not
  touch the model deployment.

## 6 Environment configuration files

All paths exist in the repository at the time of writing.

| File | What it configures |
|---|---|
| [`deploy/docker/worker.Dockerfile`](../deploy/docker/worker.Dockerfile) (with `worker.Dockerfile.dockerignore`) | The worker image Cloud Run runs; the model pair is baked in; excludes `gha-creds-*.json` |
| [`deploy/docker/web.Dockerfile`](../deploy/docker/web.Dockerfile) (with `web.Dockerfile.dockerignore`) | The web app image (`agentwatch-web`) |
| [`deploy/cloudbuild/worker.yaml`](../deploy/cloudbuild/worker.yaml) | Cloud Build: fetch the model version from the registry, verify it, build the worker image for linux/amd64 |
| [`deploy/cloudbuild/web.yaml`](../deploy/cloudbuild/web.yaml) | Cloud Build for the web image; tags it with the build id, `latest` and `_GIT_SHA` (the commit, set by the web deploy) |
| [`deploy/gcp/bootstrap.sh`](../deploy/gcp/bootstrap.sh) and [`deploy/cloudbuild/worker-bootstrap.yaml`](../deploy/cloudbuild/worker-bootstrap.yaml) | The whole environment in a new project, and the first worker image before any model exists ([GCP project bootstrap](gcp-bootstrap.md); never run against a fresh project) |
| [`deploy/cloudbuild/verify_model.py`](../deploy/cloudbuild/verify_model.py) | Hash and lane checks that refuse to build a wrong or unpromoted-for-production pair |
| [`deploy/compose/compose.yaml`](../deploy/compose/compose.yaml) | Local services: Postgres (default), and Ollama, vLLM, collectors behind profiles; `make infra-up` starts Postgres |
| [`pipelines/model/Dockerfile`](../pipelines/model/Dockerfile) and [`run_pipeline.sh`](../pipelines/model/run_pipeline.sh) | The Model pipeline image and its end-to-end script |
| [`.github/workflows/model.yaml`](../.github/workflows/model.yaml) | Train, validate, register, push to the registry, Slack |
| [`.github/workflows/deploy-model.yaml`](../.github/workflows/deploy-model.yaml) | The two-lane deploy |
| [`.github/workflows/deploy-web.yaml`](../.github/workflows/deploy-web.yaml) and [`deploy/web-deploy/`](../deploy/web-deploy/run.py) | The web app's checked, reversible deploy to `agentwatch-web`; never run on GitHub |
| [`.github/workflows/monitor-model.yaml`](../.github/workflows/monitor-model.yaml) | The drift monitor and the retrain job |
| [`.github/workflows/monitor-decay.yaml`](../.github/workflows/monitor-decay.yaml) | The weekly decay re-score and its retrain job |
| [`deploy/monitoring/`](../deploy/monitoring/README.md) | Cloud Monitoring: five alert policies and the "AgentWatch model monitoring" dashboard as JSON, with the create, attach and verify commands (no recipient address or channel id) |
| [`deploy/model-monitor/drift-v1.toml`](../deploy/model-monitor/drift-v1.toml) | Declared drift thresholds |
| [`.env.example`](../.env.example) | Every local setting with placeholders; copy to `.env`, never overwrite an existing one |
| [`deploy/helm/`](../deploy/helm/README.md), [`deploy/terraform/`](../deploy/terraform/README.md) | README placeholders only: no Kubernetes or Terraform is implemented |

The Cloud Run services, secrets, service accounts and workload identity are configured by `gcloud`
commands, not by a declarative file: for a new project by
[`deploy/gcp/bootstrap.sh`](../deploy/gcp/bootstrap.sh) ([GCP project bootstrap](gcp-bootstrap.md),
never run against a fresh project, [gap h](#known-gaps-stated-first)), otherwise by the runbooks.

## Appendix: video outline

A 5 to 10 minute recording from a clean machine (a new user account or a fresh VM with no tools
installed; show the empty state first). Timings are targets. Two real durations to plan around: a
rebuild deploy is about 4 to 5 minutes, so start it and keep talking, or cut to the finished run
and say so on screen; a monitor job takes about a minute. Never show a token: use the patterns of
section 4, and keep the terminal clear of `echo $TOKEN`.

| Time | Shot | Command or action |
|---|---|---|
| 0:00 to 0:40 | Intro. State: cloud, GCP Cloud Run; show the diagram of section 2 and the requirement map | open `docs/deployment-submission.md` on GitHub |
| 0:40 to 2:30 | Fresh machine, prerequisites | `git --version` (expect command not found or a bare system git), then `brew install gh uv` and the gcloud install; `uv python install 3.13`; version line for each tool |
| 2:30 to 3:15 | Clone and authenticate | `git clone https://github.com/all3n2601/AgentWatch.git && cd AgentWatch`; `gh auth login`; `gcloud auth login`; `gcloud config set project agentwatch-512815` |
| 3:15 to 3:45 | Show the setup is in place (names only) | `gh variable list`; `gh secret list`; `gh workflow list` |
| 3:45 to 4:30 | Dry run, then start a real redeploy | `gh workflow run deploy-model.yaml --ref main -f lane=candidate -f dry_run=true`, `gh run watch`, show the job summary; then `gh workflow run deploy-model.yaml --ref main -f lane=candidate -f rebuild=true -f version=m-008af1ca3879` |
| 4:30 to 5:30 | While it builds: the chain. Show the previous automatic chain | `gh run list --workflow model.yaml --limit 3`; `gh run list --workflow deploy-model.yaml --limit 3`; open run 47941078179's summary (two lanes `skipped`) |
| 5:30 to 6:15 | Deploy result | `gh run watch <id> --exit-status`; job summary `deployed`; `gcloud run revisions list --service=agentwatch-worker-candidate --project=agentwatch-512815 --region=us-central1 --format='table(metadata.name,metadata.labels)'` |
| 6:15 to 7:15 | Verify with inference | the token and `curl -K -` model status of 4.1 (expect `ready_not_promoted`), then `uv run --no-project --python 3.13 --with ./packages/sdk-python python verify_inference.py` (expect three `model=predicted` rows and `OK`) |
| 7:15 to 8:30 | Monitoring and the breach demo | `gh workflow run monitor-model.yaml --ref main -f lane=candidate -f dry_run=true`; show thresholds `cat deploy/model-monitor/drift-v1.toml`; run the baseline phase, monitor (`ok`), the shifted phase, monitor with `retrain_on_candidate=true` (`breach`); cut the waiting. Only if the 24 hour retrain cooldown is clear |
| 8:30 to 9:15 | The Slack message and the retrain | show the Slack drift alert and the "retraining was dispatched" message; `gh run list --workflow model.yaml --limit 2` shows the new `workflow_dispatch` run |
| 9:15 to 9:45 | Close | say plainly what is not done: retrains reproduce the pinned dataset, the champion rule's promotion branch never ran, the redeploy after a retrain (#163) is unverified live, no schedule run (drift or decay) has been observed yet and no real decay verdict exists, the five alert policies have an email channel but none has ever fired (delivery unverified), the dashboard's drift charts hold only demo data, drift shown on synthetic traffic only |

If the cooldown or the shared project prevents a live breach on camera, show the recorded runs
47941131784 and 47941597268 and say they are recordings of the earlier run.
