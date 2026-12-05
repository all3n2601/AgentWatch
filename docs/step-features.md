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
| `step-features-v2` | `agentwatch_features.live_v2` | As `step-features-v1` | v1's window, plus each counter's readings bracketing it | Worker join (`agentwatch_worker.live_features`); B03 serving; agent replay rows of `steps-v1.4`; held-out sweep rows |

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
