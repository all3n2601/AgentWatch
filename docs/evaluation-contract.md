# AgentWatch evaluation contract

Status: `eval-contract-v4` (identifier `cea1ed2a`, which both `split-v4` splits,
`split-v4+4191d0481638` and `split-v4+5d63eb1143b5`, record), accepted. Benoy decided it on
2026-12-04; `status = "accepted"` is set in the pull request that adds it, so the identifier that
results record does not move at merge. That pull request's approvals, on this version, are the
acceptance record. It changes only the split: `[splits]` selects `split-v4` and its assignment file
`split-assignment-v4.toml`, which keeps every `split-v3` rule and adds `fix-config-precedence` as a
second recorded test task ([ADR 0019](adr/0019-split-v4-second-test-task.md)). Every threshold and
every other value is `eval-contract-v3`'s, and so `eval-contract-v2`'s. Thresholds live in
`pipelines/model/evaluation-contract.toml`.

`eval-contract-v3` (identifier `1cab0cbe`) is kept unchanged as
`pipelines/model/evaluation-contract-v3.toml`. Rohit proposed it with Benoy on 2026-11-11 and it
was accepted in #70 on 2026-11-12. It selects `split-v3` and `split-assignment-v3.toml`
([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md)); the M02-M04 results on
dataset v1 were recorded under it.

`eval-contract-v2` (identifier `9b55506c`) is kept unchanged as
`pipelines/model/evaluation-contract-v2.toml`. Rohit confirmed it in writing on 2026-11-10 by
[approving PR #59](https://github.com/all3n2601/AgentWatch/pull/59#pullrequestreview-5846813656). It adopts items 1, 3 and 4 of
[the v2 proposal](evaluation-contract-v2-proposal.md). Item 2, the multi-resource metric and the
rule for scoring a `mixed` step, is Rohit's M02 decision from the same approval, implemented in
code as `mixed-scoring-v1` ([the rule baseline](rule-baseline.md)) rather than in the contract
file, so the frozen identifier and the published split identities do not change.
`eval-contract-v1` (identifier `3022770b`) is kept unchanged as
`pipelines/model/evaluation-contract-v1.toml`. Splits and results made under either earlier
version still rebuild with its file.

These targets are fixed before any evaluation so that no threshold is tuned to held-out results.
Each value's basis is **Plan** (from the planning documents), **Plan, metric chosen here** (the
plan sets an aim and this contract picks the exact metric), or **Proposed** (no supporting data;
must be accepted or changed before first use).

## Dataset and splits

Uses `steps-v1.3` or a later compatible minor version (`steps-v1.x`, which only adds columns),
the label rules `labels-v1.1` and `labels-v2` (a release is accepted when every label version it
holds is listed), the classes `none`, `cpu_sandbox`, `inference`, and `retrieval`, and the
`split-v4` split from [the data card](data-card.md): grouped by `task_group`, with the frozen
assignment file `split-assignment-v4.toml` declaring the test task groups (`fix-window-count`,
`fix-median-even` and `fix-config-precedence`), the held-out injection
methods, the feature definition split (`step-features-v1`) and the natural-overload sweeps held
out of every split; other groups keep their `split-v1` hash position under the 70/15/15
fractions, and whole experiments of a training task go to validation by their `split-v3` hash
position, kept under `split-v4` ([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md),
[ADR 0019](adr/0019-split-v4-second-test-task.md)). `mixed`
is a `labels-v2` label value outside the four prediction classes. The test split contains
`measured` runs only and is frozen, with its hash recorded, before any tuning. Label versions do
not follow the schema's compatible-minor rule: any other label version needs a contract change.
Tuning, calibration, and the abstention threshold use the validation split only.

`eval-contract-v2` used `split-v2` (`split-assignment.toml`), which splits every row. To rebuild
its splits, pass `pipelines/model/evaluation-contract-v2.toml`.

`eval-contract-v1` evaluated `steps-v1.1` or later with exactly `labels-v1.1` and `split-v1`
(70/15/15 grouped by `task_id`). To rebuild its splits and results, pass
`pipelines/model/evaluation-contract-v1.toml` and `pipelines/validation/schema/steps.pbtxt`
(see [the data card](data-card.md#splits)).

| Requirement | Basis |
|---|---|
| At least one injection method and unseen tasks appear only in the test split | Plan |
| Mixed-contention cases appear in the test split | Plan |
| At least 30 test steps per class, 100 `clean`, and 30 mixed-contention; otherwise the dependent gate is inconclusive. Splits record this as `class_balance`, counting steps labeled `mixed` for the mixed minimum | Proposed |
| No single feature has a one-vs-rest AUC above 0.98 for `label_resource` on the training split; otherwise evaluation is blocked. A step is a positive for every class in its `label_resources` | Proposed |

The leakage check exists because on the CPU and coding data `label_resource` equals
`rule_prediction` on every row and `queue_fraction` nearly separates the classes. On the first
`split-v2` split (`split-v2+febe942a2b59`, dataset v1) the check passed, with an observed
maximum of 0.974242 (`queue_seconds`, `retrieval`) against the 0.98 bound. On the first `split-v3` split (`split-v3+932b2df410a7`, dataset v1) it also passed.

## Gates

| Gate | Threshold | Basis |
|---|---|---|
| Primary metric | Resource macro F1 over all four classes; an abstention counts as a miss | Plan |
| Gain over rules, mixed contention | At least +0.10 absolute macro F1 over `rule_prediction` | Plan, metric chosen here |
| Gain over rules, overall | Macro F1 not lower than the rule baseline | Proposed |
| Clean-step correctness | At least 95% of `clean` steps predicted `none`, and at least 95% of `baseline` and `clean` steps together; an abstention counts as a miss | Plan |
| Regression error | MAE of `label_excess_fraction` at most 0.10, and lower than constant training-mean and constant-zero predictors | Proposed |
| Calibration | Top-label ECE at most 0.05, 10 equal-width bins, all test steps before abstention | Proposed |
| Abstention | At most 20% of steps, overall, per true class, and on the mixed-contention subset | Proposed |
| Instrumentation overhead | Median step wall-time increase at most 5% versus uninstrumented runs | Proposed |
| Attribution latency | p95 at most 15 s from step completion to visible attribution | Plan, metric chosen here |

The clean-step gate is applied to `clean` steps alone because `baseline` steps are the reference
the label noise threshold is computed from, so they pass almost by construction.

Some gates cannot be evaluated yet and are reported as not evaluated until their evidence exists:

| Gate | Needs |
|---|---|
| Unseen tasks, and task-grouped bootstrap intervals | More than one task per split: dataset v1 has one training task group, an empty validation split, and an interim `task_id` on CPU and coding rows |
| Held-out injection method, as a model gate | A model evaluated on a split where it is held out; `split-v2` holds out `worker_queue_blocker` and records the check, but no model or rule evaluation has run |
| Mixed-contention gain | At least 30 scored mixed test steps in a split whose test rows share one feature definition; dataset v1's test split mixes two, so evaluation refuses it |
| Calibration, abstention, and validation-dependent gates | A non-empty validation split; dataset v1 has none, so these are inconclusive |

## Promotion

A candidate is promoted only when every gate passes. An inconclusive or not-evaluated gate blocks
promotion. On the same frozen test split and dataset version, the candidate must also not regress
against the incumbent or the best model accepted on that split:

| Comparison | Limit | Basis |
|---|---|---|
| Macro F1 | Drops by at most 0.01 | Proposed |
| Clean-step `none` rate | Does not drop | Proposed |
| MAE | Increases by at most 0.01 | Proposed |

The rule baseline is the first classification incumbent. After 5 promotion evaluations on one
test split (**Proposed**), a new test split is frozen from newly measured runs.

Each evaluation report records the contract version and contract hash, the dataset version, the
full `label_version` including its fingerprint, the test-split hash, every gate's outcome (pass,
fail, inconclusive, or not evaluated), per-class precision, recall, and abstention, and 95%
bootstrap intervals for macro F1 and MAE resampled by `task_id`. Failed and inconclusive results
are kept. The contract hash is the first 8 hex digits of the SHA-256 of the parsed TOML serialized
as canonical JSON (sorted keys, no whitespace), so line endings and comment-only edits do not
change it.

## Change policy

Change thresholds only before an evaluation uses them, and bump `version` with every change.
Moving `status` to `accepted` requires review by the dataset owner and the promotion-check owner.
Keep the previous contract file when a new version changes how splits are made, so earlier
splits and results still rebuild (`evaluation-contract-v1.toml`).

### D03 acceptance and evaluation merge conditions (2026-11-10)

PR #59 must not merge until Rohit (M02/promotion-check owner) supplies written
confirmation of `eval-contract-v2` and the final revision has the required two
non-author approvals. The owner's report of verbal acceptance is not that record.
The frozen contract's `status = "accepted"` and hash `9b55506c` are preserved to
avoid silently changing published split identities; this metadata does not prove
that the written merge condition has been satisfied. That condition remains open.

The test split crosses feature definitions: 350 CPU/coding rows use `steps-v1.2`,
while replay rows use `step-features-v1`. Model and rule evaluation now refuse a
combined population with differing feature versions (including present versus
missing identity), with or without mixed-label scoring. A future versioned
split/report design must evaluate compatible populations separately. Model and
serving metadata retain the full label-version set beside the legacy singular field.
