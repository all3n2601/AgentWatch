# 0021: split-v6 adds two of the four new tasks as test tasks

Date: December 5, 2026. Status: accepted in the pull request that adds it, with
`eval-contract-v6` set to `accepted` before merge so its identifier does not move. Adds `split-v6`
(`pipelines/data/src/agentwatch_data/split-assignment-v6.toml`) and `eval-contract-v6`, and keeps
[split-v5](0020-step-features-v2-bracketing-cpu-counters.md) and `eval-contract-v5` (now
`pipelines/model/evaluation-contract-v5.toml`, identifier `53d7fd29`) unchanged, so their splits
and results still rebuild.

**Context.** The first `step-features-v2` model was trained and evaluated on
`split-v5+c98bdd1fd1b1` (dataset v4), which trains on three task groups (`fix-mean-empty`,
`fix-fahrenheit-offset`, `fix-slug-case`) and tests on two recorded ones (`fix-window-count`,
`fix-config-precedence`; `fix-median-even` is declared). Task variety is the model's main
weakness: a handful of coding tasks, each with one plan shape, is all it has seen. Four new tasks
are being added on `feature/agent-tasks-second-set`: `fix-page-offset`, `fix-price-rounding`,
`fix-duration-hours` and `fix-limit-default`. None had a recorded run when this was decided.

**Decision.** split-v6 keeps every split-v5 rule and changes only `test_task_groups`, adding
`fix-duration-hours` and `fix-page-offset`. It was decided on 2026-12-05 by the operator's session,
on Benoy's standing instruction to take the recommended option without asking, before any run of
the new tasks was recorded.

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
- **Why two go to test.** Splitting the new tasks evenly adds variety to both sides. Training
  sees two more plan shapes, and the unseen-tasks gate is judged on five test task groups instead
  of two recorded ones. The contract's promotion budget (`max_promotion_evaluations_per_test_split
  = 5`) restarts at 5 on the split-v6 test split; evaluation 1 of 5 on split-v5's test split stays
  counted there.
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
- Results under `eval-contract-v5` and `eval-contract-v6` are not comparable: the test split
  differs once the new tasks are recorded. The evaluated model and its split stay under
  `eval-contract-v5`; `pipelines/model/run_pipeline.sh` passes the kept v5 file so it keeps
  reproducing that model until a split-v6 dataset exists.
- The overhead declaration moves to `overhead-evidence-v6`, for `eval-contract-v6`, with no
  accepted verdict yet: the three protocol v2 verdicts were accepted for `eval-contract-v5`
  (`overhead-evidence-v5`, kept in the file's comments). The worker's latency reports now name
  `eval-contract-v6`, so a calibration under `eval-contract-v5` does not count them.
- The prefill flood is allowed on the new test tasks (`PREFILL_TEST_TASK_GROUPS`), which follows
  the live assignment. A held-out method on `fix-price-rounding` or `fix-limit-default` is refused.
- A change to the assignment file needs `split-v7` and a new test split.
