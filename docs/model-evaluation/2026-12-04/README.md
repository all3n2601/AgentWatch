# First step-features-v2 pair: calibration, bias check and local registry, 2026-12-04

The pair `training-v3+71c4dd58` (classifier `5f5124fc…`, regressor `bc9fd092…`) with
`calibration-v1+08119e78`, trained on `split-v5+c98bdd1fd1b1` of `steps-v1.4+0281b301593d`
and evaluated under `eval-contract-v5`. The files here are redacted copies of the operator's
outputs; their originals stay with the operator.

**Every test-split number here is development evidence, not independent held-out evidence.**
`split-v5`'s test tasks were seen before the `step-features-v2` design was fixed, and eight
recorded evaluations had scored them by then (the ledger is
`pipelines/model/test-split-uses.toml`). A promotion claim needs a test split frozen from newly measured runs.

## Status: not promoted

- The `make calibrate` run below read `overhead-evidence-v5` (declaration hash `8abcd9b6`),
  which proposed all three protocol v2 overhead verdicts. It recorded 11 of 11 gates `pass` and
  `blocks_promotion: false`. Those committed outputs are unchanged.
- The GPU Ollama and GPU vLLM measurements do not meet protocol v2 as written
  ([facts](../../instrumentation-overhead/2026-12-04/README.md)), and on PR #132 the
  promotion-check owner did not accept them. #132's withdrawal of them never reached main:
  `overhead-evidence-v5.toml` is kept unchanged there and still lists them, so the
  `instrumentation_overhead` gate's `pass` here rests on two measurements that cannot count under
  the strict rule. At #132's last review the promotion-check owner did not accept measurement
  1 either (its host checks list only the ten busiest processes), so none of the three stands.
  Whether `eval-contract-v5`'s declaration is corrected is open. Nothing was recalibrated or
  measured again.
- The `attribution_latency` gate's `pass` rests on a session that is deviated, so it does not
  stand as promotion evidence either
  ([session](../../attribution-latency/2026-12-04-real-pair/README.md)).
- **The MLflow "champion" is a local registry entry only, not a deployed promotion.**
  `register-model` wrote version 1 of `agentwatch-attribution` to the operator's local MLflow
  SQLite store in WSL and pointed `candidate` and `champion` at it. There was no earlier
  champion, so there is no rollback target (`make rollback-model` refuses with "There is no
  previous champion to roll back to"). It was registered while the overhead gate counted
  measurements 2 and 3, on a deviated latency session and on development-evidence test
  results, so it does not stand as promotion evidence. Nothing in these outputs shows a
  push to the GCP registry. The registry entry and files are kept, not deleted.
- **Do not serve these files.** `calibration.json` here records `blocks_promotion: false`, so a
  worker given this folder reports `ready_promoted`
  ([attribution serving](../../attribution-serving.md)), and the local `champion` alias still
  points at version 1. Neither is a promotion. Serve the pair only after recalibrating it on
  evidence that counts.
- A declaration's verdicts are accepted only through approval of the pull request that adds
  them by the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check
  owner, Rohit (r7bb). Until both approve, they are proposals.

## Timeline (UTC, 2026-12-04)

| Time | Event | Source |
| --- | --- | --- |
| 22:32:54 | Candidates trained (`make train-candidates`) | file modification times of `candidates/` |
| 22:35:43 | Bias check written (`make bias-check`) | file modification times of `bias/` |
| 23:14:29 to 23:25:53 | Overhead attempts, protocol v2 | [attempt notes](../../instrumentation-overhead/2026-12-04/README.md) |
| 23:28:04 to 23:29:35 | Real-pair latency session | [session files](../../attribution-latency/2026-12-04-real-pair/README.md) |
| 23:32:23 | `overhead-evidence-v5` committed (`01d4071`) | git committer date |
| 23:32:30 | Latency report copied beside the calibration inputs | file modification time |
| 23:34:40 | `calibration.json` and `report.json` written | file modification times |
| 23:34:42.34 to 23:34:42.38 | Calibration MLflow run `9a7294d9…` | MLflow store `runs` table |
| 23:34:52.23 to 23:34:52.26 | `register-model` MLflow run `a0c80007…` | MLflow store `runs` table |
| 23:34:52.28 | Model version 1 created; `candidate` and `champion` set | MLflow store `model_versions` table |
| 23:35:09 | Results recorded in the checklist (`40acf96`) | git committer date |

File modification times are the operator's file system's, read as UTC; the MLflow times are
the store's own start and end times.

## Gates and the rule baseline (development evidence)

`calibration-report.json` holds every gate. The comparison with the rule baseline
(`rules-v1+1bf54c19`, the first incumbent under `[promotion] first_incumbent = "rule_baseline"`)
is in its gates, on the same test split:

| Measure (test split) | Model | Rules | Gate |
| --- | --- | --- | --- |
| Macro F1, overall (`gain_over_rules`, gain at least 0) | 0.894 | 0.202 | pass |
| Macro F1, mixed contention, 268 steps (`mixed_contention_gain`, gain at least 0.10) | 0.514 | 0.051 | pass |
| Macro F1 (defined classes), held-out `prefill-flood-openai-chat-v1`, 275 steps | 0.987 | 0.249 | reported |
| Macro F1, test task group `fix-config-precedence` | 0.905 | 0.201 | reported |

- `[promotion]` also compares the clean-step `none` rate (must not drop) and MAE (at most
  +0.01). The rules have no regressor, so MAE has no rule-baseline value. **No output holds the
  rule baseline's clean-step `none` rate on this split**, so that comparison is missing; it
  needs `make rule-baseline` on the split's data, which was not run. The model's clean-step
  `none` rate is 0.998 (3,787 steps).
- `register-model` compared only against an MLflow champion, and there was none.

## Bias check (development evidence)

`bias-report.json` (`bias-v1+e34e795d`) compares unweighted `training-v2+fd027e8a` with
condition-weighted `training-v3+71c4dd58` on this split. Worst slice disparity, against the
0.10 limit:

| Model | Validation | Test |
| --- | --- | --- |
| `training-v2+fd027e8a` (unweighted) | 0.075 | 0.081 |
| `training-v3+71c4dd58` (condition-weighted, the evaluated pair) | 0.071 | 0.074 |


- Its decision, made on validation, is "no slice is flagged on validation; no mitigation
  needed", selecting the unweighted model. The pair evaluated here is `training-v3`, the
  packaged `training.toml` adopted earlier (see [model bias](../../model-bias.md)); the
  re-run decision did not change it.
- On test, `training-v3`'s outcome is `pass`, which `register-model` read. The 0.081 reported
  earlier in the checklist is the unweighted `training-v2`'s worst test disparity, not the
  evaluated pair's.

## Files

| File | Original SHA-256 | Committed copy |
| --- | --- | --- |
| `calibration.json` | `93785e38e3aae4e58f6552bb20ac66a717ce499e7f9b15ebf6d2f666b3e9f725` | unchanged |
| `calibration-report.json` (`report.json`) | `f4162bacc5fd4d9a0054f6c8658179d16bd100ad83696efbd983982b941210c7` | unchanged |
| `bias-report.json` (`bias/report.json`) | `1be271bfec9b94df6408349df84c372fd8ec3dfab1934e27e1c0b637af9b0d82` | unchanged |
| `registration.json` | `e14c4341c7e8a207ad1eccdaf12c007492094ff15f9d80087c4190ae5dba3045` | MLflow source path replaced; `3c60bf83a37e…` |
| `register.log` | `e94927a7f4740e9e4c655d75d1595a22adfb070cdfd5a97652a36bc7c1cde8bc` | MLflow source path replaced; `7f482f3da921…` |
| `calibrate.log` | `e3b26a7422cc7e4ebc71bf1d63148024dafcc4ae3d243759d0f21858b9a2ea1e` | unchanged |

- `redaction.json` and `text-redaction.json` record each file's original and committed SHA-256.
  The folder passes `python -m agentwatch_agent check-redaction`.
- `withheld-files.sha256` lists the model files, predictions, figures, training settings,
  tracking files, the candidates report and the latency report as given to `make calibrate`
  (`43b32e1a…`), which are not committed.
