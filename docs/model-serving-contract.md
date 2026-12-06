# Model serving and prediction contract (M03/M04 handoff)

This is the handoff from M03 (LightGBM candidates) and M04 (calibration and abstention) to
serving (B03, Allen) and the dashboard (Meghana). It says what a server must reproduce to feed
the trained models the inputs they learned from, and what each prediction means. The training
and calibration commands, gates and results are in [model training](model-training.md) and
[model calibration](model-calibration.md); this page does not repeat them.

Current pair: classifier and regressor `training-v1+a34ea0be`, calibration
`calibration-v1+08119e78`, trained on `split-v3+932b2df410a7` of `steps-v1.3+aafae73eb211`
under `eval-contract-v3` (`1cab0cbe`, accepted). It is **not promotable**: `calibration.json`
records `blocks_promotion: true`, because four contract gates are `not_evaluated`: held-out
injection method, unseen tasks, instrumentation overhead and attribution latency. Serve it only
behind a flag that labels it as not promoted, or not at all, until a pair has
`blocks_promotion: false`. From 2026-12-04 (PR #127) the pipeline evaluates those four
gates ([evaluation contract](evaluation-contract.md#generalization-and-evidence-gates)); on
dataset v1 they still cannot all pass, so a recalibrated pair still blocks promotion.
Promotion checks and rollback are M05.

From `steps-v1.5` (2026-12-05, [ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md))
a pair may take 20 inputs: the 18 below, then `model_server_psi_stall_fraction` and
`model_server_psi_full_stall_fraction` (step-features-v3). A pair's `preprocessing.json`
`features` must equal exactly one served input list, the 18 of `step-features-v2` or the 20 of
`step-features-v3`; that fixes the feature version the worker computes for it
(`ServedModel.feature_version`) and reports as the model status's `feature_version`. Any other
list is refused (`features_mismatch`).

From `steps-v1.7` (2026-12-06, local and unmerged;
[ADR 0025](adr/0025-step-features-v5-live-step-timings.md)) a pair may also take 57 inputs
(`MODEL_INPUTS_V5`): the 20 of `step-features-v3`, then the 37 `step-features-v5` features in
the order of [step features](step-features.md#step-timings-and-run-context-step-features-v5).
Such a pair is served with `step-features-v5` rows; 18- and 20-input pairs keep `step-features-v2`
and `step-features-v3` rows. A booster whose feature count differs from its list fails at load
(`model_load_failed`), and a row without one of the 57 inputs is refused. The step-own inputs
need the timings agent-runner-v8 sends on terminal step events
([ADR 0024](adr/0024-live-step-timings.md)): from an earlier runner they are missing (NaN), where
the training rows had them backfilled from the run's evidence, so a 57-input pair should score
agent-runner-v8 runs only. Live, the worker holds an executed, non-`other` v5 step until each
GPU and host PSI `avg10` stream on its clock has a reading at or after its finish + 0.25 s (the
host PSI total stream one strictly after it) and every earlier-submitted step on its clock has
ended; if such a stream stops, the step waits until the run closes. The audit at the run's close
compares each stored row's context readings and `history_sha256`. Held-out scoring of a 57-input
pair joins backfilled `step-features-v5` rows; other pairs keep `step-features-v3` rows. A
57-input pair is opt-in (`AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5` on a `steps-v1.7`
release); the default pair stays the 20-input one. No 57-input pair may be promoted before
agent-runner-v8's overhead is measured.

From `steps-v1.4` (2026-12-04, local, unmerged;
[ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)) the model takes 18 inputs, the
last four the `step-features-v2` counter features, and the worker serves `step-features-v2` rows
only. A pair trained on the earlier 14 inputs, such as the current pair above, is refused at load
(`features_mismatch`); serving needs a pair trained on a `steps-v1.4` release.

## Artifacts

`make train-candidates` writes the M03 folder and `make calibrate` the M04 folder (defaults
`.data/candidates/` and `.data/calibration/`). They are local outputs, not versioned in DVC or
registered in MLflow's model registry by default; the same split and code rebuild them byte for
byte (see the reproduction notes in both documents). `make register-model` pushes an evaluated
pair to the registry (MLflow's local registry stands in for the team's GCP one; model
`agentwatch-attribution`, aliases `candidate` and `champion`), and `make model-pipeline-run`
runs the whole pipeline in one image ([model pipeline](model-pipeline.md)).

| File | Folder | What serving uses it for |
|---|---|---|
| `classifier.txt` | M03 | LightGBM multiclass booster (`objective` `multiclass`) |
| `regressor.txt` | M03 | LightGBM booster for the excess-latency fraction (`regression_l1`) |
| `preprocessing.json` | M03 | Feature order, encoding, class order, clip range, model file hashes, versions |
| `calibration.json` | M04 | Temperature, abstention threshold and rule, gate outcomes, `blocks_promotion` |

Before serving, refuse on any mismatch in these checks:

- `classifier.txt` and `regressor.txt` hash to the `model_files` SHA-256 values in both
  `preprocessing.json` and `calibration.json`;
- `calibration.json`'s `training_version` equals `preprocessing.json`'s, `status` is
  `evaluated` in both, and `fitted` is true;
- `preprocessing.json`'s `probability_columns` equal its `class_order`, and
  `calibration.json`'s `probability_columns` equal `preprocessing.json`'s.

PR #76 adds `load_frozen_classifier` (`pipelines/model/src/agentwatch_model/held_out_model.py`)
for held-out scoring. It covers the classifier side only: the `classifier.txt` hash, the
versions and statuses, `fitted`, and `probability_columns` against `class_order` within
`preprocessing.json`. It never reads `regressor.txt` and does not compare `calibration.json`'s
`probability_columns` with `preprocessing.json`'s, so a server reusing it must add the
`regressor.txt` hash checks and that cross-artifact column check itself.

## Inputs

One row per completed agent step. The 18 features, in `preprocessing.json`'s `features` order
(`MODEL_INPUTS`, the dataset schema's FEATURE column order):

| Feature | Unit or encoding | Source |
|---|---|---|
| `queue_seconds` | seconds | Measured wait before a worker started |
| `execution_seconds` | seconds | Worker start to finish wall time |
| `duration_seconds` | seconds | Submission to finish wall time |
| `cpu_seconds` | seconds, or missing | Process and child CPU time; missing when none was recorded |
| `queue_fraction` | 0–1 | `queue_seconds / duration_seconds` |
| `workload_iterations` | count, or missing | Fixed work size; missing on agent replay rows |
| `tests_per_step` | count, or missing | Tests executed by the tool step |
| `worker_capacity` | count, or missing | Sandbox workers available; missing on agent replay rows |
| `cpu_pressure_max_avg10` | percent 0–100, or missing | Max host CPU PSI `some avg10` in the step window |
| `cpu_pressure_available` | boolean | Whether PSI was readable in the window |
| `cgroup_throttled_usec_delta` | microseconds, or missing | cgroup v2 throttled time gained in the step |
| `cgroup_available` | boolean | Whether a throttling delta was measured |
| `telemetry_sample_count` | count | Resource samples inside the window |
| `telemetry_coverage` | 0–1, or missing | Samples received / samples expected at the measured interval |
| `cpu_psi_stall_fraction` | ratio ≥ 0, or missing | Host CPU PSI `some` stall time ÷ wall time over the counter readings bracketing the step (`step-features-v2`) |
| `cgroup_psi_stall_fraction` | ratio ≥ 0, or missing | The same for the runner cgroup's CPU PSI `some` total |
| `cgroup_cpu_usage_rate` | CPU cores ≥ 0, or missing | Runner cgroup CPU time ÷ wall time over its bracket |
| `cpu_window_seconds` | seconds, or missing | Length of the host PSI bracket; missing exactly when `cpu_psi_stall_fraction` is |

Encoding (`packages/attribution/src/agentwatch_attribution/inputs.py`, `encode` and `feature_matrix`):

- A missing reading is passed as NaN and never imputed. LightGBM routes NaN down each split's
  learned default branch. A server must never turn a missing reading into 0: a measured zero
  and a missing reading are different inputs.
- Booleans are 1.0 (true) and 0.0 (false); every other value is a finite float64.
- Columns follow `features` order exactly; a row without one of them is refused.
- The definitions, units and clocks are those of the dataset schema
  (`pipelines/data/src/agentwatch_data/schema.py`); a server computing them from live spans
  must use the same windows, brackets and clocks as `step-features-v2` (and `-v3` or `-v5` for
  20- or 57-input pairs; [step features](step-features.md)); the worker computes them with the
  same functions.
- Live, the worker keeps a step pending until each usable counter stream on its clock has a
  reading at or after its finish (normally up to one sampling interval later), so a served step
  does not lack counter inputs that its training rows had only because the closing reading was
  late. The wait ends when the counter's own source has a reading three declared sampling
  intervals past the finish (`CLOSING_READING_WAIT_INTERVALS`), or when the run closes; a run
  without a declared interval, or a source that stops entirely, waits until the run closes. A
  step scored after the wait ends without its closing reading has those inputs missing.

The current pair was trained only on `step-features-v1` rows (agent replays, mostly on Ollama).
On the held-out A06 vLLM sweeps its timing inputs were present but shifted: median
`execution_seconds` 0.71 s against 0.15 s in training (PR #78, not yet merged).

## Outputs

For each row:

1. **Raw class probabilities.** `classifier.predict(features)` gives one probability per class in
   `probability_columns` order (`none`, `cpu_sandbox`, `inference`, `retrieval`). The saved
   model files contain only the best iterations (`best_iterations` in `preprocessing.json`), so
   predict with all trees. `mixed` is never predicted: the classifier learned single-class steps
   only.
2. **Calibrated probabilities** (`calibration.py`, `scale`): clip each probability to
   [1e-12, 1], take its log, divide by `temperature` (0.897 for the current pair), and apply a
   softmax across the classes. Temperature scaling keeps the top class unchanged.
3. **Confidence** is the largest calibrated probability.
4. **Abstention**: the prediction abstains when confidence is below `abstention_threshold`
   (0.647 for the current pair), as `abstain_when` states. An abstaining prediction has no
   attributed resource; show it as uncertain, not as `none`.
5. **Predicted class**: the top class, reported only when the prediction does not abstain.
   `none` means no contended resource was identified for the step, not that its telemetry was
   complete.
6. **Excess-latency fraction**: `regressor.predict(features)` clipped to
   `excess_fraction_clip` ([0, 1]): the estimated share of the step's duration spent as excess
   waiting. It is an estimate, not a measured queue delay; keep it distinct from
   `queue_seconds` and from measured resource saturation.

## What the dashboard must show

- The model identity: `training_version`, calibration `version`, and that the pair is not
  promoted while `blocks_promotion` is true.
- Abstentions as their own state, with the confidence and threshold, never folded into `none`.
- The step's telemetry status and missing inputs (for example `telemetry_coverage` missing or
  `cpu_pressure_available` false), beside the prediction, since missing readings are inputs the
  model saw as missing.
- The excess-latency fraction labelled as an estimate.
- No causal wording: a prediction attributes likely contention; it does not establish a cause.

## Limits of the current pair

From the M03 and M04 results and the held-out A06 scoring (PR #76, not yet merged): one training
task group, one test task, a small validation split shared with early stopping, test ECE worse after
calibration than before (0.0178 against 0.0074), and on the A06 vLLM sweeps a 0.288 miss rate on
queued model calls with 13% abstention. These bound what the dashboard may claim for it.

## Served live

B03 serves this contract from the worker for live runs: configuration, model states and the
step-completion-to-visible-attribution measurement are in
[attribution serving](attribution-serving.md), and the wire contract is in
[live ingestion](live-ingestion.md#attribution). The current pair is served only behind
`AGENTWATCH_ALLOW_UNPROMOTED_MODEL`, with every prediction labelled not promoted.
