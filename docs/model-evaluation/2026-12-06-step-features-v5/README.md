# The step-features-v5 pair's test evaluation, 2026-12-06

The one test-split evaluation Benoy authorised for the first `step-features-v5` pair
([ADR 0025](../../adr/0025-step-features-v5-live-step-timings.md)), run after its evidence
declarations were committed (`c486188`): `overhead-evidence-v11`, the
[latency declaration](../../attribution-latency/step-features-v5-pair-declaration.md) and the
[real-run check](../../real-run-checks/2026-12-06-step-features-v5/declaration.md). It is recorded
in `pipelines/model/test-split-uses.toml` (`test-split-uses-v3`). Nothing was tuned or rerun after
the test results were read.

**`split-v9` is development evidence.** Its test task groups are `split-v7`'s, already scored by
ten recorded evaluations on other splits, so the report's `test_split_uses.evidence` is
`development`. Whatever its gates show, `make register-model` keeps this pair out of `champion`
(`registry.toml`, `registry-v2`), and the figures below are not held-out evidence. A promotion
claim needs a test split of new test tasks.

## Settings

- **Code.** A clean WSL clone of `feature/cpu-contention-live-timings` at `c486188`.
- **Data.** Release `steps-v1.7+66d9c40a59b0` (`steps.parquet`
  `8d1d6d7c217209ed992a5f4cb8d6113e410a8feaab740a2cb6c2b956c5aff9d9`), split
  `split-v9+08abb3e976ce.json`
  (`491aa1ba9c08c9b8a4bd3a538933da40c84d2145aa3f0c29df2039b89c05225b`), frozen schema
  `steps-v1.7.pbtxt`, contract `eval-contract-v9` (`2b0704f5`, `proposed`).
- **Commands.** With `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`, from 14:30:58Z to
  14:46:42Z: `agentwatch_model.train_candidates` (M03, evaluated), `agentwatch_model.calibrate`
  (M04, fitted on validation, no overhead verdict and no latency report given) and
  `agentwatch_model.bias_check` (`bias-v1`), each with the split, contract and schema above and a
  new MLflow store.

## Pair

| | Value |
| --- | --- |
| `training_version` | `training-v3+71c4dd58`, classifier stopped on validation at iteration 68 |
| `classifier.txt` | `3ce27601ec3be516f444aad1f508322cd75f52d048edceeda092a2453c652091` |
| `regressor.txt` | `1f5984dcba80af5d57f1862d3499124a7f385712cba31171f19077856268a31f` |
| `preprocessing.json` | `6fc5edf3f252bf775a882ee50bee12b224e5083c4ad681fab1cff2d624d2cf7e` (57 inputs) |
| candidates `report.json` | `423e40469b1b26ae2fee73cdf0ad4982e4a238be0abef0028bc2082664c1308f` |
| test `predictions.jsonl` (M03) | `61d7aa54c31e00592ef9aa17289494814b18da5c73892872878c1996bce7a1c1` |
| `calibration_version` | `calibration-v1+08119e78`, temperature 1.0646, abstention threshold 0.5064 |
| `calibration.json` | `74c48c9d1fc5394f33615292c2e651d24421c31d3b3d343ee13b6d0401a67544` (`blocks_promotion: true`) |
| calibrated test `predictions.jsonl` | `f6aa37a9bcd89e625c5409923441c71d691f9b21a0bd23bd5ee0118a10a40a10` |
| bias `report.json` | `9e8d5b9bf4d4597f76f1778ba0abd64002c1d53b1d44507a3c2a8b63c9b3b44c` |

The classifier and regressor are byte-identical to the exploratory candidate whose validation
results ADR 0025 records: training in evaluated mode chose the same rounds on the same rows.

## Contract gates

Nine of eleven gates pass. `instrumentation_overhead` and `attribution_latency` are
`not_evaluated` because no evidence was given to this calibration; they are judged by the final
calibration after the latency session.

| Gate | Result | Limit |
| --- | --- | --- |
| `gain_over_rules` | macro F1 0.922 against the rules' 0.210 | not below the rules |
| `mixed_contention_gain` | 0.506 against the rules' 0.035 on mixed-contention steps | gain at least 0.10 |
| `clean_none_rate` | 1.000 | at least 0.95 |
| `baseline_and_clean_none_rate` | 0.9999 | at least 0.95 |
| `regression_error` | MAE 0.0647 (training mean 0.2167, zero 0.1764) | at most 0.10 and below both references |
| `calibration` | top-label ECE 0.0023 | at most 0.05 |
| `abstention` | 0.33% overall, 3.5% on mixed contention, at most 1.4% per class | at most 20% in each scope |
| `unseen_tasks`, `held_out_injection_method` | pass | |
| `instrumentation_overhead`, `attribution_latency` | `not_evaluated` | |

The bias check passes on validation and test for both of its models; the pipeline's weighted
model (`training-v3+71c4dd58`) has a worst test disparity of 0.058 (unweighted `training-v2`:
0.083), with no slice flagged.

## Against the current `split-v7` pair

The `split-v7` (`step-features-v3`, 20 inputs) pair of 2026-12-05 was scored on the same 30,450
test rows (same groups, rows and labels; `split-v9` is `split-v7`'s assignment on `steps-v1.7`).
Both calibrated, abstentions counted as misses:

| Measure (test) | `split-v7` pair, 20 inputs | `step-features-v5` pair, 57 inputs |
| --- | --- | --- |
| Macro F1, M03 (argmax) | 0.913 | 0.922 |
| Macro F1, calibrated | 0.912 | 0.920 |
| `cpu_sandbox` recall / precision / F1 | 0.783 / 0.754 / 0.768 | 0.833 / 0.809 / 0.821 |
| `inference` recall / precision / F1 | 0.978 / 0.999 / 0.988 | 0.924 / 0.995 / 0.958 |
| `none` recall / precision / F1 | 0.981 / 0.989 / 0.985 | 0.985 / 0.988 / 0.987 |
| `retrieval` recall / precision / F1 | 0.943 / 0.874 / 0.907 | 0.935 / 0.895 / 0.914 |
| Clean `none` rate | 0.9994 | 1.000 |
| MAE | 0.0700 | 0.0647 |
| ECE (calibrated) | 0.0014 | 0.0023 |
| Abstained, overall | 53 (0.17%) | 100 (0.33%) |
| `cpu_sandbox` recall with / without a model server reading (reported) | 0.68 (133) / 0.80 (683) | 0.70 (133) / 0.86 (683) |

`cpu_sandbox` improves on test as it did on validation. `inference` recall falls from 0.978 to
0.924 (107 missed `inference` steps against 31, 20 of them abstentions against none), so the
gain is not uniform across classes. These are observed differences on a reused, development test
split, not a controlled comparison.

## Final calibration and outcome

After the [latency session](../../attribution-latency/2026-12-06-step-features-v5-pair/README.md)
(`19ba622`), the pair was calibrated again at that commit with `overhead-evidence-v11` and the
session's report (`LATENCY_REPORT`, SHA-256
`2b19327c62469c5546e187ecd717c757e991c7a1c3809181e4ea3e973c074bd6`). No threshold changed.

- **All eleven gates pass** and `blocks_promotion` is `false`. `instrumentation_overhead` passes
  with the three protocol v8 verdicts; `attribution_latency` passes with p95 2.69 s over 203 steps
  against 15.0 s. The other nine gates are unchanged from the table above.
- **Same calibration and predictions.** Temperature 1.0646 and abstention threshold 0.5064 as
  before; the calibrated test `predictions.jsonl` is byte-identical
  (`f6aa37a9bcd89e625c5409923441c71d691f9b21a0bd23bd5ee0118a10a40a10`), so this is not a new
  scoring of the test split and is not added to the ledger (whose hash, `343cfc15`, both reports
  record). `calibration.json`
  `cdf96356f051629e6692675e61072945054cf67f6af999b1747e1454d52dce59`, `report.json`
  `8dd29bebd1e534666cca3cb1fab69ada3da3f2aa1aeb8c0a4685646edbbc3ead`; `test_split_uses.evidence`
  is still `development`.
- **Real-run check: FAIL.** Benoy's pre-promotion
  [real-run check](../../real-run-checks/2026-12-06-step-features-v5/README.md) passed (a) and
  (b) and failed (c): on 16-worker contention, 86.0% of model-call and test steps predicted
  `cpu_sandbox` against the `split-v7` pair's 90.1% on the same 659 steps.

**Outcome.** The pair is not registered: no `make register-model`, no `champion` change, no DVC
tracking or push of its files. It would also have stayed out of `champion` on the development
evidence above. The evidence is kept as recorded; nothing was rerun or re-tuned.

## Files

The outputs are kept in the operator's `.data/eval-split-v9-20261206/` (candidates, calibration,
the final calibration in `calibration-final/`, bias, the latency report and logs) and are not
committed; the hashes above identify them.
