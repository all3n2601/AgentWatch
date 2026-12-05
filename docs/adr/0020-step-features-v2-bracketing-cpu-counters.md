# 0020: step-features-v2 brackets each step with cumulative CPU counters

Date: December 4, 2026. Status: proposed in #133 (see Decision for who accepts it), with
`eval-contract-v5` set to `accepted` before merge so its identifier does not move. Adds feature
version `step-features-v2`, dataset schema `steps-v1.4`, `split-v5`
(`pipelines/data/src/agentwatch_data/split-assignment-v5.toml`) and `eval-contract-v5`. Keeps
`step-features-v1`, `steps-v1.3`, `split-v4` and `eval-contract-v4` (now
`pipelines/model/evaluation-contract-v4.toml`, identifier `cea1ed2a`) unchanged, so their
releases, splits and results still rebuild.

**Context.** Evaluation 1 on dataset v3 (`steps-v1.3+9e9fc3e93ff8`, `split-v4+4191d0481638`)
passed nine contract gates but failed the bias check: the single-class contention slices were
correct 0.816 of the time against 0.954 overall on test, and 0.828 against 0.954 on validation
(disparity 0.126, above 0.10). The weakness was first seen on test and then confirmed on
validation. Its cause is `cpu_sandbox` (test recall 0.27, mostly predicted `none`): the
`step-features-v1` CPU features are missing on most training rows (`cpu_seconds` 80%,
`cpu_pressure_max_avg10` 89%, `cgroup_throttled_usec_delta` 99.6%). Short steps finish between
two 0.25 s resource samples, and v1 joins only samples inside the step window
(`[started_tick_ns, finished_tick_ns)`, on the step's own resource). Model calls and retrievals
never have CPU samples, because the agent attaches CPU samples to its tool host only.

Every recorded journal since October 25, including all evidence in the store, already samples
three cumulative counters every 0.25 s that v1 never reads
(`services/agent/src/agentwatch_agent/resources.py`, `COUNTER_METRICS`):
`cpu.psi.some.total_usec.v1` (host `/proc/pressure/cpu` `some` total),
`cpu.cgroup.psi.some.total_usec.v1` and `cpu.cgroup.usage_usec.v1` (the runner's own cgroup). A
counter's readings just before a step starts and just after it finishes bound what happened
across the whole step, with no sample inside the window. So a new feature version can be
computed from the existing evidence, without recording again.

**Decision.** Proposed by Benoy Joseph (benoyj20) on 2026-12-04, before any model was trained
or scored on `step-features-v2` rows. Accepted only through approval of PR #133 by the repository
owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb).
Until both approve, this is a proposal.

- `step-features-v2` is every `step-features-v1` feature, computed by the v1 code and
  unchanged, plus four features, in this order: `cpu_psi_stall_fraction`,
  `cgroup_psi_stall_fraction`, `cgroup_cpu_usage_rate`, `cpu_window_seconds`.
- **Bracket.** For each counter metric, on the step's clock: the latest reading with
  `tick_ns <= started_tick_ns` and the earliest reading with `tick_ns >= finished_tick_ns`.
  Readings are matched by clock and metric only, never by the step's resource: the counters are
  host-wide or describe the runner's cgroup, so model calls and retrievals are bracketed by the
  tool host's readings. This is consistent with v1's half-open window: a reading at the start
  belongs to the window in v1 and is the start reading here; a reading exactly at the finish
  opens the next window in v1 and, being a point-in-time counter value, is also this step's
  end reading. Consecutive steps share boundary readings, and their brackets tile time.
- **Values.** Counter values are microseconds and ticks nanoseconds. A stall fraction is the
  counter's gain divided by the bracket length in microseconds; `cgroup_cpu_usage_rate` is the
  same for CPU usage, in cores. `cpu_window_seconds` is the host PSI bracket's length in
  seconds, defined exactly when `cpu_psi_stall_fraction` is.
- **Missing, never zero.** A value is null when a bracketing reading is absent or not
  `measured`, any reading between them is not `measured`, the counter decreases anywhere in the
  bracket (a reset), or the bracket has zero length. Taking the latest reading of any
  availability and requiring it to be measured is the same rule as taking the latest measured
  reading and requiring nothing unmeasured after it. A metric reported by more than one
  resource or service in one clock domain is ambiguous (two cgroups would be mixed) and gives
  null in that domain; recorded journals have one CPU source per run.
- **Bounds.** Values are finite and at least 0. No upper bound is asserted: the kernel's PSI
  `some` total grows at most at wall-clock rate, so a stall fraction above 1 can only come from
  the counter itself or from the microseconds between a sample's tick (taken just before the
  probe reads) and the read. It is kept, not clipped. A usage rate above 1 is several cores.
- The row envelope keeps v1's fields and meanings (`source_sample_ids` are still the samples
  inside the window) and adds `counter_sample_ids`, the start and end reading of each counter
  with a value.

**Consequences.**

- `steps-v1.4` appends the four FEATURE columns (nullable, minimum 0) after every `steps-v1.3`
  column; replay rows follow `step-features-v2`, and `feature_version` allows `steps-v1.2` and
  `step-features-v2`. Run rows leave the four null. `steps-v1.3` releases and their frozen
  contract and TFDV schema are unchanged; a split reads each release's FEATURE columns from its
  own shipped contract, so a `steps-v1.3` release still splits as before.
- `split-v5` is `split-v4` with `feature_versions = ["step-features-v2"]`: the same tasks,
  experiments, methods and sweeps are placed by the same rules. `eval-contract-v5` differs from
  `eval-contract-v4` only in `[splits]` `method` and `assignment` and in `[dataset]`
  `schema_version`, which it pins to `steps-v1.4` (v5 was new and unused when this was
  changed in review). A split of a release with no row of the assignment's feature definitions
  is refused by name instead of being made empty. Results under
  `eval-contract-v4` are not comparable with `eval-contract-v5` results: the rows and features
  differ. `overhead-evidence-v3` declares the same strict, empty selection for
  `eval-contract-v5`.
- The model takes 18 inputs (`MODEL_INPUTS`), the last four the counter features. A served pair
  trained on the earlier 14 is refused at load (`features_mismatch`), and the worker computes
  and stores `step-features-v2` rows only. Rows stored as `step-features-v1` stay in the
  database; the API returns them, and the web view shows them as another feature version. A run
  that holds only `step-features-v1` rows gains one `step-features-v2` row per terminal step at
  its next attribution read, as after any change of serving key; its v1 rows are never
  rewritten, re-audited or removed and keep their `sequence`, and later reads add nothing
  (checked with PostgreSQL in review of #133, 2026-12-05, `test_attribution_store.py`).
- Live serving sees the closing reading only after it arrives, up to one sampling interval after
  the step finishes; scored before then, a step would have null counter features where its
  training rows, read from whole journals, had values. **Decision (review, 2026-12-04):** while
  the run is open, the worker keeps a step pending until every counter metric read on the
  step's clock has a reading at or after the step's finish (`open_bracket_step_ids`). A clock
  without counter readings never waits. Once the run closes, a still-waiting step is stored
  with whatever brackets closed, so its counter inputs can be null. A waiting step is scored by
  the next attribution read (poll) or the pass that follows the run's close, which adds up to
  one sampling interval plus a poll interval to its attribution latency.
  **Changed in review of #133 (2026-12-05, Rohit's request):** the wait covers usable streams
  only and is bounded by the counter's own source. A stream dropped as ambiguous (two sources in
  one clock domain) is never waited for, since no reading can close its bracket. A step stops
  waiting for a counter once that counter's source (its resource and service) has a reading of
  any metric `CLOSING_READING_WAIT_INTERVALS` = 3 declared sampling intervals past the step's
  finish. Only that source counts: the agent reads a resource's counters and its other CPU
  metrics in one probe at one tick, so a round that is late, as rounds are under CPU
  contention, delays the counter and the readings that advance the limit together. Readings of
  other samplers (a model server, a GPU sampler) never end the wait, so the cutoff cannot fall
  early on contended `cpu_sandbox` steps and make their nulls follow the label. Three rounds of
  the same source without the counter mean that source still reports but has stopped this
  metric; three rather than one because a round's records can arrive in two delivery batches and
  a third-party sampler may read its metrics at different ticks. Without the bound, a sampler
  that stops one counter kept every later step pending until the run closed. A source that stops
  entirely, and every step of a run registered without a sampling interval, still waits until
  the run closes, as before. Steps stored after the bound have their counter inputs null even if
  the reading comes later, while the offline rows of the same journal would have them; that
  difference is accepted to keep the wait bounded. A read-only replay of the 4,736 recorded
  replay journals behind dataset v4 (2026-12-05, records taken in tick order) found that neither
  the earlier clock-wide limit nor this one would have ended a wait before the closing reading
  on any of the 35,958 labelled `step-features-v2` steps (0 in every class, `cpu_sandbox`
  included). The agent records each counter in the same probe and tick as its source's other
  readings, so on these journals the bound never fires; it matters for a sampler that stops one
  metric. Tick order does not model delivery delay between batches.
- A step whose own evidence fails validation (for example a counter gain too large for a finite
  rate) is isolated like any other invalid step: the worker leaves it pending and a release
  rejects only that step (`feature_row_missing`).
- On the recorded replay evidence in the store (756 journals, 8,568 steps, read-only check on
  2026-12-04), the v2 counter features are present on 3,547 of 3,780 model calls, 756 of 756
  retrievals, 2,044 of 3,276 tool steps (the rest never started, 504, or finished after the
  run's last sample, 728) and 14 of 756 root steps; no stall fraction exceeded 1; every
  v1 value was identical to `step-features-v1`'s.
- **Limitation: the bracket width is unbounded.** The bracket runs from the last reading at or
  before the start to the first at or after the finish, however far apart they are. A sampler
  gap (late or lost rounds) widens it, so the rate averages over time outside the step.
  `cpu_window_seconds` records the width, but no maximum is enforced and wide brackets are
  not refused.
- **Limitation: a reset that climbs back is not detected.** A reset is seen only as a decrease
  between two readings in the bracket. A counter that resets and climbs back above its previous
  reading before the next reading shows no decrease, so the step gets a wrong (too small) gain
  instead of null. This needs the counter to regain its whole earlier value between two
  readings; nothing checks for it.
- **`split-v5`'s test rows are not independent of this design** (review of #133,
  2026-12-05). `split-v5` keeps `split-v4`'s test tasks on the same 394-entry evidence store, and
  this design was made after the `cpu_sandbox` weakness was first seen on `split-v4`'s test rows.
  Renaming the split does not give a new test set. Results on `split-v5` are development
  evidence: the [evaluation contract](../evaluation-contract.md#test-split-uses) counts eight
  recorded evaluations of these test tasks (five on `split-v3`, one on `split-v4`, two on
  `split-v5`), declared in `pipelines/model/test-split-uses.toml` and carried in every evaluated
  report (`test_split_uses`). A promotion claim needs a test split frozen from newly measured
  runs.
- A change to the bracket rule, the metrics or the null rules needs `step-features-v3`.
