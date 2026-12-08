# Model CI/CD, Slack alerts and GCP Artifact Registry

[`.github/workflows/model.yaml`](../.github/workflows/model.yaml) runs the
[model pipeline image](model-pipeline.md) whenever code that affects the model changes
(`pipelines/model`, `pipelines/data`, `pipelines/versioning`, `data/*.dvc`, `Makefile`,
`uv.lock`, the workflow itself), and on demand (Actions → Model pipeline → Run workflow).

| Event | Runs the pipeline | Keeps reports | Pushes to GCP | Alerts Slack |
|---|---|---|---|---|
| Pull request | yes | yes | no | no (the check and job summary report it) |
| Push to `main` | yes | yes | yes, if configured | yes, if configured |
| Manual run on `main` | yes | yes | yes, if configured | yes, if configured |

Steps, stopping at the first failure: build the image → pull dataset v1 and rebuild `split-v3`
(hash-checked) → train, calibrate, bias-check, draw figures → register in MLflow → (on `main`, with GCP configured) read the registry's current champion →
decide what may be pushed ([`ci_report.py`](../pipelines/model/src/agentwatch_model/ci_report.py)) → push →
Slack. The figures, reports and `registration.json` are kept as the `model-pipeline-<run id>`
workflow artifact for 30 days.

## What gets pushed

A generic-format Artifact Registry repository holds three packages. The version is
`m-<first 12 hex of the model's identity hash>`, so a rerun of the same model names the same
version, and the workflow skips an upload that already exists.

| Package | Receives | Rule |
|---|---|---|
| `attribution-candidate` | every evaluated model | mirrors MLflow's `candidate` alias |
| `attribution-champion` | only an **eligible** model that is also at least as good as the current champion (below) | no failed gate, no failed bias check on test, not blocking promotion ([`registry.toml`](../pipelines/model/src/agentwatch_model/registry.toml)), and `champion_decision` agrees |
| `attribution-reference` | the training reference of every model that is pushed, when the run produced one | same version as the model, so a model's reference is found by its version; never part of the model package or its identity |

Each version holds `candidates/` (classifier, regressor, preprocessing, report), `calibration/`
and `registration.json` (the identity, gates and bias outcome). Serving must refuse a version
whose `registration.json` has `blocks_promotion: true` ([serving
contract](model-serving-contract.md)).

`attribution-reference` holds one file, `reference-stats.json`: the per-input bins of the training
rows that drift monitoring compares live data against (`make reference-stats`, run by the pipeline
after the bias check). It is a package of its own so the two model packages stay byte-identical
and the model's identity hash does not change. It is pushed only when the model is pushed, under
the same `m-<12 hex>` version and with the same rule: a version that already exists is immutable
and is skipped. A run from before the reference existed pushes the model packages only.

**Today the model this pipeline produces is not eligible** (contract gates do not pass, as no
overhead or latency evidence is declared and dataset v1 cannot pass the unseen-tasks or
held-out-method gates, and the bias check fails on test), so a CI run fills only
`attribution-candidate` and Slack reports "not eligible" with the reasons. The one champion
version, `m-a44672268ac2`, was uploaded to `attribution-champion` by hand.

**Promotion rule (2026-12-07, #160; read live once, promotion branch not exercised).** MLflow's database does not
outlive a CI run, so the workflow reads the champion from the registry instead. Before the
decision it signs in to GCP and takes the newest version of `attribution-champion` by creation
time (the rule the [deploy workflow](cloud-run-deployment.md#automatic-deploys) uses to pick what
to serve) and downloads its `registration.json`. An eligible model is pushed to the champion
package only if `champion_decision` ([`ci_report.py`](../pipelines/model/src/agentwatch_model/ci_report.py))
says so, which is `registry-v2`'s rule applied across runs:

- no champion version exists (the package is missing from an existing repository, or holds no
  version), or
- the model is a different one (identity differs), was scored on the same `dataset_version` and
  `split_sha256` as the champion (otherwise the scores are not comparable), and its test macro F1 is at
  least the champion's minus `max_macro_f1_drop` (0.0 in `registry.toml`, so equal passes).

Otherwise the champion is kept, the model still goes to `attribution-candidate`, and the Slack
message says "eligible but was not promoted" with the reason and both values. Anything unreadable
keeps the champion too: a failed `gcloud` call, an unexpected answer, a missing repository, or a
registration without the dataset, split, identity or a finite macro F1, or a downloaded record
that is a symbolic link, over 1,000,000 bytes or not valid UTF-8 JSON. The CLI states which of
four outcomes the workflow saw (`stage --current-champion PATH`, `--no-champion`,
`--champion-unknown` for a read that was attempted and failed, or `--champion-not-read` for no read
at all; exactly one), so an unreadable registry is never mistaken for an empty one. Pull requests,
and runs with no push configured, do not read the registry and report "the registry was not read
(no push configured), so no champion decision was made". Each gcloud call is bounded by
`timeout 60`; a timeout counts as unreadable. The champion record a model was compared with is kept
as the workflow artifact `model-champion-compared-<run id>` (its own artifact so the
`model-pipeline-<run id>` layout is unchanged). Slack says a model "would be promoted" unless the
push succeeded.

**First live run.** Model pipeline run
[47948240221](https://github.com/all3n2601/AgentWatch/actions/runs/47948240221) (a push to `main`,
the merge of #160): the new step read the registry's current champion and reported
`CHAMPION_MODE: found` (the real champion `m-a44672268ac2`), and the decision step ran with
`--current-champion`. The CI model is not eligible today, so nothing was promoted and the run
succeeded. **Not exercised on GitHub:** the promotion branch (an eligible model on the same dataset
and split as the champion), and the `none`, `unknown` and `not_read` paths.

Open: the registry read is a second, shell implementation of what
`deploy/model-deploy/run.py` (`list_registry_versions`, `confirm_model_repository`) and
`decide.newest` already do in Python. Moving it into a tested `ci_report read-champion` command
that reuses them is the follow-up; until then the two must be kept in step by hand.

**Rollback.** The champion package holds the models that passed that rule. Roll back by serving an
earlier version (`gcloud artifacts versions list --package=attribution-champion ...`). There is no
champion pointer: the deploy workflow treats the newest version (latest creation time) in a package
as the one to serve, and a manual rollback to an earlier version pins it
([ADR 0028](adr/0028-two-lane-model-deploy.md)). Note that a rolled-back (pinned) service still
leaves the newest champion version as "the champion" for this comparison. The serving champion
`m-a44672268ac2` was uploaded by hand on step-features-v5, dataset `steps-v1.7+53429e1e159d`; a CI
model trained on another dataset or split is not comparable with it and does not replace it.
Not yet verified: the missing-package error text from a real registry, and a CI run that promotes
an eligible model against a real champion (the read itself ran live, above).

## One-time GCP setup (you run these; nothing here ran against a real project)

Replace the three placeholders. Authentication is Workload Identity Federation, so no key file
exists to leak.

```sh
gcloud auth login
PROJECT_ID=<your-project-id>
LOCATION=us-central1
REPO=agentwatch-models
GITHUB_REPO=all3n2601/AgentWatch
SA=agentwatch-model-ci@$PROJECT_ID.iam.gserviceaccount.com
gcloud config set project $PROJECT_ID
PROJECT_NUMBER=$(gcloud projects describe $PROJECT_ID --format='value(projectNumber)')

gcloud services enable artifactregistry.googleapis.com iamcredentials.googleapis.com

# 1. The repository (generic format holds arbitrary model files)
gcloud artifacts repositories create $REPO --repository-format=generic --location=$LOCATION \
  --description="AgentWatch attribution models"

# 2. A service account that may only write to that repository
gcloud iam service-accounts create agentwatch-model-ci
gcloud artifacts repositories add-iam-policy-binding $REPO --location=$LOCATION \
  --member="serviceAccount:$SA" --role=roles/artifactregistry.writer

# 3. Let GitHub Actions runs of this repository on main act as that account
gcloud iam workload-identity-pools create github --location=global
gcloud iam workload-identity-pools providers create-oidc github --location=global \
  --workload-identity-pool=github --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository=assertion.repository,attribute.ref=assertion.ref" \
  --attribute-condition="assertion.repository=='$GITHUB_REPO' && assertion.ref=='refs/heads/main'"
gcloud iam service-accounts add-iam-policy-binding $SA --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.repository/$GITHUB_REPO"

# 4. Repository variables (not secrets: none of these grants access by itself)
gh variable set GCP_PROJECT_ID --body "$PROJECT_ID"
gh variable set GCP_LOCATION --body "$LOCATION"
gh variable set GCP_ARTIFACT_REPOSITORY --body "$REPO"
gh variable set GCP_SERVICE_ACCOUNT --body "$SA"
gh variable set GCP_WORKLOAD_IDENTITY_PROVIDER \
  --body "projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/providers/github"
```

The push step runs only when `GCP_WORKLOAD_IDENTITY_PROVIDER` is set and the run is on `main`.
Check a push with:

```sh
gcloud artifacts packages list --repository=$REPO --location=$LOCATION
gcloud artifacts versions list --package=attribution-candidate --repository=$REPO --location=$LOCATION
```

## Slack alerts

Create a Slack incoming webhook for the channel, then store it as the repository secret
(the same name the dataset DAG reads from `.env`):

```sh
gh secret set AGENTWATCH_ALERT_SLACK_WEBHOOK_URL
```

Alerts on `main` and manual runs:

- the verdict after every run that reached it: eligible or not, failed gates, bias result on
  test, where the model went, and the run link. A clean channel therefore means no run happened.
- a failure alert when training, validation or a gate stops the pipeline before a verdict.
- a registry push failure, reported in the verdict message.

The webhook URL is a secret; the message carries gate names and reasons, never data or
credentials.

## Verification status

- `ci_report.py`: 83 unit tests (`pipelines/model/tests/test_ci_report.py`, 2026-12-07, including
  the champion rule and the four CLI champion states), plus `stage` and `message` run against real
  output of `make model-pipeline-run` on 2026-11-15 (before the champion rule existed).
- The workflow passes `actionlint`. Its champion-reading step is covered only by a fake `gcloud`
  (`pipelines/model/tests/test_champion_step.py`, 22 tests: found, none, unknown, not read, the
  same-second tie-break). Its first version was **not** verified: it never created the download
  destination, which real `gcloud artifacts generic download` requires, so a found champion would
  always have read as unknown; the fix and its regression test came afterwards, and the fake models
  that rule rather than proving it. Live (2026-12-07/08): the step ran with real `gcloud` in
  run 47948240221 and read the real champion (`CHAMPION_MODE: found`); that run promoted nothing.
  **Not run on GitHub:** the promotion branch (an eligible model on the same dataset and split as
  the champion) and the `none`, `unknown` and `not_read` paths. The missing-package error text from
  a real registry is unverified. A push to the real registry by this workflow ran earlier (the
  reference push of run 47920813687); the Model pipeline's own Slack verdict message is not
  separately recorded here as delivered.
- The repository's required checks (`javascript`, `python`, `go`, `infrastructure`) are
  unchanged; this workflow is not required, so a failure here does not block merging.
