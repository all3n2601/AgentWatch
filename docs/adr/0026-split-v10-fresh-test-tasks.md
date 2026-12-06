# 0026: split-v10 tests on five fresh tasks and retires split-v9's test groups

Date: December 6, 2026. Status: proposed on the local branch
`feature/cpu-contention-live-timings` (not pushed). Adds split `split-v10`
(`pipelines/data/src/agentwatch_data/split-assignment-v10.toml`, identifier `0ef40b71`), the
evaluation contract `eval-contract-v10` (`pipelines/model/evaluation-contract-v10.toml`, status
`proposed`, identifier `09a7ae79`) and the overhead declaration `overhead-evidence-v12`
(`pipelines/model/overhead-evidence-v12.toml`). It keeps `split-v9`, `eval-contract-v9` and
`overhead-evidence-v11` unchanged, so their splits and results still rebuild, and the live
default stays `eval-contract-v7`.

**Context.** Every evaluated report carries `test_split_uses` from the test-split ledger
(`pipelines/model/test-split-uses.toml`, `agentwatch_model.evaluation_ledger`). Its `evidence` is
`development` when any of the split's test task groups was scored by an earlier recorded
evaluation, and `make register-model` keeps a model out of `champion` unless `evidence` is
`held_out`. `split-v9`'s five test task groups (`fix-window-count`, `fix-median-even`,
`fix-config-precedence`, `fix-duration-hours`, `fix-page-offset`) are `split-v7`'s. The ledger
(`test-split-uses-v3`) lists eleven evaluations that scored at least one of them, from
2026-11-12 (`fix-window-count`) to the `split-v9` evaluation of 2026-12-06 (all five). A new split name does not restart the count, and new runs of an
old task still match by name. So no pair evaluated on `split-v9`, or on any split that tests on
those groups, can ever be promoted. Commit `89cdf04` added five coding tasks, revision 1, that
no run has recorded: `fix-festival-days`, `fix-title-sort`, `fix-basket-default`,
`fix-phone-digits` and `fix-timeout-units`.

**Decision.** `split-v10` is `split-v9` with a fresh test split. Benoy decided it on 2026-12-06,
before any run of the five new tasks was recorded.

- **Test task groups.** The five new tasks, all of them. None has a row in any release, none
  has been trained on, and no evaluation has scored them.
- **Retired task groups.** A new assignment key, `retired_task_groups`, names `split-v9`'s five
  test task groups. A row of a retired group goes to no split: not train, not validation, not
  test. The split's checks (`split_v10_checks.retired_task_groups`) list every retired group with
  its row and run count, zero when the release has none, so the rows are counted like the other
  exclusions (`excluded_feature_versions`, `held_out_evaluation`) and never disappear silently.
  The slice report counts them as `excluded`. Rows of another feature definition or of a
  held-out natural-overload sweep are counted there first, so a row is counted once.
- **Why retire rather than train on them.** Moving the old test groups to train would change
  `split-v9`'s train split and the model trained on it, and their results have already been
  seen. Leaving them out keeps training exactly as it was.
- **Held-out methods on retired groups.** The recorded `worker_queue_blocker` and
  `prefill-flood-openai-chat-v1` rows are on old test groups. They are left out with their
  group and do not trigger the refusal of a held-out method off a test task, which still applies
  to every group that is neither a test nor a retired group. A held-out-method row on a new test
  task goes to test.
- **Validation.** A retired group may not also be a test group; names must be nonempty, unique,
  and free of `+`. Only `split-v10` accepts the key, and it requires it. `split-v9` and earlier
  versions refuse it and retire nothing, so their split files are unchanged.
- **Unchanged.** Every other `split-v9` rule: `feature_versions = ["step-features-v5"]`, the held-out
  injection methods, the A06 natural-overload sweeps held out under `natural-overload-sweep-v1`,
  the `split-v1` hash position of other groups and the `split-v3` validation salt.
  `eval-contract-v10` differs from `eval-contract-v9` only in `version` and `[splits]` `method`
  and `assignment`; every threshold, the schema (`steps-v1.7`) and the reported metric are
  unchanged. `overhead-evidence-v12` is `overhead-evidence-v11` for `eval-contract-v10`: the same
  three protocol v8 verdicts, because the inputs and the agent-runner-v8 instrumentation are
  the same.

**The model need not be retrained.** On a release without rows of the five new tasks, which is
every release recorded so far, `split-v10`'s train and validation rows are exactly `split-v9`'s.
The step-features-v5 pair trained and calibrated on `split-v9+08abb3e976ce` was therefore fitted
on exactly the rows `split-v10` trains and validates on. On a later release that also holds the
new tasks, `split-v10`'s train and validation are `split-v9`'s less those tasks' rows:
`split-v9` does not declare them, so it would train on four of them and validate on
`fix-festival-days` (`split-v1` positions 0.518, 0.567, 0.222, 0.138 and 0.790). The test split
of that release is the new tasks' rows and nothing else. A pair evaluated on it needs the
`eval-contract-v10` split file and calibration (`EVALUATION_CONTRACT`,
`OVERHEAD_EVIDENCE=pipelines/model/overhead-evidence-v12.toml`), and its first evaluation's
`evidence` is `held_out` while the ledger has no earlier evaluation of the five new tasks.

**Consequences.**

- Until the new tasks are recorded, a `split-v10` split of any release has an empty test split,
  and its class balance and test gates are inconclusive. The next steps are recording the five
  tasks (with mixed-contention and held-out-method conditions, so the hold-out and
  mixed-in-test checks can be met), building a release, and one declared evaluation.
- The prefill flood (`PREFILL_TEST_TASK_GROUPS`) is now allowed only on the five new tasks, and
  a test pins them to `split-assignment-v10.toml`. A flood recorded on one of them rules out a
  `split-v9` (or earlier) split of any release that holds it, because those splits refuse a
  held-out method on a task they do not declare as test. A flood on a retired group is refused,
  since its rows would be left out.
- The ledger is not changed: no evaluation has scored `split-v10`. Each one adds an entry.
- `eval-contract-v10` is proposed, not accepted. Like `eval-contract-v9`, it is selected
  explicitly (`EVALUATION_CONTRACT=pipelines/model/evaluation-contract-v10.toml`), and
  `eval-contract-v7` stays the default until the owner accepts a later contract.
- A change to the assignment file, including adding test tasks, needs a new split version and a
  new test split.

**Follow-up, 2026-12-06 (later).** The five tasks were recorded:

- 180 GPU Ollama replay experiments and 20 vLLM prefill-flood experiments, all `completed`.
- Release `steps-v1.7+53429e1e159d` (111,256 rows) and its `split-v10+1412566426e7`. Train and
  validation are row-for-row `split-v9`'s, and test holds 16,266 rows of the five tasks.
  The contract's held-out method count and the class minimums are met.

The one declared evaluation scored the `step-features-v5` pair (`held_out`, macro F1 0.919),
and it was added to the ledger as `test-split-uses-v4`. With its latency session and
`overhead-evidence-v12`, all eleven gates pass, and the pair was registered as `champion`
([record](../model-evaluation/2026-12-06-step-features-v5-split-v10/README.md)). The contract
is still proposed until the owners accept it.
