# 0019: split-v4 adds a second recorded test task

Date: December 4, 2026. Status: accepted in the pull request that adds it, with
`eval-contract-v4` set to `accepted` before merge so its identifier does not move. Adds `split-v4`
(`pipelines/data/src/agentwatch_data/split-assignment-v4.toml`) and `eval-contract-v4`, and
keeps [split-v3](0012-split-v3-held-out-a06-evidence-and-validation.md) and `eval-contract-v3`
(now `pipelines/model/evaluation-contract-v3.toml`, identifier `1cab0cbe`) unchanged, so their
splits and results still rebuild.

Under split-v3, dataset v1 trains on one task (`fix-mean-empty`) and tests on one
(`fix-window-count`), so the contract's unseen-tasks gate cannot be evaluated: one test task
gives no spread across tasks. The 2026-11-15 and 2026-11-17 replay batches recorded 270
experiments on three new tasks (`fix-config-precedence`, `fix-fahrenheit-offset`,
`fix-slug-case`). split-v3 places them by `split-v1` hash position: `fix-config-precedence`
(0.721) whole in validation and the other two in train. None reaches test.

**Decision.** split-v4 keeps every split-v3 rule and changes only `test_task_groups`, adding
`fix-config-precedence`. Benoy proposed this on 2026-12-04. Training then holds three task groups
(`fix-mean-empty`, `fix-fahrenheit-offset`, `fix-slug-case`) and test two (`fix-window-count`,
`fix-config-precedence`); `fix-median-even` stays declared and unseen.

- **Why this task.** It is the only new task that split-v3 kept out of train, and its plan
  shape differs from the others (8 steps with no `run_tests` call, against 11), which is what an
  unseen-task test should probe. No model was trained, calibrated or scored on any of the
  three new tasks before this decision; the batches were never in a release. The per-task label
  counts in the batches' own validation reports had been seen; the choice does not depend on
  them.
- **Validation.** Experiments of training tasks go to validation by their `split-v3:<experiment>`
  hash position, unchanged. split-v4 keeps the `split-v3` salt, so an experiment of a task that
  both versions train on lands in the same split under both.
- **Held-out methods and natural overload.** Unchanged from split-v3:
  `worker_queue_blocker` and `prefill-flood-openai-chat-v1` must appear only on declared test
  tasks, and the A06 sweeps stay a separate held-out set.

**Consequences.**

- `make split-dataset` with the live contract makes `split-v4` splits; `split-v3` splits are
  made with `--contract pipelines/model/evaluation-contract-v3.toml`. The split file records its
  checks under `split_v4_checks`, which `slices` reads like `split_v3_checks`.
- Results under `eval-contract-v3` are not comparable with `eval-contract-v4` results: the test
  split differs. The promotion rule's regression references must come from the same test split.
- The split's held-out check still reports `met` only when every listed method has test rows,
  while the contract asks for at least one (`held_out_injection_methods = 1`). A release with
  prefill-flood rows but no `worker_queue_blocker` rows reports `not_met` with that reason. The
  promotion gate must read the contract's count, not this status.
- A change to the assignment file needs `split-v5` and a new test split.
