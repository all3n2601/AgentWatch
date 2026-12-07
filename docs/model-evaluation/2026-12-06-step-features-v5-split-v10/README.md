# The step-features-v5 pair's held-out test evaluation on split-v10, 2026-12-06

The first evaluation on `split-v10` ([ADR 0026](../../adr/0026-split-v10-fresh-test-tasks.md)),
whose five test tasks were added and declared test before any of them was recorded. It ran after
`split-v10`, `eval-contract-v10` and `overhead-evidence-v12` were committed (`60de908`). It is
recorded in `pipelines/model/test-split-uses.toml`. Nothing was tuned or rerun after the test
results were read.

**`split-v10` is held-out evidence.** No recorded evaluation had scored any of its test task
groups, so the report's `test_split_uses.evidence` is `held_out` with no reasons (ledger
`test-split-uses-v3`, `343cfc15`; 0 recorded evaluations on this split or on splits sharing its
test tasks).

## Data

- **Recordings.** Two batches of the five new tasks (`fix-festival-days`, `fix-title-sort`,
  `fix-basket-default`, `fix-phone-digits`, `fix-timeout-units`), each declared before it ran:
  - `replay-batch-20261206`: GPU Ollama, cgroup reader on, 180 experiments, all `completed`.
  - `prefill-batch-20261206`: vLLM prefill-flood, 20 experiments, all `completed`.
  - Each batch's solvability, preflight and attempt-1 runs are not evidence.
- **Store.** The DVC v6 store (934 entries) plus the 200 experiments: 1,134 entries. The 200 were
  added with `agentwatch_data.evidence`. After 27 of them, the rest went to a fresh store,
  because `add_experiment` re-reads every stored experiment for each add. The same store-wide
  replay identity check was then applied once: 0 conflicts, 27 entries already stored with
  identical files. The other 173 were copied in.
- **Release.** `steps-v1.7+53429e1e159d`: 111,256 rows, 2,048 rejections. `steps.parquet` is
  `b68334bdc8090d84f38f8df52353ec09ff7548d29bac8bd61fb6164a1ac494d9`. It passed the TFDV gate
  against the committed `steps-v1.7.pbtxt`.
- **Split.** `split-v10+1412566426e7.json`
  (`13b2d6c305060f7f2754233129379d27f3d2fd09cc7dc6051c8fad4a4c36208f`):
  - Train: 49,387 rows. Validation: 14,638 rows. Both are row-for-row `split-v9`'s, compared by
    `(run_id, step_id)`, with the same groups and validation experiments.
  - Test: 16,266 rows of the five new task groups only.
  - `split-v9`'s five test groups are retired (30,615 rows in no split).
  - Leakage, independence and class balance passed. Test class counts: `cpu_sandbox` 333,
    `inference` 826, `retrieval` 1,051, `none` 13,624, mixed 432, clean 4,899.
  - The contract's held-out method count is met (`prefill-flood-openai-chat-v1` only in test).
    The assignment's stricter own check is `not_met`, because `worker_queue_blocker` appears in
    no test row, as it was on `split-v9`.

## Settings and pair

- **Code.** A clean WSL clone of `feature/cpu-contention-live-timings` at `60de908`.
- **Commands.** With `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`, from 22:31:57Z to
  22:39:10Z: `agentwatch_model.train_candidates` (M03, evaluated), `agentwatch_model.calibrate`
  (M04, fitted on validation, no overhead verdict and no latency report given) and
  `agentwatch_model.bias_check` (`bias-v1`). Each used the split above, `eval-contract-v10`
  (`09a7ae79`, `proposed`), `steps-v1.7.pbtxt` and a new MLflow store.

| | Value |
| --- | --- |
| `training_version` | `training-v3+71c4dd58`, classifier stopped on validation at iteration 68 |
| `classifier.txt` | `3ce27601ec3be516f444aad1f508322cd75f52d048edceeda092a2453c652091` |
| `regressor.txt` | `1f5984dcba80af5d57f1862d3499124a7f385712cba31171f19077856268a31f` |
| `preprocessing.json` | `c2e51accf1a526703a13e61e0e04bfab7ee13df7292017642a201e795eca8f31` (57 inputs) |
| candidates `report.json` | `af1396c15b95e2929d6b69e035453d7105fc92a2bd2b2dd1ce5ef7d3e4c6fc9a` |
| test `predictions.jsonl` (M03) | `7f4360c5038b4b411b199600aabfd1a1099967391fdfc80ebf980b0deae0ddc6` |
| `calibration_version` | `calibration-v1+08119e78`, temperature 1.0646, abstention threshold 0.5064 |
| `calibration.json` | `35600551379f4a60fc3d1ac93e591ce5b13eaed8992f4f9ac6d8b984e0331e6a` (`blocks_promotion: true`) |
| calibrated test `predictions.jsonl` | `09cb78d89b5b65c23a91b0aa46703bd7c0a38d84777547e6ca780feacc4f0da3` |
| calibration `report.json` | `9b26247eacda06ae54876a3a1116bc2b7b559f656816e90c3082ab2695db30e3` |
| bias `report.json` | `49e8627a6db49037f4f47ce452256eaa07b267562bc760f811958a8bd0f9d300` |

The classifier and regressor are byte-identical to the [split-v9 pair](../2026-12-06-step-features-v5/README.md),
as expected from identical train and validation rows; so are the temperature and threshold. The
preprocessing and calibration files differ because they record the release and split.

## Contract gates

Nine of eleven gates pass. `instrumentation_overhead` and `attribution_latency` are
`not_evaluated` because no evidence was given to this calibration; the final calibration below
judges them.

| Gate | Result | Limit |
| --- | --- | --- |
| `gain_over_rules` | macro F1 0.916 against the rules' 0.212 | not below the rules |
| `mixed_contention_gain` | 0.508 against the rules' 0.026 on 357 mixed-contention steps | gain at least 0.10 |
| `clean_none_rate` | 0.9998 (4,899 clean steps) | at least 0.95 |
| `baseline_and_clean_none_rate` | 0.9999 (11,494 steps) | at least 0.95 |
| `regression_error` | MAE 0.0652 (training mean 0.2133, zero 0.1750) | at most 0.10 and below both references |
| `calibration` | top-label ECE 0.0062 | at most 0.05 |
| `abstention` | 0.26% overall, 2.5% on mixed contention, at most 2.2% per class | at most 20% in each scope |
| `unseen_tasks`, `held_out_injection_method` | pass (`prefill-flood-openai-chat-v1` counted) | |
| `instrumentation_overhead`, `attribution_latency` | `not_evaluated` | |

The bias check passes on validation and test for both of its models, with no slice flagged. The
pipeline's weighted model (`training-v3+71c4dd58`) has a worst test disparity of 0.058; the
unweighted `training-v2+fd027e8a` has 0.061.

## Per class on the new tasks

Calibrated (abstentions counted as misses), 16,191 scored test steps:

| Class | Recall | Precision | F1 |
| --- | --- | --- | --- |
| `cpu_sandbox` | 0.871 | 0.780 | 0.823 |
| `inference` | 0.879 | 1.000 | 0.936 |
| `none` | 0.983 | 0.991 | 0.987 |
| `retrieval` | 0.979 | 0.867 | 0.920 |

`cpu_sandbox` recall (M03, reported, not gated) is 0.89 over 213 steps with a model server
reading and 0.84 over 120 without one. The earlier `split-v7` pair reads `step-features-v3` rows,
which this release's split does not hold, so it was not scored on these tasks. The comparison
between the two pairs on the same rows stays the one on `split-v9`, which is development evidence.
On the new tasks, `inference` recall (0.879) is below its `split-v9` figure (0.924), as it was
already below the `split-v7` pair's there.

## Final calibration and outcome

After the [latency session](../../attribution-latency/2026-12-06-step-features-v5-split-v10/README.md),
the pair was calibrated again at `9d211bd` (22:49:10Z), the commit recording the
evaluation, the ledger entry and the session. It used `overhead-evidence-v12` with the three
protocol v8 verdicts and the session's report (SHA-256
`cdd68e7b71d2d175e183102a05d9d1c6af3d0fbb960fb91e001c70b8cad5788b`). No threshold changed.

- **All eleven gates pass** and `blocks_promotion` is `false`. `instrumentation_overhead` passes
  with the three protocol v8 verdicts. `attribution_latency` passes with p95 2.54 s over 203
  steps against 15.0 s. The other nine are unchanged from the table above.
- **Same calibration and predictions.** The metrics equal the first calibration's, and the
  calibrated test `predictions.jsonl` is byte-identical (`09cb78d8…`). So this is not a new
  scoring of the test split; it is noted in the ledger entry, not added. The report records ledger
  `test-split-uses-v4` (`585b7966`) with this split's one recorded evaluation, and
  `test_split_uses.evidence` is `held_out`.
- Output hashes:

  | File | SHA-256 |
  | --- | --- |
  | `calibration.json` | `0a0bc6ed7092c0eedb789bfd601c888eaa0e5e774a15bc7d3a9d7639888a819e` |
  | `report.json` | `e1f52cd0b058cb1ad1e6639b72b12fbdb649678f66f7445f81f683816fe92ddf` |
- **Real-run check.** The pair's
  [label-rule real-run check](../../real-run-checks/2026-12-06-step-features-v5-label-rule/README.md)
  passed. The [first real-run check](../../real-run-checks/2026-12-06-step-features-v5/README.md)
  failed its criterion (c) and stands as recorded.

**Outcome.** `register-model` (`registry-v2+63b9fa9b`) registered the pair as version 1 of
`agentwatch-attribution`. It is `eligible` with no failed gate, the bias check passed on test,
and `champion` is 1, because no model was champion before.

The registration tags record:

- dataset `steps-v1.7+53429e1e159d`
- split SHA-256 `13b2d6c3…`
- macro F1 0.919
- identity `a44672268ac21fd9669c17c025b53bdc2e54fc0c8264ef54a4fd33653e311153`

The registry is the local MLflow registry of the evaluation clone, which stands in for GCP. The
release and the store are versioned in DVC (`data/datasets.dvc`, `data/evidence.dvc`).

## Files

The outputs are kept in the operator's `.data/eval-split-v10-20261206/` and are not committed.
That folder holds the candidates, calibration, bias, final calibration, latency report and logs.
The hashes above identify them.
