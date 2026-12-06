# 0025: step-features-v5 adds each step's own timings and its run's context (37 inputs)

Date: December 6, 2026. Status: proposed on the local branch
`feature/step-features-live-timings` (not pushed). Adds feature version `step-features-v5`
(`agentwatch_features.live_v5`), dataset schema `steps-v1.7`, split `split-v9`
(`split-assignment-v9.toml`) and evaluation contract `eval-contract-v9` (status `proposed`,
kept beside the live `eval-contract-v7`, which stays in force). All of them are opt-in: the
defaults stay `steps-v1.5`, `step-features-v3`'s 20 inputs and `eval-contract-v7`, and a
57-input pair is served beside the 20- and 18-input ones.

**Version names.** The unmerged local branches `feature/per-step-cpu-wait`,
`feature/overhead-protocol-v7` and `feature/split-v8-contract-v8` use `agent-runner-v7`,
`step-features-v4`, `steps-v1.6`, ADR 0023, overhead protocol v7, `coverage-v8`, `split-v8` and
`eval-contract-v8`; the base branch `feature/live-step-timings` uses `agent-runner-v8` and ADR
0024. This change takes the next unused names. `step-features-v5` builds on `step-features-v3`
(on `main`), not on the unmerged v4, and `steps-v1.7` on `steps-v1.5`.

**Dependency and merge order.** This branch is based on `feature/live-step-timings` (ADR 0024),
whose terminal-event timings it reads, and needs it merged first. Intended order:
`feature/per-step-cpu-wait` (runner v7, `step-features-v4`, `steps-v1.6`), then
`feature/live-step-timings` (runner v8), then this branch. `step-features-v4` and v5 are
independent feature versions on different schemas; whichever merges second must decide whether
a later version combines the two (a new feature version and schema), and must not renumber
either.

**Context.** The study of 2026-12-06 (train-only grouped CV on `split-v7`, then validation
once) found that the per-call model-server timings, test subprocess and retrieval sub-timings,
whole-device GPU gauges, host PSI context and within-run ratios the runner already recorded
raise `cpu_sandbox` average precision on validation from 0.824 to 0.883 (its `ALL_noC` family,
37 inputs; the cgroup family was left out). ADR 0024 makes the step-own timings arrive live on
terminal step events; the GPU and host PSI readings were already live resource samples.

**Decision.**

- **37 inputs, one implementation.** `agentwatch_features.live_v5` computes every
  `step-features-v3` feature with the v3 code, unchanged, then the 37, in the study's order:
  model server (11, model calls only, from `model_call_timing`), GPU (5, whole-device gauges
  over `[start - 0.25 s, finish + 0.25 s]`, else the latest reading at or before the window),
  previous-step gap (1), test and retrieval sub-timings (8, from `test_run_timing` and
  `retrieval_timing`), host PSI (5) and within-run ratios to the median of earlier steps (7).
  Definitions, units and windows are in [step features](../step-features.md). Every value is
  null, never 0, when an operand is missing, a denominator is 0, the step type does not apply,
  or the run has no earlier value; the study's infinite ratio for a zero median is null here.
  Nothing outside the run is read (no baseline, label, worker count or experiment). The worker
  (`live_features.COMPUTE`), the dataset builder and the contract test all call it.
- **No input was excluded.** All 37 are computable from one live run's own records once its
  terminal events carry ADR 0024's timings.
- **Which steps.** As in the study, only an executed step that is not `other` has v5 features:
  a step that never started and an `other` step (such as the run's root) keep every v5 value
  null, read no context reading and no history, and wait only as their v3 row does.
- **History, per clock.** The gap and the ratios read, on the step's own clock, the run's
  executed steps that are not `other` and ended `completed` or `failed`, ordered by submission
  tick then step_id, among steps with a valid terminal row. Ticks of different clocks are never
  compared or subtracted, so a step that is first on its clock has no gap and no ratio. A live
  read of selected steps reads every step event of the run, extends only the selected rows,
  and gives each the values it has in a whole-run read.
- **Live waiting and audit.** A live row is held (`open_bracket_step_ids`) while a GPU or host
  PSI `avg10` stream on the step's clock has no reading at or after `finish + 0.25 s`, while the
  host PSI total stream has none strictly after it (the peak stall reads the interval that
  starts at a total exactly at the window's end), or while a step on its clock submitted
  earlier (not `other`) has no terminal applied event. `FeatureRowV5` records the readings
  (`context_sample_ids`, bounded by the step's window) and the count and SHA-256 of its earlier
  history steps' IDs (`history_step_count`, `history_sha256`), so a row stays small however
  long the run; the worker's audit at the run's close compares them, so a late reading or a
  changed history sets `evidence_changed`.
- **An earlier submission ingested late.** A row cannot wait for a step it has not seen. The
  agent runner never sends one late: it takes each submission tick and emits the queued event
  on one thread, and its delivery queue sends records in order and drops only records the API
  refused. For any other producer the close audit flags the row through `history_sha256`
  (a test covers this); the row is not rewritten.
- **Serving.** A pair whose `preprocessing.json` lists exactly `MODEL_INPUTS_V5` (57) is served
  with `step-features-v5` rows; 20- and 18-input pairs keep v3 and v2 rows, and the rules-only
  key still writes v2 rows. A partial list is refused (`features_mismatch`).
- **Opt-in, defaults unchanged.** The current schema stays `steps-v1.5`
  (`agentwatch_data.schema.CURRENT_SCHEMA`), the default inputs `step-features-v3`'s 20, the
  frozen schema `steps-v1.5.pbtxt`, the contract `eval-contract-v7`, and the orchestration
  stages and `run_pipeline.sh` are unchanged; a test asserts that the default schema, frozen
  schema, contract and inputs belong together. A `steps-v1.7` release is built with
  `make dataset DATASET_SCHEMA=steps-v1.7` (`build --schema-version steps-v1.7`), validated with
  `VALIDATION_SCHEMA=pipelines/validation/schema/steps-v1.7.pbtxt`, split with
  `EVALUATION_CONTRACT=pipelines/model/evaluation-contract-v9.toml`, and trained with
  `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`. Making them the defaults needs
  `eval-contract-v9` accepted, in its own change.
- **Held-out rows follow the pair.** `score-held-out` and the feature-availability report join
  the sweep truths to rows of the scored pair's feature version
  (`held_out_rows.rows_feature_version`): `step-features-v5` rows, backfilled, only for a
  57-input pair; every other pair is scored on `step-features-v3` rows computed from the
  journal as recorded, so its held-out step set does not depend on the backfill.

**Backfill.** Every recorded replay predates agent-runner-v8, so its terminal events lack the
timings. For each replay the builder applies the same mapping the runner uses
(`agentwatch_sdk.evidence_timings`) to that replay's own `agent-evidence.json` and puts each
object on the terminal event where agent-runner-v8 would have sent it
(`agentwatch_data.timing_backfill`), then computes v5 rows through the same code:

- The evidence's `configuration.runner_version` decides: a journal of agent-runner-v8 or later
  is used as recorded, never overwritten or completed, even where a step carries no timing
  (the runner sent none). An earlier runner, or evidence that names none, is backfilled. A
  journal that carries timings although its evidence names an earlier runner or none
  contradicts its evidence, and the replay's steps are rejected rather than trusted or
  overwritten. The runner version is the runner's own statement of what it sent, where "any
  event carries a timing" would treat a v8 run with no timed step as an old one.
- Only the terminal event of an executed step of the matching type gets a timing, matched by
  step_id; an evidence step_id that repeats, or a filled event the live contract refuses (a
  request tick outside the step's execution), makes that step invalid and it is reported, not
  guessed. Its terminal event is left out of the backfilled journal, as live ingestion would
  never have applied it: the step has no row (`feature_row_missing`) and is in no other step's
  history.
- The backfill is labelled: every `steps-v1.7` manifest has a `step_timings` object naming the
  source fields, the backfill method and which journals it fills; the build logs the number of
  backfilled events per experiment; the [data card](../data-card.md) says so. A backfilled value
  is one the live event could have carried (the mapping uses only what the runner knows when the
  step ends), but it was not delivered live.
- A contract test (`tests/contract/test_step_timing_features.py`) runs the agent with test
  doubles, strips its carried timings, backfills them from its evidence (relabelled as an
  earlier runner's) and gets the same events
  and the same v5 rows; the worker, fed the same records over HTTP, computes the same rows and
  model inputs as the dataset builder.

**Evidence (validation only, development evidence).** Local release `steps-v1.7+66d9c40a59b0`
(94,990 rows, the same rows as `steps-v1.5+6e19097f890b`, 1,537 rejections, TFDV gate passed),
`split-v9+08abb3e976ce`, checked programmatically to place exactly `split-v7+8f30a508bba3`'s
groups, validation experiments (129), excluded runs, row counts and train/validation
`(run_id, step_id)` sets (test compared by groups and counts only; no test row was loaded).
Trained with `python -m agentwatch_model.train_candidates --explore`, `training-v3+71c4dd58`;
the classifier's round is the pipeline's validation early stopping: iteration 68 (champion 86).
Scored on the identical 14,187 single-label validation rows (374 `cpu_sandbox`).

| Measure (validation) | Champion, `split-v7`, 20 inputs | `step-features-v5`, `split-v9`, 57 inputs |
| --- | --- | --- |
| `none` recall / precision / F1 | 0.979 / 0.990 / 0.984 | 0.983 / 0.991 / 0.987 |
| `cpu_sandbox` recall / precision / F1 (argmax) | 0.799 / 0.727 / 0.762 | 0.829 / 0.801 / 0.815 |
| `inference` recall / precision / F1 | 0.990 / 1.000 / 0.995 | 0.990 / 0.996 / 0.993 |
| `retrieval` recall / precision / F1 | 0.950 / 0.861 / 0.903 | 0.949 / 0.874 / 0.910 |
| Macro F1, four classes (argmax) | 0.911 | 0.926 |
| `cpu_sandbox` average precision | 0.824 | 0.885 |
| `cpu_sandbox` R / P at a threshold chosen on train out-of-fold macro F1 | 0.840 / 0.709 (t = 0.425) | 0.882 / 0.748 (t = 0.325) |
| `cpu_sandbox` R / P at the train out-of-fold "recall at precision ≥ 0.70" threshold | 0.858 / 0.683 (t = 0.35) | 0.922 / 0.687 (t = 0.15) |
| `cpu_sandbox` recall at precision ≥ 0.70 (oracle on validation) | 0.848 | 0.906 |
| Model calls, 7,002 rows, 242 `cpu_sandbox`: R / P / AP | 0.785 / 0.704 / 0.806 | 0.793 / 0.768 / 0.854 |
| Test runs (`run_tests`, `verify-tests`), 2,278 rows, 130 `cpu_sandbox`: R / P / AP | 0.838 / 0.779 / 0.869 | 0.908 / 0.861 / 0.939 |
| 4 workers, 15 `cpu_sandbox`: R / P | 0.000 / none predicted | 0.267 / 0.667 |
| 8 workers, 90 `cpu_sandbox`: R / P | 0.656 / 0.621 | 0.700 / 0.716 |
| 16 workers, 269 `cpu_sandbox`: R / P | 0.892 / 0.759 | 0.903 / 0.829 |

Thresholds were chosen on train out-of-fold probabilities (leave-one-task-group-out over the
train split, each model's own settings and chosen round), never on validation. Tool and
retrieval rows have one `cpu_sandbox` row each, too few to report. The worker level comes from
the study's experiment-to-worker map and is used for reporting only.

Against the study: its champion AP 0.824 is reproduced exactly; its `ALL_noC` validation AP
0.883 against 0.885 here, argmax R / P 0.821 / 0.802 against 0.829 / 0.801, recall at
precision ≥ 0.70 0.917 against 0.906, and its live-12 CV AP 0.859 against a train out-of-fold AP
of 0.889 here. The differences are small and have known causes: the round is chosen by
validation early stopping (68), not by CV (230); the vLLM calls get null server values and
tokens (760 of 46,936 model calls lack them), where the study read the post-run trace breakdown;
the runner overhead uses `request_wall_seconds`, as the live runner does; `reported_test_seconds`
uses the last `Ran N tests` line of the redacted tail; a zero median gives null, not infinity;
and the history leaves out invalid steps.

**Review fixes and value check (December 6, 2026).** After review, the defaults were restored
(steps-v1.7, step-features-v5 and eval-contract-v9 became opt-in), held-out rows were made to
follow the scored pair's feature version, and the feature code was changed: per-clock
histories, a bounded history lineage (`history_step_count`, `history_sha256` instead of a list
of step IDs), the strict host PSI total wait, no v5 value, context wait or history for
unexecuted and `other` steps, only the wanted rows extended in a live pass (binary search in the
peak stall, a set for the used readings), refused backfilled steps left out of the history, and
the backfill decided by `runner_version`. Rebuilding `steps-v1.7` from the same evidence with
the changed code gave the same release, `steps-v1.7+66d9c40a59b0`, with the same
`rows_sha256`; compared row by row, NaN-aware, all 94,990 rows (64,025 of them in `split-v9`'s
train and validation) have identical values in every column, and the same 1,537 rejections. No
rule changed a value of the recorded evidence, so the release, split, candidate and validation
table above are unchanged and were not rebuilt.

**After merging `feature/live-step-timings` at `ccb5593` (December 6, 2026).** That commit
changed the shared mapping (`agentwatch_sdk.evidence_timings`): an abandoned model request gets
null `client_wall_seconds` and `time_to_last_chunk_seconds`, and a derived difference within
-1e-6..0 s maps to 0 instead of null; its other changes (run-limit `run_tests` timings, the
earlier finish tick) are runner-side. The recorded evidence has neither case (59,780 model-call
records, 58,680 with an Ollama request timing: no `abandoned_request` and no negative derived
difference). Rebuilt with the merged code, `steps-v1.7` is again `steps-v1.7+66d9c40a59b0` with
the same `rows_sha256`: 0 of 94,990 rows changed, no new release id. It passed the TFDV gate
against the committed `steps-v1.7.pbtxt`; `split-v9` is again `split-v9+08abb3e976ce` and was
re-verified to place exactly `split-v7+8f30a508bba3`'s groups, 129 validation experiments, 410
train experiments, excluded runs and train and validation `(run_id, step_id)` sets (test by
groups and counts only). Retrained with `train_candidates --explore` into a new output and
MLflow directory, the pipeline's early stopping again chose classifier iteration 68, the model
files and validation predictions are byte-identical, and the validation table above is
unchanged (AP 0.885).

**Consequences.**

- **Overhead measurement required before promotion.** A model on these inputs depends on
  agent-runner-v8's live delivery, so it must not be promoted until agent-runner-v8's
  instrumentation overhead is measured under a declared protocol and an overhead declaration
  names `eval-contract-v9`. Not done: it needs GPU runs, which need the owner's go-ahead.
- **Test evaluation stays open.** No test row was opened or scored. The `split-v5`/`v6`/`v7`
  test lineage, which `split-v9` keeps, has two evaluations left; whether to spend one here is
  the owner's decision.
- **Real-run check open.** No agent-runner-v8 run has been recorded against a live worker; live
  and offline parity is shown with test doubles and PostgreSQL.
- `eval-contract-v9` is `proposed`; every threshold is `eval-contract-v7`'s. `eval-contract-v7`,
  `split-v7` and the current pair are unchanged.

**Limitations.**

- GPU gauges are whole-device: other processes on the GPU move them, and they do not attribute
  use to this run.
- The recorded runs sample every 0.25 s, so a window shorter than an interval often holds no
  reading and the latest earlier reading stands in; PSI `avg10` is itself a 10 s average.
- vLLM calls carry no server breakdown or token counts live, so their model-server inputs are
  null (ADR 0024).
- A live v5 row waits for a context reading at or after `finish + 0.25 s` with no bound in
  sampling intervals: if a GPU or PSI stream on the step's clock stops, the step waits until the
  run closes. `attribution-latency-v1` measures a run whose sampler runs only inside each step,
  so it cannot measure a 57-input pair (a test documents this); attribution latency for v5 needs
  a harness that keeps sampling between steps.
- The derived model-server differences cross the runner's and the server's clocks and are
  estimates.
