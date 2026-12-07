# AgentWatch model pipeline image and registry

One image runs the whole model pipeline with the repository's own make targets, and every run
ends by pushing the evaluated model to a model registry. Until the team's GCP model registry
and its credentials exist, MLflow's model registry on the local tracking database stands in for
it.

```sh
make model-pipeline-image   # docker build -f pipelines/model/Dockerfile -t agentwatch-model-pipeline .
make model-pipeline-run     # outputs, figures and the MLflow database in .data/model-pipeline/
```

## What the image runs

[`pipelines/model/run_pipeline.sh`](../pipelines/model/run_pipeline.sh), stopping at the first
failure:

1. `make pull-dataset TARGET=data/datasets`: dataset v4 (`steps-v1.4+0281b301593d`) from the
   public DVC remote (no login).
2. Rebuild `split-v5` from the release under `eval-contract-v5` and check its SHA-256 against
   the evaluated split (`5d8287dc…`); a different file stops the run. The model's 18 inputs
   include the `step-features-v2` counter features, which only `steps-v1.4` and later releases
   hold; before dataset v4 the pipeline trained on dataset v1's `split-v3`.
3. `make train-candidates`, `make calibrate`, `make bias-check`, `make model-analysis` on that
   split, with the packaged settings (`training.toml`, `calibration.toml`, `bias.toml`).
4. `make register-model`: push the model to the registry.

Every step passes the kept `pipelines/model/evaluation-contract-v5.toml` (`--contract` for the
split, `EVALUATION_CONTRACT` for the make targets) and the frozen `steps-v1.4.pbtxt` schema
(`--frozen-schema`, `VALIDATION_SCHEMA`), not the live contract and schema, and `make calibrate`
also gets the kept `overhead-evidence-v5.toml` (`OVERHEAD_EVIDENCE`). The script also exports
`AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v2`: the pipeline trains and scores the inputs
that variable names, by default the current `step-features-v3` (20 inputs), and the evaluated
model was trained on `step-features-v2`'s 18; a `steps-v1.4` release has no v3 columns. The
opt-in `step-features-v5` (57 inputs, [ADR 0025](adr/0025-step-features-v5-live-step-timings.md))
needs a `steps-v1.7` release (`make dataset DATASET_SCHEMA=steps-v1.7`) and is selected with
`AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`,
`VALIDATION_SCHEMA=pipelines/validation/schema/steps-v1.7.pbtxt` and
`EVALUATION_CONTRACT=pipelines/model/evaluation-contract-v9.toml` (proposed); the orchestrated
pipeline does not run it.

The live contract is `eval-contract-v7` (`split-v7` of `steps-v1.5`,
[ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)); `eval-contract-v6` (`split-v6`,
[ADR 0021](adr/0021-split-v6-two-new-test-tasks.md)) is kept beside it. A `split-v5` file read
with either is refused. The pipeline keeps reproducing the evaluated model this way until a
`steps-v1.5` release and its `split-v7` exist (2026-12-05: neither is built); then it moves to
that dataset, its `split-v7`, 20 inputs, the live contract and the live overhead declaration
(`overhead-evidence-v10`, which accepts the three protocol v6 verdicts). Under
`eval-contract-v7`, `make calibrate` also reports
`metrics.reported.cpu_sandbox_recall_by_model_server_reading`, which is never a gate
([evaluation contract](evaluation-contract.md)).

The image is `ghcr.io/astral-sh/uv:python3.13-bookworm` pinned by digest, with `libgomp1` for
LightGBM and `make`; the locked environments are installed at build time (`uv sync --frozen`),
and it runs as a non-root user. Its build context leaves out local data, results, environments
and the git directory (`pipelines/model/Dockerfile.dockerignore`), so DVC runs without git
(`core.no_scm`). Mount a folder at `/agentwatch/.data` to keep the results; the run writes
nothing outside it and the container.

## Registry rule and rollback

`make register-model` ([`register_model.py`](../pipelines/model/src/agentwatch_model/register_model.py))
follows [`registry.toml`](../pipelines/model/src/agentwatch_model/registry.toml) (`registry-v2`):

- It refuses a candidates folder that is not an evaluated test report, a classifier that does
  not match its report's hash, an unfitted calibration, or a calibration of another training
  version. It needs the bias report (`make bias-check`); `NO_BIAS_REPORT=1` (`--no-bias-report`)
  pushes without one, tagged `bias_test_outcome = unavailable`.
- A model is registered once per **identity**: training and calibration versions, split
  SHA-256, dataset version and classifier SHA-256. A rerun of the same model returns the
  existing version and changes no alias, so reruns cannot erase the rollback target.
- Each new version is one run in the `agentwatch-registry` experiment (model files, serving
  contract, calibration, reports), tagged with its identity, test macro F1, `blocks_promotion`,
  eligibility and bias outcome; `candidate` moves to it.
- `champion` moves to it only when it is **eligible** (no failed contract or calibration gate,
  no failed bias check on test, not blocking promotion, and a test split whose report is
  `held_out` evidence in `test_split_uses`), was scored on the **same split and
  dataset** as the current champion, and its test macro F1 is at least the champion's
  (`max_macro_f1_drop = 0`). Otherwise the champion stays (the automatic rollback), with the
  reason in `.data/registry/registration.json`. `make rollback-model` points `champion` back at
  the version it replaced.

While every model blocks promotion (a contract gate does not pass: the image gives
`make calibrate` no overhead verdict or latency report, so those two gates stay
`not_evaluated`), no version is `champion`; `candidate` is the newest evaluated model. Serving must refuse versions tagged
`blocks_promotion = true` ([serving contract](model-serving-contract.md)).

A registered version's `source` is where its artifacts were logged: inside the image that is
`/agentwatch/.data/mlflow/artifacts/...`, which `make model-pipeline-run` mounts from
`.data/model-pipeline/` on the host, so open that tracking database from the same layout. On a
Linux host the bind mount is written by the image's user (uid 10001); give that uid write access
to `.data/model-pipeline/` first (Docker Desktop on macOS needs nothing).

## Regression comparison across splits

The registry compares a model only with a champion scored on the same split, so a pair evaluated
on an earlier split is never compared there. The contract's `[promotion]` check
(`regression_references`, `max_macro_f1_drop`, `max_clean_none_rate_drop`, `max_mae_increase`)
is run with `make compare-models SPLIT=<split.json> CANDIDATE=<pair folder>
REFERENCES="<pair folders>"`
([`compare_models.py`](../pipelines/model/src/agentwatch_model/compare_models.py),
`model-regression-comparison-v1`). A pair folder is a `train-candidates` output. Each pair is
scored on the split's test rows with the inputs of the feature definition its preprocessing
records, through the report builder `train-candidates` uses, and nothing is fitted. A pair is
refused when its model, preprocessing or prediction files do not match the hashes its report
records, when its preprocessing disagrees with the report on classes or iterations, or when any
test task group of the split was one of its own training or validation groups. On the split a pair was evaluated
on, every recorded test prediction's step, label and excess fraction, and the report's macro F1,
clean `none` rate, MAE and rules macro F1, must come back (within 1e-9); the record's
`reproduced_own_report` says whether that check ran, and it is false for a pair whose report
records another split or none. Pass
`EVALUATION_CONTRACT` and `VALIDATION_SCHEMA` for the split's contract and frozen schema, as for
`make train-candidates`. The results go to a new folder (`COMPARISON_OUTPUT`, default
`.data/model-comparison`; an existing folder is refused): `comparison.json` and each pair's
report. It exits 0 when every reference passes or there is no reference (`not_compared`), 1 when
any limit fails or cannot be judged, and 2 when an input is refused. It compares the uncalibrated
candidate reports, which registration also reads. The first results are in
[the 2026-12-05 comparison](model-evaluation/2026-12-05-regression-comparison/README.md).

## Run of 2026-11-15

`make model-pipeline-image` then `make model-pipeline-run` on a laptop (Docker, arm64): the image
built in about 40 s and the run took about 20 s. The rebuilt `split-v3` matched (`OK`), and the
model it trained is byte-identical to the local `training-v3+71c4dd58` run (same `classifier.txt`
and `predictions.jsonl`; test macro F1 0.790). It was registered as version 1 of
`agentwatch-attribution` under `candidate`, tagged `blocks_promotion = true`; `champion` was not
set, because it blocks promotion and the bias check fails on test ([model bias](model-bias.md)).

## CI, alerts and the GCP registry

[Model CI/CD](model-ci.md) runs this image on GitHub Actions, alerts Slack and pushes eligible
models to GCP Artifact Registry. It needs the one-time setup in that document.

## Still needed

- Run the workflow once on GitHub with the GCP variables and the Slack secret set, and record
  the result (the workflow and message are verified locally only).
- A run of the new champion comparison on GitHub: the workflow now reads the champion package's
  newest version and promotes only a model that is at least as good on the same dataset and split
  ([model CI](model-ci.md#what-gets-pushed)); it has not run there yet. There is still no champion
  pointer (the MLflow database is rebuilt in each run).

Follow-ups that change shared CI or are optimisations: building the image and running hadolint
in CI, pinning the apt packages, and copying the lockfiles before the source so a code change
does not reinstall every dependency layer.
