# 0021: split-v6 adds two of the four new tasks as test tasks

Date: December 5, 2026. Status: accepted in the pull request that adds it, with
`eval-contract-v6` set to `accepted` before merge so its identifier does not move. Adds `split-v6`
(`pipelines/data/src/agentwatch_data/split-assignment-v6.toml`) and `eval-contract-v6`, and keeps
[split-v5](0020-step-features-v2-bracketing-cpu-counters.md) and `eval-contract-v5` (now
`pipelines/model/evaluation-contract-v5.toml`, identifier `53d7fd29`) unchanged, so their splits
and results still rebuild.

**Context.** The first `step-features-v2` model was trained and evaluated on
`split-v5+c98bdd1fd1b1` (dataset v4), which trains on three task groups (`fix-mean-empty`,
`fix-fahrenheit-offset`, `fix-slug-case`) and tests on three (`fix-window-count`,
`fix-config-precedence` and `fix-median-even`, whose rows are the 2026-12-04 prefill batch). Task variety is the model's main
weakness: a handful of coding tasks, each with one plan shape, is all it has seen. Four new tasks
are being added on `feature/agent-tasks-second-set`: `fix-page-offset`, `fix-price-rounding`,
`fix-duration-hours` and `fix-limit-default`. None had a recorded run when this was decided.

**Decision.** split-v6 keeps every split-v5 rule and changes only `test_task_groups`, adding
`fix-duration-hours` and `fix-page-offset`. It was proposed by Benoy on 2026-12-05, before any run of
the new tasks was recorded, and is accepted only through approval of the pull request that adds
it by the repository owner and the promotion-check owner.

- **Which two, by a fixed rule.** No judgement was involved: the four names were sorted by
  `sha256("split-v6:" + name)` and the first two became test tasks.

  | `sha256("split-v6:" + name)` | Task | Split |
  | --- | --- | --- |
  | `016ad55cc879d9a3…` | `fix-duration-hours` | test |
  | `a9cc6d53571778c8…` | `fix-page-offset` | test |
  | `b35e75169033d9ba…` | `fix-limit-default` | train |
  | `cb9c55de5fcff5ff…` | `fix-price-rounding` | train |

- **Training tasks.** `fix-price-rounding` and `fix-limit-default` train by being absent from
  the test groups. Their `split-v1` hash positions (0.604 and 0.524) are below the train fraction
  (0.70), so neither goes to validation whole; their experiments go to validation by their
  `split-v3:<experiment>` hash position, as every training task's do.
- **Four further tasks (added 2026-12-05, before any of them was recorded).** `fix-password-minimum`,
  `fix-export-separator`, `fix-rank-ties` and `fix-tag-spaces` are not test task groups, so
  split-v6 places them by the same rule, with no change to its assignment file. Their `split-v1`
  positions are 0.275, 0.512, 0.713 and 0.368. So `fix-rank-ties` goes to validation whole, as
  `fix-config-precedence` did under split-v3, and the other three train.
- **Why two go to test.** Splitting the new tasks evenly adds variety to both sides. Training
  sees two more plan shapes, and the unseen-tasks gate is judged on five declared test task
  groups instead of three. In dataset v4, three of the five have rows (`fix-window-count`,
  `fix-config-precedence` and `fix-median-even`, whose rows are the 2026-12-04 prefill batch);
  the two new ones have none yet.
- **Promotion budget.** `max_promotion_evaluations_per_test_split = 5` is not restarted. On
  dataset v4, split-v6's test rows are split-v5's, so evaluations on split-v6 share split-v5's
  count: evaluation 1 (2026-12-04, on `split-v5+c98bdd1fd1b1`) is already used and 4 remain. The
  shared count ends only when a test split exists whose rows come only from newly measured runs.
- **Unchanged.** Every other split-v5 rule: `feature_versions = ["step-features-v2"]`, the
  held-out injection methods (`worker_queue_blocker`, `prefill-flood-openai-chat-v1`), the A06
  natural-overload sweeps held out under `natural-overload-sweep-v1`, the `split-v1` hash position
  of other groups and the `split-v3` validation salt. `eval-contract-v6` differs from
  `eval-contract-v5` only in `version` and `[splits]` `method` and `assignment`; every threshold
  is unchanged.

**Consequences.**

- Dataset v4 (`steps-v1.4+0281b301593d`) has no rows of the four new tasks. A declared test group
  with no rows places nothing and the split is not refused, as `fix-median-even` was declared
  before its runs were recorded. A release without the new tasks is therefore placed exactly as
  `split-v5` places it, under a different split identity (`split-v6+…`) recording
  `split_v6_checks`.
- Results under `eval-contract-v5` and `eval-contract-v6` are not comparable once the new tasks
  are recorded: the test split then differs. The evaluated model and its split stay under
  `eval-contract-v5`; `pipelines/model/run_pipeline.sh` passes the kept v5 contract and overhead
  declaration so it keeps reproducing that model until a split-v6 dataset exists.
- The overhead declaration moves to `overhead-evidence-v6`, for `eval-contract-v6`, with no
  accepted verdict yet: the three protocol v2 verdicts were accepted for `eval-contract-v5`.
  `overhead-evidence-v5` is kept unchanged as `pipelines/model/overhead-evidence-v5.toml`, so a
  calibration under `evaluation-contract-v5.toml` still counts them (`OVERHEAD_EVIDENCE`).
- The latency tools name the live `eval-contract-v6` in `limit_source` by default. A report for
  a pair calibrated under `eval-contract-v5` must be measured with `--contract
  pipelines/model/evaluation-contract-v5.toml` (`AGENTWATCH_LATENCY_CONTRACT` for
  `deploy/diagnostics/real-pair-attribution-latency.sh`); the 2026-12-04 real-pair session ran
  under v5 and its report names v5.
- The prefill flood is allowed on the new test tasks (`PREFILL_TEST_TASK_GROUPS`), which follows
  the live assignment. A held-out method on `fix-price-rounding` or `fix-limit-default` is refused.
  Recording a prefill flood on `fix-duration-hours` or `fix-page-offset` rules out a `split-v5`
  split of any later release that contains it: `split-v5` does not declare those tasks as test
  tasks, so it refuses a held-out-method row on them.
- A change to the assignment file needs `split-v7` and a new test split.
