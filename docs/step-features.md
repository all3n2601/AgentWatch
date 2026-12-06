# Shared step features (B02)

Status: `step-features-v1` implemented October 24, 2026 in
[`packages/features`](../packages/features/src/agentwatch_features/) (`agentwatch-features`).
Board task B02, owner Allen, partner reviewer Akshay. Training and serving import the same
functions; no second implementation exists. No prediction is produced here: serving rule and
model results is B03.

| Version | Module | Input | Window | Consumers |
| --- | --- | --- | --- | --- |
| `steps-v1.2` | `agentwatch_features.legacy` | Completed-run sampler rows | Submission to finish, both inclusive | `pipelines/data` flattening; CPU and coding rows of released datasets |
| `step-features-v1` | `agentwatch_features.live` | Applied live StepEvents and ResourceSamples | `[started_tick_ns, finished_tick_ns)` in the step's clock domain | Agent replay rows of `steps-v1.3` (D03 dataset v1 to v3); worker serving until `step-features-v2` |
| `step-features-v2` | `agentwatch_features.live_v2` | As `step-features-v1` | v1's window, plus each counter's readings bracketing it | Worker join (`agentwatch_worker.live_features`); B03 serving for 18-input pairs, and the rows written when no pair is served; agent replay rows of `steps-v1.4`; held-out sweep rows |
| `step-features-v3` | `agentwatch_features.live_v3` | As `step-features-v1` | v2's, plus the model server cgroup readings at each model call's edges | Agent replay rows of `steps-v1.5` (`split-v7`, `eval-contract-v7`); worker join and B03 serving for 20-input pairs; held-out sweep rows ([ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)) |
| `step-features-v5` | `agentwatch_features.live_v5` | As `step-features-v1`, plus the timings on terminal step events (ADR 0024) | v3's, plus GPU and host PSI readings around the step and the run's earlier steps | Agent replay rows of `steps-v1.7` (`split-v9`, `eval-contract-v9`, proposed); worker join and B03 serving for 57-input pairs ([ADR 0025](adr/0025-step-features-v5-live-step-timings.md)) |

`steps-v1.2` definitions are unchanged; see the [data card](data-card.md). The two versions use
different windows and inputs, so their values are not interchangeable. `step-features-v1` has
no workload-size or worker-capacity features: live registrations do not record them. A model
trained on `steps-v1.2` columns cannot consume `step-features-v1` rows without a new, explicitly
versioned mapping.

**Dataset v1 mapping (`steps-v1.3`, D03).** The `steps-v1.3` release carries both versions in the
same 14 feature columns and labels every row with its `feature_version` column: CPU and coding
run rows are `steps-v1.2`, agent replay rows are `step-features-v1`. For replay rows the
`step-features-v1` values are copied into the columns of the same name; `workload_iterations`,
`worker_capacity` and `tests_per_step`, which `step-features-v1` does not define, are null (never
zero). Each replay row is computed with `compute_feature_rows` from that replay's own
`live-journal.jsonl` and the declared interval in its `agent-evidence.json`, and its timings must
equal the `experiment.json` timings its label used within 1e-6 s. Consumers that mix the two
versions must read `feature_version`; the values are not interchangeable. In release
`steps-v1.3+aafae73eb211` the 5,603 replay rows have telemetry `present` 427, `empty` 3,445 and
`no_overlap` 1,731: model calls and retrievals have no v1-metric samples on their target, and
millisecond tool steps fall between 0.25 s samples (see the
[data card](data-card.md#missingness-per-feature-version)).

**`step-features-v2` (`steps-v1.4`, [ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)).**
Every `step-features-v1` feature, computed by the v1 code and unchanged, then four CPU counter
features from the readings that bracket each step (see
[Counter brackets](#counter-brackets-step-features-v2)). A `steps-v1.4` release carries them in
four appended FEATURE columns; its replay rows are `step-features-v2` and its run rows leave the
four null. No `steps-v1.4` release has been built yet (2026-12-04).

**`step-features-v3` ([ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)).** Every
`step-features-v2` feature, computed by the v2 code and unchanged, then two model server stall
features for model calls (see [Model server brackets](#model-server-brackets-step-features-v3)).
A `steps-v1.5` release carries them in two appended nullable FEATURE columns (0 to 1.05); its
replay rows are `step-features-v3`, and run rows, steps that are not model calls and replays
recorded before `agent-runner-v6` or without the reader leave the two null. `split-v7`
(`split-assignment-v7.toml`, `eval-contract-v7`) is `split-v6` with `feature_versions =
["step-features-v3"]`. The model pipeline trains these 20 inputs (`MODEL_INPUTS_V3`) unless
`AGENTWATCH_MODEL_FEATURE_VERSION` names `step-features-v2` (18 inputs). The worker computes and
stores rows of the served pair's feature version, `step-features-v2` when no pair is served (the
rules read no v3 input), and keeps serving 18-input pairs with `step-features-v2` rows
([serving contract](model-serving-contract.md)). The first `steps-v1.5` release,
`steps-v1.5+6e19097f890b` (2026-12-05), passed the TFDV gate, and its schema
(`steps-v1.5.pbtxt`) was re-frozen from that release.

**`step-features-v5` ([ADR 0025](adr/0025-step-features-v5-live-step-timings.md), 2026-12-06,
local and unmerged).** Every `step-features-v3` feature, computed by the v3 code and unchanged,
then 37 features from each step's own timings and its run's context (see
[Step timings and run context](#step-timings-and-run-context-step-features-v5)). It needs the
optional timings agent-runner-v8 sends on terminal step events
([ADR 0024](adr/0024-live-step-timings.md)); for journals recorded earlier, the dataset builder
backfills them from the run's `agent-evidence.json` with the same mapping. A `steps-v1.7`
release carries the 37 in appended nullable FEATURE columns; its replay rows are
`step-features-v5` and its run rows leave them null. `split-v9` (`split-assignment-v9.toml`,
`eval-contract-v9`, proposed) is `split-v7` with `feature_versions = ["step-features-v5"]`.
All of it is opt-in: the current schema stays `steps-v1.5` and the model pipeline's default
inputs `step-features-v3`'s 20. A `steps-v1.7` release is built with
`make dataset DATASET_SCHEMA=steps-v1.7`, and the pipeline trains its 57 inputs
(`MODEL_INPUTS_V5`) when `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`. The worker
computes v5 rows for a 57-input pair, and the held-out scoring of such a pair joins backfilled
v5 rows (other pairs keep v3 rows from the journal as recorded). The first local release,
`steps-v1.7+66d9c40a59b0` (2026-12-06, not versioned), passed the TFDV gate, and
`steps-v1.7.pbtxt` was frozen from it.

## Using it

```python
from agentwatch_features import compute_feature_rows

result = compute_feature_rows(step_events, resource_samples, declared_interval_seconds)
result.rows               # one validated FeatureRow per terminal step, ordered by step_id
result.incomplete_step_ids  # steps whose applied history is not terminal yet
```

`compute_feature_rows_v2` and `compute_feature_row_v2` take the same arguments, raise the same
errors and return `FeatureRowV2` rows (`FEATURE_NAMES_V2`); the worker uses them.

Pass one run's **applied** step revisions (not pending ones) and that run's samples. The worker
helper `live_feature_rows(store, run_id, declared_interval_seconds)` loads them from PostgreSQL
for the selected run UUID and raises `MissingRunError` for an unknown run. The live registration
does not record a sampling interval; pass the producer's declared interval, or `None` to leave
coverage null. Never pass an observed interval as the declared one.

## Window join

A sample joins a step only when run, `resource_id`, `service_id` and `clock_id` all match the
step, and `started_tick_ns <= tick_ns < finished_tick_ns`. A sample exactly at finish belongs to
the next window. Samples in another clock domain are never compared with the step's ticks.
Only `cpu.psi.some.avg10.v1` and `cpu.cgroup.throttled_usec.v1` are read; newer metrics never
change a v1 row. Exact sample retries count once; a reused sample UUID with different content,
or two readings sharing a resource/service/clock/metric/tick, raises `ValueError`.

| Telemetry status | Meaning | Coverage |
| --- | --- | --- |
| `present` | At least one sample inside the window | Computed |
| `no_overlap` | Same-domain samples exist for the target, none inside the window | Computed (0 when an interval fits) |
| `empty` | The step's target has no v1-metric samples in this run, so no sampler is known to target it | Null: an unsampled target is not a sampler that lost every reading |
| `unaligned` | The target's samples are all in other clock domains | Null |
| `missing` | The step never started, or has no measured resource/service identity | Null |

## Features

The feature map holds exactly these keys, in this order (`FEATURE_NAMES`, from the typed
`StepFeatures` model). Unknown or missing keys, and wrongly typed values such as a boolean
where a number is required, fail validation. Identity, lineage, run configuration, rule output and labels are never
features.

| Feature | Unit | Definition |
| --- | --- | --- |
| `queue_seconds` | s | Start − submission ticks; null if never started |
| `execution_seconds` | s | Finish − start ticks; null if never started. Not pure work |
| `duration_seconds` | s | Finish − submission ticks; for unstarted terminal steps, to the terminal notification |
| `cpu_seconds` | s | Producer-measured process CPU; null when not measured |
| `queue_fraction` | 0–1 | Queue ÷ duration; null for zero duration or no start |
| `cpu_pressure_max_avg10` | percent | Maximum host PSI `some avg10` inside the window; null unless every PSI reading there was measured |
| `cpu_pressure_available` | bool | Whether the maximum above was measured |
| `cgroup_throttled_usec_delta` | µs | Last − first throttled counter inside the window: a lower bound for the step. Null with fewer than two readings, any unmeasured reading, or any decrease (counter reset) |
| `cgroup_available` | bool | Whether the delta above was measured |
| `telemetry_sample_count` | count | Distinct sample ticks inside the window, across both metrics and all availability states |
| `telemetry_coverage` | 0–1 | Sample count ÷ whole declared intervals in the window (integer nanoseconds), capped at 1; null without a declared interval or when the window is shorter than one interval |

A measured zero stays `0.0` with its availability flag true; an unsupported, missing, malformed
or unavailable reading stays null with the flag false. Host-wide PSI and cumulative counters are
context, not step-exclusive load or host-saturation evidence. Overlapping parent/child windows
can share samples; never sum their aggregates as independent totals.

`FeatureRow` also carries the contract envelope: source event IDs (every applied revision),
source sample IDs (joined samples), the window, timings, and telemetry status, sample count,
coverage, declared interval and observed interval (median gap between distinct joined ticks).
Rows reject internal disagreement: feature timings or telemetry that differ from the
envelope, an availability flag that contradicts its value, a `queue_fraction` that is not
queue ÷ duration (within 1e-6), present telemetry without sample lineage, aggregates without
present telemetry, or a non-`missing` status for a step that never started.

## Counter brackets (`step-features-v2`)

`agentwatch_features.live_v2` reads three cumulative counters the agent samples beside the v1
metrics: `cpu.psi.some.total_usec.v1` (host `/proc/pressure/cpu` `some` total),
`cpu.cgroup.psi.some.total_usec.v1` and `cpu.cgroup.usage_usec.v1` (the runner's own cgroup),
all in microseconds. For each metric, on the step's clock, the bracket is the latest reading
with `tick_ns <= started_tick_ns` and the earliest with `tick_ns >= finished_tick_ns`. Readings
are matched by clock and metric only, never by the step's resource, so model calls and
retrievals are bracketed by the tool host's readings. A reading at the start opens the bracket
(it is inside v1's window); a reading exactly at the finish closes it (v1 gives it to the next
window; as a point-in-time counter value it is also this step's end). Consecutive steps share
boundary readings.

| Feature | Unit | Definition |
| --- | --- | --- |
| `cpu_psi_stall_fraction` | ratio | Host PSI `some` total gain ÷ bracket length in µs |
| `cgroup_psi_stall_fraction` | ratio | The same for the runner cgroup's PSI `some` total |
| `cgroup_cpu_usage_rate` | CPU cores | Runner cgroup CPU usage gain ÷ bracket length in µs |
| `cpu_window_seconds` | s | Host PSI bracket length (end tick − start tick); null exactly when `cpu_psi_stall_fraction` is |

A value is null, never zero, when a bracketing reading is absent or not `measured`, any reading
between them is not `measured`, the counter decreases anywhere in the bracket (reset), or the
bracket has zero length. A metric reported by more than one resource or service in a clock
domain gives null there (its readings are not one counter). Values are finite and at least 0;
no upper bound is asserted. The kernel's `some` total grows at most at wall-clock rate, so a
stall fraction above 1 can only come from the counter or from the microseconds between a
sample's tick and its read, and is kept as measured. A usage rate above 1 is several cores.
The bracket covers the whole step and normally extends up to about one sampling interval past
each end, so these are rates around the step, not step-exclusive load. Its width is not
bounded: a sampler gap widens the bracket, and the rate then averages over time outside the
step. `cpu_window_seconds` records the width; no maximum is enforced (ADR 0020, limitations).
A reset is seen only as a decrease between two readings in the bracket: a counter that resets
and climbs back above its previous reading before the next reading shows no decrease, so its
gain is wrong (too small) and the value is not nulled (ADR 0020, limitations).
A step whose counter features fail validation (such as a gain with no finite rate) is invalid
evidence for that step only: `compute_feature_rows_v2(..., isolate_invalid_steps=True)` lists
it in `invalid_step_ids`.

`FeatureRowV2` keeps every v1 envelope field and meaning (`source_sample_ids` are still the
samples inside the window) and adds `counter_sample_ids`: the start and end reading of each
counter with a value, in the metric order above. It rejects a window without its stall fraction,
a counter feature without its two readings, and counter features on a step that never started.

Live serving sees a closing reading only after it arrives, up to one interval after the step
finishes. `FeatureRowsV2.open_bracket_step_ids` lists the steps for which a usable counter
stream (one source in the clock domain) on their clock has no reading at or after their finish
yet, while that stream's own source (resource and service) has no reading of any metric
`CLOSING_READING_WAIT_INTERVALS` (3) declared sampling intervals past the finish. The worker
keeps those steps pending until the reading arrives, the source reports past that limit, or the
run closes, so it does not store counter inputs that are null only because a closing reading was
late. Only the counter's own source advances the limit: the agent reads a resource's counters
and its other CPU metrics in one probe at one tick, so a late round (as under CPU contention)
delays both together, and another sampler's readings never cut a step off. A source that keeps
reporting for three rounds without the counter has stopped that metric, so one stopped stream
cannot hold every later step until the run closes; three rounds rather than one allow for a
round delivered in two batches and for third-party samplers that read metrics at different
ticks. A clock without usable counter streams never waits and an ambiguous stream (two sources)
is never waited for. A source that stops entirely, and a run registered without a sampling
interval, wait until the run closes. A step stored after the limit keeps its counter inputs null
even if the reading arrives later; offline, the whole journal would give it a bracket, so live
and training rows can differ for such a step.

## Model server brackets (`step-features-v3`)

`agentwatch_features.live_v3` reads two cumulative counters that `agent-runner-v6` records,
with a cgroup reader configured, just before each model call starts and just after it ends, on
the call's own inference resource: `inference.server_cgroup.cpu.psi.some.total_usec.v1` and
`inference.server_cgroup.cpu.psi.full.total_usec.v1`, the PSI `some` and `full` totals of the
model server container's own cgroup, in microseconds. During a model call the runner's cgroup
is idle, so v2's counters cannot see the server waiting for CPU; these can.

| Feature | Unit | Definition |
| --- | --- | --- |
| `model_server_psi_stall_fraction` | ratio | Model server cgroup PSI `some` gain ÷ the call's bracket length in µs |
| `model_server_psi_full_stall_fraction` | ratio | The same for the `full` total |

For each metric, the bracket is found with v2's rule (`bracket_stream`), but only among
readings of the step's own resource, service and clock, and then tied to this call: the start
reading must not precede the step's submission, and neither reading may be more than 1 s
(`MAX_EDGE_GAP_NS`) from the edge it bounds. Each reading's tick is its read's midpoint, and
the runner records the read's duration (`inference.server_cgroup.read_seconds.v1`) at the same
tick. Declared before any reading was recorded (ADR 0022): both durations must be measured and
together at most 10% of the bracket span (`MAX_READ_SHARE_OF_SPAN`), and a fraction above 1.05
(`1 + STALL_FRACTION_TOLERANCE`) is null rather than kept. A value is null, never zero, for every step that is
not a model call, for model calls in journals without these readings (every run before
`agent-runner-v6`, and runs without a reader), and when a bracketing reading is absent, not
measured (an unreachable reader, a container restarted during the call, a kernel without
`full`), decreasing, too far from its edge, read too slowly against the span, or the bracket
has zero length. So every step with a v2 row has a v3 row. Values are finite, at least 0 and at
most 1.05; a measured zero gain stays `0.0`. A row carries no reason for a null; the agent's
coverage report does.

`FeatureRowV3` keeps every v2 envelope field and meaning and adds `model_server_sample_ids`:
the start and end reading of each model server feature with a value, in the metric order above,
then the reads' durations they used.
It rejects these features on any step other than an executed model call, and a feature without
its two readings. `compute_feature_rows_v3` lists a model call whose end reading has not
arrived in `open_bracket_step_ids`, beside v2's waiting steps (a call that never started never
waits); a call ended by cancellation
never gets one, so a live scorer would wait for it until the run closes.

## Step timings and run context (`step-features-v5`)

`agentwatch_features.live_v5` appends 37 features, the `ALL_noC` family of the 2026-12-06
study, in its order. The step-own families read the step's own terminal event: its
`model_call_timing`, `test_run_timing` or `retrieval_timing`
([live ingestion](live-ingestion.md#optional-step-timings-agent-runner-v8)). The context
families read resource samples on the step's clock. Only `measured` readings are used, and a
(clock, metric) stream reported by more than one resource or service is ambiguous and gives no
value, as for v2's counters. Every value is null, never zero, when an operand is missing, a
denominator is zero, the run has no earlier value or its median is not above zero, or the step
type does not apply (a row carrying another step type's feature is refused). As in the study,
only an executed step that is not `other` has v5 features: a step that never started and an
`other` step (such as the run's root) keep all 37 null, read no reading and no history, and a
row of one carrying a v5 value or lineage is refused. Nothing outside the run is read.

| Family | Features | Step types | Definition |
| --- | --- | --- | --- |
| Model server (11) | `model_output_seconds_per_token`, `model_prompt_seconds_per_token` | `model_call` | Server output (prompt) evaluation seconds ÷ output (prompt) tokens |
| | `model_server_load_seconds`, `model_server_unattributed_seconds`, `model_client_outside_server_seconds`, `model_time_to_first_output_seconds` | `model_call` | The timing's values, in seconds |
| | `model_first_output_to_last_chunk_seconds` | `model_call` | Time to the last chunk minus time to first output, in seconds; may be negative and is kept |
| | `model_request_offset_seconds` | `model_call` | (request tick − start tick) ÷ 10^9 |
| | `model_output_tokens`, `model_prompt_tokens` | `model_call` | Token counts the server reported |
| | `model_runner_overhead_seconds` | `model_call` | `execution_seconds` minus the runner's wall time around the request (`client_wall_seconds`); signed |
| GPU (5) | `gpu_utilization_mean_percent`, `gpu_utilization_max_percent`, `gpu_sm_clock_mean_mhz`, `gpu_power_mean_watts`, `gpu_memory_utilization_mean_percent` | every executed step | Mean (max) of `gpu.nvml.utilization.gpu.v1`, and the means of `gpu.nvml.clock.sm_mhz.v1`, `gpu.nvml.power.usage_watts.v1` and `gpu.nvml.utilization.memory.v1`, over `[start − 0.25 s, finish + 0.25 s]`, both inclusive; with no reading inside, the latest at or before the window start |
| Previous-step gap (1) | `previous_step_gap_seconds` | history steps | This step's submission tick minus the previous history step's finish tick, in seconds; may be negative (overlap); null for the first |
| Test sub-timings (4) | `test_subprocess_wall_seconds`; `test_startup_seconds` (wall − `reported_test_seconds`, signed); `test_cpu_seconds_per_wall_second` (`cpu_seconds` ÷ wall); `test_outside_subprocess_seconds` (`execution_seconds` − wall, signed) | `tool` steps with a `test_run_timing` (`run_tests`, the runner's verification) | From the step's `test_run_timing` |
| Retrieval sub-timings (4) | `retrieval_service_wall_seconds`; `retrieval_service_cpu_seconds`; `retrieval_cpu_seconds_per_wall_second`; `retrieval_outside_service_seconds` (`execution_seconds` − service wall, signed) | `retrieval` | From the step's `retrieval_timing` |
| Host PSI (5) | `host_psi_stall_fraction_before_start` | every executed step | Gain of `cpu.psi.some.total_usec.v1` from the latest reading at or before start − 1 s to the earliest at or after the start ÷ that span in µs |
| | `host_psi_peak_stall_fraction` | every executed step | The largest such fraction over consecutive readings whose interval overlaps `[start − 0.5 s, finish + 0.25 s]` (decreases skipped) |
| | `host_psi_avg10_before_start`, `host_psi_avg10_max`, `host_psi_avg10_change_since_run_start` | every executed step | The latest `cpu.psi.some.avg10.v1` at or before the start; its max over `[start − 1 s, finish + 0.25 s]` (else the latest before); the first of these minus the run's first reading (signed) |
| Within-run ratios (7) | `model_output_seconds_per_token_to_run_median`, `model_prompt_seconds_per_token_to_run_median`, `model_client_outside_server_seconds_to_run_median`, `model_server_unattributed_seconds_to_run_median`, `model_server_load_seconds_to_run_median` | `model_call` | The step's value ÷ the median of the same value over earlier history steps that have it |
| | `test_subprocess_wall_seconds_to_run_median` | `tool` | The same, over earlier test runs |
| | `execution_seconds_to_run_median` | history steps | `execution_seconds` ÷ the median over earlier history steps of the same step type and step-id prefix (the text before the first `-`) |

The history is kept per clock: on the step's own clock, the run's executed steps that are not
`other` and ended `completed` or `failed`, ordered by submission tick, then step_id, among the
steps with a valid terminal row. Ticks of different clocks are never compared or subtracted, so
the first history step on a clock has no gap and no ratio.

`FeatureRowV5` keeps every v3 envelope field and adds `context_sample_ids` (each GPU and host PSI
reading a feature used, once, in reading order; bounded by the step's window),
`history_step_count` (the earlier history steps on its clock) and `history_sha256` (the SHA-256
of their step IDs in history order, each as a JSON string followed by a newline; an empty
history has the SHA-256 of no bytes), so a row stays small however long the run. The worker's
audit at the run's close compares the readings and the digest, so a late reading or a changed
history marks a stored row's evidence changed. Beside v3's waiting steps,
`compute_feature_rows_v5` lists in `open_bracket_step_ids` an executed step that is not `other`
while a GPU or host PSI `avg10` stream on its clock has no reading at or after
`finish + 0.25 s` or the host PSI total stream none strictly after it (the peak stall reads the
interval that starts at a total exactly at the window's end), and a history step behind an
earlier-submitted step on its clock (not `other`) that has no terminal applied event yet. This
wait has no bound in sampling intervals: if such a stream stops, the step waits until the run
closes. A row cannot wait for an earlier-submitted step it has not seen; the agent runner never
sends one late (it submits on one thread and delivers records in order), and for any other
producer the close audit flags the row through `history_sha256`.

`compute_feature_rows_v5(..., step_ids=...)` extends only the wanted rows: a live pass costs the
steps it attributes plus one pass over the run's history, and a wanted row's values equal its
values in a whole-run pass. For a dataset, `agentwatch_data.timing_backfill` decides from the
evidence's `configuration.runner_version` whether to backfill: an agent-runner-v8 or later
journal is used as recorded, an earlier one is backfilled, and timings on a journal whose
evidence names an earlier runner (or none) reject the replay. A step whose backfilled event the
contract refuses has no terminal event, as live ingestion would never have applied it, so it has
no row and is in no other step's history.

Limits: the GPU gauges are whole-device (other work on the GPU moves them); the recorded runs
sample every 0.25 s, so a short step often reads the latest earlier sample; `avg10` is itself a
10 s average; vLLM calls carry no server values or tokens live, so their model server features
are null; and the model server differences cross two clocks and are estimates. In the local
release `steps-v1.7+66d9c40a59b0`, 46,176 of 46,936 model calls have server values, 16,570 tool
steps have test timings and all 10,411 retrievals have retrieval timings, every one of them
backfilled.

## Verification and limitations

- `packages/features/tests/test_live_features.py`: 55 synthetic, test-only cases for measured
  zero versus unsupported, units, counter resets, half-open windows, incomplete/partial windows,
  cancellation before start, zero duration, identity and clock joins, retries, conflicts and row
  validation. 100% line and branch coverage of `live.py`.
- `services/worker/tests/test_live_feature_join.py`: isolated-schema PostgreSQL cases for
  stored joins, pending revisions, late samples and a missing run, and for `step-features-v2`:
  a model call bracketed by the tool host's counters and a late closing reading.
- `packages/features/tests/test_live_features_v2.py`: synthetic cases for exact boundary
  readings, missing and unmeasured readings, resets, zero-length brackets, other resources,
  several clocks, ambiguous sources, envelope validation, v1 values equal to the v1 rows, and
  the bounded wait for a closing reading (a stopped stream, an ambiguous stream, no interval);
  `fixtures/step-features-v1-golden.json` freezes v1 output written before v2 existed.
- `packages/features/tests/test_live_features_v3.py`: synthetic cases for a model call's own
  edge readings, journals without them (rows with null inputs), other step types, readings of
  another call or too far from an edge, unmeasured and `full`-less readings, resets, measured
  zero, other clocks and servers, waiting calls, row validation, v2 values equal to the v2 rows,
  and v2 rows unchanged by the readings. `tests/contract/test_model_server_cpu_features.py`
  runs the agent runner with test doubles and a fake reader and computes v3 rows from its
  journal. No real journal with these readings exists yet (2026-12-05).
- `packages/features/tests/test_live_features_v5.py` (2026-12-06): synthetic cases for each
  family, nulls for missing operands and zero denominators (never zero), the negative chunk
  difference, window margins and the latest-before fallback, unmeasured and ambiguous streams,
  decreasing PSI totals, history order and membership, per-clock histories, zero medians,
  unchanged v3 values and lineage, the live waits (a PSI total at the window's end, a gauge at
  it, unexecuted and `other` steps that do not wait, another clock's unfinished step), wanted
  rows equal to whole-run rows, the history digest of a late earlier submission, rows computed
  from the whole run, and rows refusing another step type's features or a v5 value on an
  unexecuted or `other` step. `tests/contract/test_step_timing_features.py` runs the agent runner with test
  doubles: backfilled and carried timings give the same v5 rows, and the worker, fed the same
  records, computes the same rows and model inputs as the dataset builder. No real
  agent-runner-v8 journal exists yet.
- 2026-12-04, read-only on the recorded replay evidence (756 journals, 8,568 steps): every v1
  value of the v2 rows equals `step-features-v1`'s; the counter features are present on 3,547
  of 3,780 model calls, all 756 retrievals and 2,044 of 3,276 tool steps (504 never started, 728
  finished after the run's last sample); no stall fraction exceeded 1. No real journal is
  committed as a test fixture.
- `pipelines/data/tests/` pass unchanged against the moved `steps-v1.2` functions.
- A synthetic run at the contract bounds (1,000 steps, 99,000 samples) computes in about
  0.1 s locally: samples are deduplicated and indexed once per run, then each window is
  found by binary search.
- No HTTP endpoint serves feature rows yet; B03 decides how rows are served and stored.
- Coverage needs the producer's declared sampling interval, which live runs do not record.
- Real agent runs have been joined offline from recorded journals (D03, 2026-11-06: 5,603 rows
  from 598 replays in `steps-v1.3+aafae73eb211`, `pipelines/data/tests/test_replay_rows.py` for
  the join). Sampling overhead and achieved intervals are not measured by these changes.
