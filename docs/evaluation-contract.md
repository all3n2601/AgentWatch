# AgentWatch evaluation contract

Status: `eval-contract-v7`. Proposed by Benoy Joseph (benoyj20) on 2026-12-05, before any model
was trained or scored on `step-features-v3` rows, and accepted only through approval of the pull
request that adds it by the repository owner and sole CODEOWNER, Allen (all3n2601), and by the
promotion-check owner, Rohit (r7bb); until both approve, it is a proposal. It pins `steps-v1.5`, selects `split-v7` and
`split-assignment-v7.toml` (`split-v6`'s assignment with `feature_versions` naming
`step-features-v3`), and adds one reported metric that is never a gate (`[reported]`, below)
([ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)). Every threshold is
`eval-contract-v6`'s, and so `eval-contract-v2`'s. A model under it takes 20 inputs.

**Promotion budget under `split-v7`: development evidence.** `split-v7`'s test task groups are
`split-v6`'s, and its test rows mix runs recorded before `agent-runner-v6` (the rows `split-v5`
and `split-v6` tested on, with the new inputs null) and new ones. A new split name does not
restart the count of evaluations on the same test tasks, and no code enforces the cap of five. The
evaluations that scored these tasks are declared in `pipelines/model/test-split-uses.toml` (see
[Test-split uses](#test-split-uses)), and every evaluated report carries its count and
`evidence`: `held_out` only when no earlier evaluation scored any of its test task groups. For
`split-v7` that is `development`, so a result on it is not held-out evidence and a promotion
claim needs a test split of new test tasks.

**Reported, not gated: `cpu_sandbox` recall by model server reading.** Declared before any
`step-features-v3` row existed. Every calibration under `eval-contract-v7` reports
`metrics.reported.cpu_sandbox_recall_by_model_server_reading`: recall of `cpu_sandbox` on the
single-class test steps labeled `cpu_sandbox`, separately for rows whose
`model_server_psi_stall_fraction` was measured and rows where it is null, with each group's step
count. Abstentions count as misses. It shows whether the new input helps where it exists, without
the rows that lack it hiding the difference; it never blocks or allows promotion.

**`eval-contract-v9` (proposed, local, 2026-12-06).** Kept beside the live `eval-contract-v7` as
`pipelines/model/evaluation-contract-v9.toml`, and not in force. Proposed by Benoy on 2026-12-06,
before any model was trained or scored on `step-features-v5` rows. It pins `steps-v1.7` and
selects `split-v9` and `split-assignment-v9.toml` (`split-v7`'s assignment with
`feature_versions` naming `step-features-v5`); every threshold, the reported metric and every
other value is `eval-contract-v7`'s, and a model under it takes 57 inputs
([ADR 0025](adr/0025-step-features-v5-live-step-timings.md)). `split-v9` keeps `split-v7`'s test
task groups, so results on it are development evidence under the same count. No model may be
promoted under it before agent-runner-v8's instrumentation overhead is measured and an overhead
declaration names it. `eval-contract-v8` is the name of an unmerged change and is not used.
Until it is accepted, `eval-contract-v7` stays the default contract; `split-v9` work passes
`EVALUATION_CONTRACT=pipelines/model/evaluation-contract-v9.toml`. Its evidence declarations,
proposed on 2026-12-06 before any `split-v9` test evaluation: `overhead-evidence-v11`
(`pipelines/model/overhead-evidence-v11.toml`, pass it as `OVERHEAD_EVIDENCE`) lists the three
protocol v8 verdicts measured that day
([evidence](instrumentation-overhead/2026-12-06-protocol-v8/README.md)), and the first
`step-features-v5` pair's latency session is declared in
[its own declaration](attribution-latency/step-features-v5-pair-declaration.md). For that pair
Benoy also set a [real-run check](real-run-checks/2026-12-06-step-features-v5/declaration.md) as
an additional pre-promotion requirement; it is not a gate of this contract.

**`eval-contract-v10` (proposed, local, 2026-12-06).** Kept beside the live `eval-contract-v7`
and the kept `eval-contract-v9` as `pipelines/model/evaluation-contract-v10.toml` (identifier
`09a7ae79`), and not in force. Proposed by Benoy on 2026-12-06, before any run of its test tasks
was recorded. It is `eval-contract-v9` with only the split changed: it selects `split-v10` and
`split-assignment-v10.toml`, whose test task groups are five tasks no evaluation has scored
(`fix-festival-days`, `fix-title-sort`, `fix-basket-default`, `fix-phone-digits`,
`fix-timeout-units`) and whose `retired_task_groups` are `split-v9`'s five test task groups, whose
rows go to no split and are counted in `split_v10_checks.retired_task_groups`
([ADR 0026](adr/0026-split-v10-fresh-test-tasks.md)). Every threshold, the schema (`steps-v1.7`)
and the reported metric are `eval-contract-v9`'s. On a release without rows of the new tasks,
`split-v10`'s train and validation rows are exactly `split-v9`'s, so a pair trained on
`split-v9` needs no retraining; until the new tasks are recorded its test split is empty.
`split-v10` work passes `EVALUATION_CONTRACT=pipelines/model/evaluation-contract-v10.toml` and
`OVERHEAD_EVIDENCE=pipelines/model/overhead-evidence-v12.toml`; `overhead-evidence-v12` accepts
`overhead-evidence-v11`'s three protocol v8 verdicts for this contract, since the inputs and
instrumentation are unchanged. No evaluation on `split-v10` is recorded in the ledger yet.

`eval-contract-v6` (2026-12-05) is kept unchanged as `pipelines/model/evaluation-contract-v6.toml`.
It was proposed by Benoy Joseph on 2026-12-05, before any run of the new tasks was recorded, and
is accepted only through approval of the pull request that adds it by the repository owner and
the promotion-check owner; `status = "accepted"` is set in that pull request, so the identifier
that results record does not move at merge. It changes only the split: `[splits]` selects `split-v6` and its assignment
file `split-assignment-v6.toml`, which is `split-assignment-v5.toml` with two more test task
groups, `fix-duration-hours` and `fix-page-offset`, chosen by a fixed hash rule
([ADR 0021](adr/0021-split-v6-two-new-test-tasks.md)). Every threshold and every other value is
`eval-contract-v5`'s, and so `eval-contract-v2`'s. Thresholds live in
`pipelines/model/evaluation-contract.toml`.

`eval-contract-v5` (identifier `53d7fd29`) is kept unchanged as
`pipelines/model/evaluation-contract-v5.toml`. Benoy decided it on 2026-12-04, with the
`step-features-v2` design fixed before evaluation 2 and before any model was trained or scored on
`step-features-v2` rows. It pins `steps-v1.4` and selects `split-v5` and
`split-assignment-v5.toml`, which is `split-assignment-v4.toml` splitting `step-features-v2`
rows instead of `step-features-v1` rows
([ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)). The first
`step-features-v2` model was trained, calibrated and evaluated under it on
`split-v5+c98bdd1fd1b1` (development evidence: see [Test-split uses](#test-split-uses)); `run_pipeline.sh` passes this file
and the kept `overhead-evidence-v5.toml`
to reproduce it. Dataset v4 has no rows of the new tasks, so `split-v6` places its rows as
`split-v5` does, and evaluations on `split-v6` share `split-v5`'s promotion budget
(`max_promotion_evaluations_per_test_split`): evaluation 1 (2026-12-04, on `split-v5`) is already
used and 4 remain, until a test split exists whose rows come only from newly measured runs.
Results under `eval-contract-v5` and `eval-contract-v6` stop being comparable once the new tasks
are recorded.

`eval-contract-v4` (identifier `cea1ed2a`) is kept unchanged as
`pipelines/model/evaluation-contract-v4.toml`. Benoy decided it on 2026-12-04. It selects
`split-v4` and `split-assignment-v4.toml`, which keeps every `split-v3` rule and adds
`fix-config-precedence` as a second recorded test task
([ADR 0019](adr/0019-split-v4-second-test-task.md)); evaluation 1 on dataset v3 was recorded
under it. A `steps-v1.4` release has no `step-features-v1` row, so `split-v4` splits none of its
rows; results under `eval-contract-v4` and `eval-contract-v5` are not comparable.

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

Uses `steps-v1.4` or a later compatible minor version (`steps-v1.x`, which only adds columns;
`eval-contract-v4` and earlier name `steps-v1.3`),
the label rules `labels-v1.1` and `labels-v2` (a release is accepted when every label version it
holds is listed), the classes `none`, `cpu_sandbox`, `inference`, and `retrieval`, and the
`split-v6` split from [the data card](data-card.md): grouped by `task_group`, with the frozen
assignment file `split-assignment-v6.toml` declaring the test task groups (`fix-window-count`,
`fix-median-even`, `fix-config-precedence`, `fix-duration-hours` and `fix-page-offset`; a declared
group with no rows places nothing), the held-out injection
methods, the feature definition split (`step-features-v2`, so `steps-v1.4` or later in
practice) and the natural-overload sweeps held out of every split; other groups keep their
`split-v1` hash position under the 70/15/15 fractions, and whole experiments of a training task
go to validation by their `split-v3` hash position, kept under `split-v4` to `split-v6`
([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md),
[ADR 0019](adr/0019-split-v4-second-test-task.md),
[ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md),
[ADR 0021](adr/0021-split-v6-two-new-test-tasks.md)). `mixed`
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

Some gates cannot pass yet because their evidence does not exist. Each is reported with its
reason, and any outcome other than pass blocks promotion:

| Gate | Needs |
|---|---|
| Unseen tasks, and task-grouped bootstrap intervals | More than one task group in test and in training; dataset v1 under `split-v3` has one of each, so the gate cannot pass (`inconclusive`) |
| Held-out injection method | At least one injection method only in test, with contended labeled test rows of classes training learned from another method; dataset v1 has no row of either held-out method, so the gate cannot pass |
| Instrumentation overhead | An accepted A07 overhead verdict for each of the three measurements the declaration requires; none is accepted yet, so the gate is `not_evaluated` |
| Attribution latency | A completed latency report of real agent runs that measured the evaluated model pair; the committed reports measured the synthetic test pair on a synthetic workload, and the only report generator in this repository so far (`make measure-attribution-latency`) is synthetic |

The model pipeline has not yet been rerun on dataset v1 with these gates; the outcomes above are
what the rules give on data of its shape (`test_dataset_v1_shaped_data_still_blocks_promotion`).

## Generalization and evidence gates

Implemented on 2026-12-04 in PR #127 (`feature/evaluate-promotion-gates`).
The contract's thresholds and this contract version are unchanged: these gates apply the values
already in `[splits]` and `[overhead]`.

**Unseen tasks** (`agentwatch_model.generalization_gates`, judged by `make train-candidates` and
carried into the calibration report). Task groups are read from each row's `task_group`, or its
`task_id` when it has none, for train, validation and test, so the same code serves any split
method that groups by task:

- `fail` when the test split shares a task group with training or validation
  (`require_unseen_tasks = true`);
- `inconclusive` when test or training has fewer than two task groups (the contract's
  `[splits]` note: evaluating unseen tasks needs more than one task group per split), or test
  has no rows;
- `pass` otherwise.

A pass is a disjointness check, as the contract asks, not a quality check: it says nothing about
accuracy on the unseen groups. The gate records this in its `check` field; the per-group metrics
below describe accuracy and are not gated.

**Held-out injection method** (same module). Injection methods come from each row's
`injection_method`, a mixed method counting as each of its parts. A method counts when it
appears only in the test split (in no train or validation row), its test rows carry at least
one contended label (a class other than `none` or `mixed`), and training learned every one of
those classes from rows of another injection method:

- `pass` when at least `held_out_injection_methods` (1) methods count;
- `fail` when fewer methods than that appear only in test at all;
- `inconclusive` when enough methods appear only in test but too few count (no contended
  label, or a class training never learned), or when rows do not record `injection_method`.

This is the contract's count. The `split-v3` file's own `held_out` check is stricter: it is
`met` only when every method its assignment lists has test rows, so the two can disagree; the
gate follows the contract. Both gates report, for each test task group and each method found
only in test, the model's and the rules' four-class macro F1 and per-class recall on
single-class steps (joint-only mixed steps are never scored). These metrics decide nothing: the
contract sets no per-group or per-method threshold, and adding one needs a new contract
version. The calibration report carries both gates from the candidates report; their metrics
there are predictions before abstention.

**Instrumentation overhead** (`agentwatch_model.evidence_gates`, judged by `make calibrate`).
See [Instrumentation-overhead evidence](#instrumentation-overhead-evidence).

**Attribution latency** (same module, judged by `make calibrate`). It reads one
`attribution-latency-v1` report, given with its SHA-256 (`LATENCY_REPORT=...
LATENCY_SHA256=...`, or `--attribution-latency-report` and `--attribution-latency-sha256`; one
without the other exits 2). The report counts only when its SHA-256 matches, its
`limit_source` names this contract version and its `limit_p95_seconds` equals
`max_attribution_latency_p95_seconds`, a model was serving, the served identity's
`training_version`, `calibration_version` and model file SHA-256 values equal the pair being
calibrated (each must be a nonempty string, so a value missing from both never matches), its
`synthetic_workload` is `false`, and it records a `status`. Only real agent runs count: a
synthetic workload does not measure the latency a served step sees, so `synthetic_workload`
`true` or absent is `not_evaluated` with that reason. A report without `status` (written before
the field existed) cannot show that its run completed, so it is `not_evaluated` too; this is
not tied to a new report version, because every such report on record is synthetic. Otherwise
the gate is `not_evaluated` with the reason, as it is when the report's `model_states_seen`,
`serving_key_changed` or `steps_never_visible` count, `rows_without_terminal_sent` list or
`proxy.unparsed_bodies` count is malformed or missing. A failed run, a run that saw any model
state other than the final ready one (`model_states_seen` must be exactly that state) or a
changed serving key, any step that never became visible, any attribution row whose step's
terminal event the tool never saw forwarded (`rows_without_terminal_sent` not empty), or any
request or response body the tool's proxy could not parse (`proxy.unparsed_bodies` above 0)
is `inconclusive`: each means a step may be missing from the p95. The last two conditions
were added on 2026-12-05 at review, after the first real-pair session; that session's report
has an empty list and 0. The
nearest-rank p95 of client latency is recomputed from the report's steps and must match the
value it records. With at least 30 steps, a p95 of at most 15.0 s passes and above it fails.
Because the calibration version is fixed by `calibration.toml`, the report can be measured on
the calibrated pair and `make calibrate` run again with it. The committed reports in
`docs/attribution-latency/` measured the synthetic test pair on a synthetic workload, so they
never count, and `make measure-attribution-latency` writes synthetic reports. A report of real
agent runs comes from `agentwatch_worker.agent_run_latency`, which records a `status` and
`synthetic_workload: false`.
The committed real-pair report and its evidence are in
[`attribution-latency/2026-12-04-real-pair/`](attribution-latency/2026-12-04-real-pair/README.md).
That session is deviated (the Windows Settings app was opened during it), so under the strict
rule it does not stand as promotion evidence, although the gate computes `pass` from the
report: the report has no deviation field, and the gate judges only what the report records.

**What the latency measures.** The contract's statistic is the time "from step completion to
a visible attribution". The gate measures it from just before the tool's recording proxy first
forwards the request carrying a step's terminal event to the live API, on the tool's monotonic
clock, to the first poll response holding that step's attribution. The agent's own time
between finishing a step and sending that request (its batching and periodic flush) is not
included, and a delivery retry counts against the latency.

**Minimum steps:** a report with fewer than `MIN_LATENCY_STEPS` = 30 measured steps is
`inconclusive`, whatever its p95. The floor was declared on 2026-12-04, before any report of a
real model pair was measured, by reusing `bias-v1`'s minimum slice size (`min_slice_steps`)
rather than from a power calculation. It is a floor on evidence, not a confidence bound. From 20
steps the nearest-rank p95 is no longer the maximum; at 30 it is the 29th value, so one step
above the limit (3.3% of steps, within the 5% a p95 allows) passes and two (6.7%) fail. That is
enough for what the gate asks, whether the observed p95 is within the contract's limit with the
p95 not reduced to the slowest step. It does not bound the true p95: a pair whose p95 lies near
the limit can land on either side, and a margin or interval would need a new contract version.

The calibration report records the latency report's file name and SHA-256 with the gate, and is
logged to MLflow. Nothing records how many latency runs were measured before the one given, so
a rerun could be given in place of an earlier one. The real-pair session is declared for the
first pair only (`docs/attribution-latency/2026-12-04-real-pair/README.md`); a later pair needs
its own declaration, with its identity committed before the session and the report's SHA-256 and
UTC times recorded, before its report is counted.

### Instrumentation-overhead evidence

Which A07 verdicts count is declared in `pipelines/model/overhead-evidence.toml`. The rule, dated
2026-12-04 before any model was scored for promotion, is strict: only a verdict measured within
its protocol, with no deviation, counts. It was proposed by Benoy Joseph (benoyj20); a declaration
version, and each verdict it lists, is accepted only through approval of the pull request that
adds it by the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check
owner, Rohit (r7bb), and until both approve it is a proposal. The A07 verdicts recorded before
protocol v2 do not qualify. Benoy listed the three protocol v2 verdicts measured on 2026-12-04
for `eval-contract-v5` (`overhead-evidence-v5`;
[evidence](instrumentation-overhead/2026-12-04/README.md)). Measurements 2 and 3 of those do not meet protocol v2
as written (measurement 2 ran out of order with attempts beyond the limit, and measurement 3's
attempt 2 ran while a file-sync client was running); PR #132 withdrew them, but that correction
did not reach main. At #132's last review the promotion-check owner did not accept measurement
1 either: its host checks list only the ten busiest processes, a file-sync client appears
minutes later, and processes outside the allowed list ran. Whether `overhead-evidence-v5` is
corrected is open. The declaration is now
`overhead-evidence-v7`, for `eval-contract-v6`. `overhead-evidence-v6` accepted nothing, because
the v5 acceptances were for another contract. v7 lists the three verdicts measured on
2026-12-05 under protocol v4 ([evidence](instrumentation-overhead/2026-12-05/README.md)).
`overhead-evidence-v5` is kept unchanged as `pipelines/model/overhead-evidence-v5.toml`
(identifier `8abcd9b6`); pass it with `--overhead-evidence` (`OVERHEAD_EVIDENCE` for `make
calibrate`) when calibrating under `evaluation-contract-v5.toml`. The v7 declaration's acceptance
protocol is `instrumentation-overhead-acceptance-v4`. That protocol measures the final sample at
run close (`feature/overhead-protocol-v3`). It replaced protocol v3, whose Ollama measurement was
inconclusive with no attempt left. (v1 was for `eval-contract-v3`, v2 for `eval-contract-v4`, v3
and v4 for `eval-contract-v5` before any verdict was accepted, v5 for `eval-contract-v5` with the
three verdicts, v6 for `eval-contract-v6` with none, and v7 for `eval-contract-v6` with the three
protocol v4 verdicts.) The live declaration is `overhead-evidence-v10` (2026-12-05), for
`eval-contract-v7`: models trained on `step-features-v3` data use `agent-runner-v6`, whose model
server edge readings no earlier verdict measured. It requires the three measurements of protocol
v6 ([`instrumentation-overhead-acceptance-v6`](instrumentation-overhead-protocol-v6.md)), which
re-measures protocol v5 under its rules after v5's measurement 1 ended inconclusive:
`agent-overhead-v1`, `resource-sampling-overhead-v3` (GPU Ollama with the reader) and
`resource-sampling-overhead-v4` (vLLM with DCGM, GPM and the reader). v10 lists the three
verdicts measured on 2026-12-05 under protocol v6
([evidence](instrumentation-overhead/2026-12-05-protocol-v6/README.md)). v8 required v5's measurements and v9 protocol v6's; both accepted none. `overhead-evidence-v7` is
kept as `pipelines/model/overhead-evidence-v7.toml` for calibrations under
`evaluation-contract-v6.toml`. The declaration
names:

- the evaluation contract it is for; another contract version needs a new declaration;
- `acceptance_protocol`, the acceptance protocol every accepted verdict must record
  (`instrumentation-overhead-acceptance-v2`); a verdict judged under another version, such as
  a v1 result re-judged without the v2 rules, never counts;
- `required`, the measurements the gate needs, each a measurement `protocol` (an
  instrumentation protocol, never an admission one) and `host_label`. These are the
  three measurements acceptance protocol v2 requires
  (`docs/instrumentation-overhead-protocol-v2.md`) on `rtx5070-laptop-wsl2`: `agent-overhead-v1`,
  `resource-sampling-overhead-v1` (GPU Ollama) and `resource-sampling-overhead-v2` (vLLM);
- `accepted`, at most one verdict per required measurement, each naming the verdict file by
  SHA-256, the group's `host_label` and `protocol`, the optimization contract version and
  identifier it was judged under, and the reason it counts. An entry for a measurement that is
  not required is a configuration error. A verdict holds only the attempts it was given, so the
  gate cannot see a rerun left out of it: each entry's `reason` must say that the verdict holds
  every attempt measured for its protocol and host under the acceptance protocol, or name each
  attempt or rerun it leaves out and why that one does not count. Reviewers of the change check
  this; the gate does not.

Change `version` with every change to a declared value. Comments are not part of the
declaration (its hash is of the parsed values), so rewording them keeps the version.

`make calibrate OVERHEAD_VERDICTS="<file> ..."` (or `--overhead-verdict`, repeated) gives the
files. `OVERHEAD_VERDICTS` is split on spaces, so give relative paths without spaces; for a
path with spaces, run `python -m agentwatch_model.calibrate` with `--overhead-verdict`. An
accepted verdict counts only when a given file has its SHA-256, the file is an
`overhead-verdict-v1` report under the declared acceptance protocol, it was judged under the
declared optimization contract, its `groups` is a list in which exactly one group matches the
declared host label and protocol, that group's budget equals `max_median_wall_time_increase`
(0.05), and the group is not marked `deviated`. `overhead_verdict` writes one combined group
per set of matching settings, so a verdict file must hold exactly one group for its
(`host_label`, `protocol`): one that combined attempts under differing settings (another task
or model) is refused. Its verdict maps `within_budget` to pass, `over_budget` to fail, and
`inconclusive` and `not_evaluated` to themselves.

**Gate rule** (protocol v2): the gate passes only when every required measurement has an
accepted verdict that passes. Any accepted verdict that is `over_budget` fails it. Otherwise a
required measurement with no accepted verdict (listed in the gate's `missing`), or whose
accepted verdict was not given or cannot be used, leaves it `not_evaluated`, and an
inconclusive verdict leaves it `inconclusive`. A declaration that requires nothing is
`not_evaluated` and can never pass. Given files that are not declared
are listed in the gate and never counted.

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

### Test-split uses

No code enforces that cap, and a split that keeps earlier test tasks on the same evidence would
restart a count kept per split name. So every recorded evaluation that scored a test split is
declared in `pipelines/model/test-split-uses.toml` (`test-split-uses-v4`), and `make
train-candidates` and `make calibrate` put `test_split_uses` in every evaluated report
(`agentwatch_model.evaluation_ledger`): the recorded evaluations on that split and on other
splits sharing one of its test task groups, the cap (marked not enforced), and `evidence`.
`evidence` is `development` when the ledger declares the split not independent of the design,
when another split's evaluation already scored one of its test task groups, or when the split's
recorded evaluations reach the cap; otherwise `held_out`. It changes no gate, but `make
register-model` keeps a model out of `champion` when its report's `evidence` is not `held_out` or
the report has no `test_split_uses`. A new evaluation adds an entry (and a new ledger `version`)
when it is recorded.

Its limits: entries are added by hand, so an evaluation nobody records is not counted, and the
report can only be as complete as the ledger. Splits are matched by test task group name
(`task_group`, or `task_id` for a row without one), not by the runs or evidence behind the rows:
a task renamed between splits would not match, and new runs of an old task do match. So new
runs of an already-evaluated task never count as held out: a promotion claim needs a test split
of new test tasks. A rerun of a recorded evaluation is already in the count.

Counted on 2026-12-05 from `docs/`, `docs/adr/`, `pipelines/model` and the git history of #133
and #132, the test tasks of `split-v5` (`fix-window-count`, `fix-config-precedence`,
`fix-median-even`) have been scored by eight recorded evaluations:

| Date | Split (contract) | Scored | Recorded in |
|---|---|---|---|
| 2026-11-12 | `split-v3+932b2df410a7` (v3) | `rules-v1` rule baseline | [rule baseline](rule-baseline.md#results-on-dataset-v1), PR #71 |
| 2026-11-12 | `split-v3+932b2df410a7` (v3) | `training-v1+a34ea0be` and `calibration-v1+08119e78` | [model training](model-training.md#results-on-dataset-v1), PR #72 |
| 2026-11-15 | `split-v3+932b2df410a7` (v3) | `training-v2+fd027e8a` and its calibration | [model training](model-training.md#tuning-and-training-v2), PR #81 |
| 2026-11-15 | `split-v3+932b2df410a7` (v3) | `bias-v1` check, unweighted and weighted | [model bias](model-bias.md) |
| 2026-11-15 | `split-v3+932b2df410a7` (v3) | `training-v3+71c4dd58` and its calibration | [model bias](model-bias.md) |
| 2026-12-04 | `split-v4+4191d0481638` (v4) | evaluation 1 on dataset v3: `training-v3`, M04 and the bias check | [ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md), checklist |
| 2026-12-04 | `split-v5+c98bdd1fd1b1` (v5) | evaluation 1 on dataset v4: the same | [model training](model-training.md#results-on-dataset-v4-development-evidence) |
| 2026-12-04 | `split-v5+c98bdd1fd1b1` (v5) | `make calibrate` again on the same attempt with overhead and latency evidence (same test predictions) | checklist on #132 |

The five `split-v3` evaluations scored `fix-window-count` only. Runs that produced no metric are
not counted: `split-v1` was blocked by the leakage check and `split-v2` runs failed on mixed
feature definitions. The A06 held-out scoring of 2026-11-12 scored `fix-median-even` model calls
from the held-out sweeps, which are in no split, so it is not a test-split use, though it is an
earlier look at that task.

So `split-v5`'s test rows are not independent of the design: `split-v5` keeps `split-v4`'s test
tasks on the same evidence store, and `step-features-v2` was designed after the `cpu_sandbox`
weakness was first seen on `split-v4`'s test rows (recall 0.27). Results on `split-v5`,
including the table in [model training](model-training.md#results-on-dataset-v4-development-evidence),
are **development evidence**. Calling them "evaluation 1 of 5" would restart the count on a
reused test set; the ledger counts them as the seventh and eighth recorded evaluations of these
tasks. A promotion claim needs a test split frozen from newly measured runs. The ledger also
reports `development` for any split that shares a test task group with a recorded evaluation on
another split, since those tasks' results have already been seen.

`split-v10` (`eval-contract-v10`, proposed 2026-12-06) is the test split of new test tasks: its
five test task groups were declared before any of them was recorded, and `split-v9`'s test task
groups, scored by every evaluation above and by the `split-v6` to `split-v9` evaluations in the
ledger, are retired to no split ([ADR 0026](adr/0026-split-v10-fresh-test-tasks.md)). Its first
recorded evaluation is `held_out` evidence unless the ledger by then lists another evaluation of
one of those five tasks.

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
