# Regression comparison of the 2026-12-04, split-v6 and split-v7 pairs, 2026-12-05

The evaluation contract's `[promotion]` section asks that a candidate not regress against its
reference models, "compared on the same frozen test split and dataset version"
(`regression_references`), within three limits: a macro F1 drop of at most 0.01, no drop in the
clean `none` rate (`max_clean_none_rate_drop = 0.0`) and an MAE increase of at most 0.01. Rohit
asked for this comparison on #138 (blocking point 2). It had never run: the split-v6 and split-v7
pairs were each registered in a new local registry, and `register_model` does not compare a pair
with a champion scored on another split.

The comparison was made with `python -m agentwatch_model.compare_models`
(`make compare-models`, method `model-regression-comparison-v1`;
[model pipeline](../../model-pipeline.md#regression-comparison-across-splits)). Nothing in this
folder is accepted or promoted.

## Pairs

| Pair (split it was evaluated on) | Dataset | Inputs | Classifier SHA-256 |
| --- | --- | --- | --- |
| 2026-12-04 pair (`split-v5+c98bdd1fd1b1`) | `steps-v1.4+0281b301593d` | 18, `step-features-v2` | `5f5124fc89b2…` |
| split-v6 pair (`split-v6+ae8fa086c3b4`) | `steps-v1.4+5b53b93abed8` | 18, `step-features-v2` | `ea7c5bd0bebb…` |
| split-v7 pair (`split-v7+8f30a508bba3`) | `steps-v1.5+6e19097f890b` | 20, `step-features-v3` | `6b91c4b564b6…` |

All three are `training-v3+71c4dd58`. Each `comparison.json` records every pair's model file,
preprocessing and report SHA-256 in full under `pairs`.

## Checks before scoring

- **No pair was scored on tasks it learned from.** A pair is refused when any test task group of
  the split was one of its training or validation groups, read from its own recorded report.

  | Task | split-v5 | split-v6 | split-v7 |
  | --- | --- | --- | --- |
  | `fix-config-precedence` | test | test | test |
  | `fix-median-even` | test | test | test |
  | `fix-window-count` | test | test | test |
  | `fix-duration-hours` | none | test | test |
  | `fix-page-offset` | none | test | test |
  | `fix-fahrenheit-offset`, `fix-mean-empty`, `fix-slug-case` | train | train | train |
  | `fix-export-separator`, `fix-limit-default`, `fix-password-minimum`, `fix-price-rounding`, `fix-tag-spaces` | none | train | train |
  | `fix-rank-ties` | none | validation | validation |

  The 2026-12-04 pair trained and validated only on `fix-fahrenheit-offset`, `fix-mean-empty`
  and `fix-slug-case`; the split-v6 pair's groups are the same under split-v7.
- **Each pair's files are the ones it recorded.** The classifier, regressor, preprocessing and
  predictions must match the SHA-256 the pair's report records, and the preprocessing's classes
  and iterations must match the report's model record.
- **Each pair loads as evaluated.** On the split a pair was evaluated on, its recorded test
  report (macro F1, clean `none` rate, MAE, rules macro F1) and every recorded test prediction
  must come back exactly, or the pair is refused. All three passed
  (`reproduced_own_report: true`). `split-v5-own/` exists only for that check of the 2026-12-04
  pair; it compares nothing (`not_compared`).

## Results

Macro F1 is over the four classes on single-class test steps, as registration reads it. A drop
is the reference's value minus the candidate's, and an increase the candidate's minus the
reference's, so a negative drop or increase means the candidate scored better.

### split-v6 (`eval-contract-v6`, 24,189 scored test steps, 7,347 clean)

| Pair | Macro F1 | Clean `none` rate | MAE | Rules macro F1 |
| --- | --- | --- | --- | --- |
| 2026-12-04 pair | 0.82758 | 0.99918 (6 of 7,347 not `none`) | 0.08370 | 0.20926 |
| split-v6 pair (candidate) | 0.91120 | 0.99891 (8 of 7,347 not `none`) | 0.07164 | 0.20926 |

**The split-v6 pair fails against the 2026-12-04 pair** on the clean `none` rate alone: a drop
of 0.00027 (two more clean steps not predicted `none`), where the limit is no drop. Its macro F1
is 0.0836 higher and its MAE 0.0121 lower, both within their limits.

### split-v7 (`eval-contract-v7`, 30,450 scored test steps, 9,287 clean)

| Pair | Macro F1 | Clean `none` rate | MAE | Rules macro F1 |
| --- | --- | --- | --- | --- |
| 2026-12-04 pair | 0.82147 | 0.99935 (6 of 9,287 not `none`) | 0.08941 | 0.21020 |
| split-v6 pair | 0.90864 | 0.99914 (8 of 9,287 not `none`) | 0.07357 | 0.21020 |
| split-v7 pair (candidate) | 0.91260 | 0.99935 (6 of 9,287 not `none`) | 0.06996 | 0.21020 |

**The split-v7 pair passes against both references.**

| Reference | Macro F1 drop | Clean `none` rate drop | MAE increase |
| --- | --- | --- | --- |
| 2026-12-04 pair | −0.0911 | 0.0 | −0.0195 |
| split-v6 pair | −0.0040 | −0.0002 | −0.0036 |

### Per test task

Macro F1 (four classes), with the rules on the same rows. Recall per class is in each pair's
report under `gates.unseen_tasks.per_test_task_group`. `fix-duration-hours` and `fix-page-offset`
are the two test tasks added with split-v6.

| Split | Task | 2026-12-04 pair | split-v6 pair | split-v7 pair | Rules |
| --- | --- | --- | --- | --- | --- |
| split-v6 | `fix-config-precedence` | 0.905 | 0.915 | | 0.201 |
| split-v6 | `fix-duration-hours` | 0.705 | 0.911 | | 0.214 |
| split-v6 | `fix-page-offset` | 0.741 | 0.930 | | 0.217 |
| split-v6 | `fix-window-count` | 0.875 | 0.881 | | 0.200 |
| split-v7 | `fix-config-precedence` | 0.895 | 0.914 | 0.917 | 0.202 |
| split-v7 | `fix-duration-hours` | 0.729 | 0.903 | 0.910 | 0.214 |
| split-v7 | `fix-median-even` | 0.798 | 0.900 | 0.906 | 0.209 |
| split-v7 | `fix-page-offset` | 0.749 | 0.922 | 0.928 | 0.216 |
| split-v7 | `fix-window-count` | 0.861 | 0.891 | 0.890 | 0.207 |

On the two new tasks the 2026-12-04 pair's `cpu_sandbox` and `retrieval` recall is low: on
split-v6, 0.329 and 0.253 on `fix-duration-hours` and 0.392 and 0.294 on `fix-page-offset`. The
split-v6 pair's are 0.738 and 0.925, and 0.845 and 0.915. On split-v6 rows (and split-v5's),
`fix-median-even` holds only `none` and `inference` steps, so its four-class macro F1 is
undefined; its recall is 0.964 (`inference`) and 0.999 (`none`) for both pairs.

## Limitations

- **Uncalibrated reports.** The comparison judges the candidate reports `train-candidates` writes,
  which registration and the contract's limits read. Calibration and abstention are not compared.
- **A fail is a fact under the declared limit.** The clean `none` limit allows no drop, and the
  split-v6 result is reported as a fail. No limit was changed.
- **Test-split uses.** The comparison scores test rows but evaluates no new candidate: it is the
  reference check of the candidates' own evaluations, so no entry was added to
  `pipelines/model/test-split-uses.toml`. That is a proposed reading; reviewers may disagree.
- **Observed differences only.** The pairs differ in training rows, dataset release and inputs, so
  no difference is attributed to any one of them.
- **Where it ran.** WSL Ubuntu on the RTX 5070 laptop (CPU only), from a copy of
  `feature/model-regression-comparison` on WSL's own disk, on 2026-12-05. The pair folders are the
  operator's local `train-candidates` outputs; their hashes are in each `comparison.json`.

## Files

- `split-v5-own/`: the 2026-12-04 pair on its own split (reproduction check only).
- `split-v6/`: the split-v6 pair against the 2026-12-04 pair on `split-v6+ae8fa086c3b4`.
- `split-v7/`: the split-v7 pair against the split-v6 and 2026-12-04 pairs on
  `split-v7+8f30a508bba3`.

Each folder holds `comparison.json` (the limits, every pair's identity and headline values, and
each comparison's checks) and one report per pair, the full report on that split's test rows. A
pair is labelled by the split it was evaluated on and the first 8 digits of its classifier
SHA-256 (`split-v6+ae8fa086c3b4-ea7c5bd0-report.json`), since two pairs can be evaluated on one
split. The folder passes `check-redaction`.
