# AgentWatch step dataset — data card

Status: dataset v1, schema `steps-v1.3` (release `steps-v1.3+aafae73eb211`, 2026-11-07, D03),
with two label rule sets: `labels-v1.1` for CPU and coding run rows and `labels-v2` for agent
replay rows. It is split with `split-v3` under `eval-contract-v3` (accepted in #70, 2026-11-12); its `split-v2`
split under `eval-contract-v2` is kept and still rebuilds. The earlier
`steps-v1.2+5954f97ef8b2` release and its `split-v1` split are kept unchanged. Recorded runs and
replay experiments are curated into a versioned evidence store (`make add-evidence`); releases
are built from it (`make dataset`), gated (`make validate-dataset`), split
(`make split-dataset`), and versioned with DVC (`make version-dataset`). Column
definitions live in `pipelines/data/src/agentwatch_data/schema.py`; a test fails if this card
misses a column. `validate_rows()` enforces every column's type, nullability, allowed values,
and bounds, and a golden test runs a real recorded run through every stage against it.

`steps-v1.1` added `telemetry_coverage`, `telemetry_status`, `injection_method`,
`agent_model`, `run_passed`, `failed_checks`, and `schema_version` to `steps-v1`; `steps-v1.2`
adds `sampling_interval_seconds` and `measured_sampling_interval_seconds` and judges
`telemetry_coverage` against the declared interval. No existing column changed meaning or type.
`steps-v1.3` keeps every `steps-v1.2` column and adds agent replay rows (`kind = agent_replay`)
and their columns; see [Column roles](#column-roles). `steps-v1.4` (2026-12-04) keeps every
`steps-v1.3` column and appends four `step-features-v2` counter features
([ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)); its replay rows follow
`step-features-v2` instead of `step-features-v1`. Its first release is
[dataset v4](#dataset-v4-steps-v140281b301593d).
`step-features-v3` (2026-12-05, [ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md))
adds two model server stall features for model calls. `steps-v1.5` keeps every `steps-v1.4`
column and appends them; its replay rows follow `step-features-v3`, and every row recorded before
`agent-runner-v6` (or without the cgroup reader) has them null. Its first release,
`steps-v1.5+6e19097f890b`, is described in [model training](model-training.md) and the project
checklist; this card has no section for it yet.
`step-features-v5` (2026-12-06, [ADR 0025](adr/0025-step-features-v5-live-step-timings.md),
local and unmerged) adds 37 features from each step's own model-call, test-run and retrieval
timings and its run's GPU, host PSI and earlier-step context. `steps-v1.7` keeps every
`steps-v1.5` column and appends them; its replay rows follow `step-features-v5`, and the step
timings of every journal recorded before `agent-runner-v8` are **backfilled** from that
replay's `agent-evidence.json` (see [Step timing backfill](#step-timing-backfill-steps-v17)).
`steps-v1.6` is the schema of the unmerged `step-features-v4` change (ADR 0023) and is not part
of this lineage. The first `steps-v1.7` release, `steps-v1.7+66d9c40a59b0` (local, not
versioned), was built on 2026-12-06 from the same evidence as `steps-v1.5+6e19097f890b`: the
same 94,990 rows, with 1,537 rejections. It passed the TFDV gate and `steps-v1.7.pbtxt` was
frozen from it. `split-v9` splits it under `eval-contract-v9` (proposed). The release predates
`split-v10`'s test tasks, so by its rules `split-v10` (`eval-contract-v10`, proposed) would give
it `split-v9`'s train and validation rows and an empty test split; no `split-v10` split of it has
been made. The second `steps-v1.7` release, `steps-v1.7+53429e1e159d` (2026-12-06), adds the
five new test tasks' 200 recorded experiments to the same evidence (store of 1,134 entries):
111,256 rows, 2,048 rejections. It passed the TFDV gate. Its `split-v10+1412566426e7` keeps
`split-v9`'s train and validation rows exactly and tests on the new tasks' 16,266 rows. The
store and this release are versioned in DVC (`data/evidence.dvc`, `data/datasets.dvc`)
([evaluation](model-evaluation/2026-12-06-step-features-v5-split-v10/README.md)). `steps-v1.7` is
opt-in: the builder's current schema stays `steps-v1.5`, and a `steps-v1.7` release is built
with `make dataset DATASET_SCHEMA=steps-v1.7` (`build --schema-version steps-v1.7`).

## Summary

One row is one measured agent step: a model call, a tool execution, or a retrieval. Each row
carries the step's measured timing, its workload size, the resource readings taken during the
step, and experiment-derived labels naming the resource that caused excess waiting.

| Property | Value |
|---|---|
| Unit | One agent step |
| Format | Parquet, with a `manifest.json` per release |
| Targets | `label_resource` (classification), `label_excess_fraction` (regression) |
| Classes | `none`, `cpu_sandbox`, `inference`, `retrieval`; `mixed` is a `labels-v2` label value outside the four prediction classes |
| Split | `split-v10` (eval-contract-v10, proposed, local; [ADR 0026](adr/0026-split-v10-fresh-test-tasks.md)): `split-v9` with five test task groups no evaluation has scored (`fix-festival-days`, `fix-title-sort`, `fix-basket-default`, `fix-phone-digits`, `fix-timeout-units`, recorded 2026-12-06; `split-v10+1412566426e7` of `steps-v1.7+53429e1e159d`) and `split-v9`'s five test task groups retired: their rows go to no split and are counted in the split file; train and validation are `split-v9`'s on any release without the new tasks. `split-v9` (eval-contract-v9, proposed, local): `split-v7` splitting only `step-features-v5` rows (`steps-v1.7`). `split-v7` (eval-contract-v7): `split-v6` splitting only `step-features-v3` rows (`steps-v1.5` and later). `split-v6` (eval-contract-v6, kept): `split-v5` with two more test task groups, `fix-duration-hours` and `fix-page-offset`, which have no rows yet. `split-v5` (eval-contract-v5, kept; dataset v4's evaluated split) is `split-v4` splitting only `step-features-v2` rows (`steps-v1.4` and later). `split-v4` is `split-v3`'s rules with two test tasks (`fix-window-count`, `fix-config-precedence`): grouped by `task_group` so test shares no task with training, with whole experiments of training tasks in validation and only `step-features-v1` rows split (`split-v2`, `split-v3` and `split-v4` are kept; `steps-v1.2` keeps `split-v1`, 70/15/15 grouped by `task_id`) |
| Current coverage | Dataset v2: all four classes and `mixed` from agent replays of five tasks; `none` and `cpu_sandbox` from the CPU and coding experiments |

## Dataset v1 (`steps-v1.3+aafae73eb211`)

Current format 3 release: `steps-v1.3+aafae73eb211`, split `split-v3+932b2df410a7` (local until
the DVC pointer is updated) and the earlier `split-v2+febe942a2b59`. The release and the
`split-v2` split are publicly downloadable and independently reproduced
byte for byte on 2026-11-07 (see Review fixes below).

The immutable format 2 predecessor is `steps-v1.3+a1b96c4ff2c8`, with split
`split-v2+2efb6e737ba2`. Historical build provenance follows:

Built 2026-11-06 by D03 with the code at `4d03190` and versioned with DVC in `583b52e`
(`data/evidence.dvc`, `data/datasets.dvc`). The numbers below come from its manifest, build
report `data/datasets/builds/20261106T063357064753Z-e8ff44a7.json`, quality-gate attempt
`20261106T063456443931Z-e05881f1` and split file
`data/datasets/splits/steps-v1.3+a1b96c4ff2c8/split-v2+2efb6e737ba2.json`. The snapshot and its format 3 successor were uploaded on 2026-11-07. An independent clone
with an empty DVC cache downloaded both stores through `make pull-dataset` (public HTTPS,
2,012 files fetched) and reproduced the successor byte for byte; see Review fixes below.

### Replay evidence provenance

Benoy recorded the replay experiments on the GPU laptop (Ollama `qwen3:1.7b` on the GPU, the
A05 default protocol) and delivered them as two zips, each with `SHA256SUMS` files. All
checksums verified, and `labels-v2` reproduced the per-experiment label counts in his
`labels-summary.txt` exactly.

| Delivery | SHA-256 | Experiments |
|---|---|---|
| `d03-2026-11-04.zip` | `5ee876a3…b5e0` | 3 `fix-window-count`, 2 `fix-mean-empty`, plus his four A05 attempts on `fix-mean-empty` from 2026-10-25 (including the failed attempt 1) |
| `d03-2026-11-05.zip` | `9e82c41b…94b5` | 45: 30 `fix-window-count`, 15 `fix-mean-empty` |

The 45-experiment batch was declared before recording: its count, an interleaved order
(`fix-window-count, fix-window-count, fix-mean-empty`, 15 times) and a stop rule based on the
count, never on results (no early stop, no additions, no reruns). It ran in one pass at commit
`c6b4333` on 2026-11-05. Every experiment holds 14 replays: replay `00` is the warm-up,
discarded by the protocol and never labeled, then 5 baselines and `cpu`, `inference`,
`retrieval` and `mixed` contention, each followed by a clean control. Rows therefore come from
replays 1–13.

The console logs, `batch-index.csv`, `labels-summary.txt` and the batch script are delivery
records, not evidence; they are cited here and not copied into the repository. The owner
approved publishing the replay evidence unredacted (2026-11-05): it holds full model
conversations for the two synthetic tasks, injection logs and the laptop's resource
identifiers, and no credentials or user paths.

### Rows

The release has 5,953 rows from 648 runs and 4 tasks. The build read 54 experiment directories
(the build report's `experiments` field counts directories found, not experiments that produced
rows). 46 experiments contribute rows: 25 `fix-window-count` and 21 `fix-mean-empty`.

| Kind | `feature_version` | `label_version` | Rows |
|---|---|---|---|
| `agent_replay` | `step-features-v1` | `labels-v2+d803a9c6` | 5,603 (3,575 `fix-window-count-r1`, 2,028 `fix-mean-empty-r1`) |
| `cpu` | `steps-v1.2` | `labels-v1.1+2c495a72` | 175 |
| `coding` | `steps-v1.2` | `labels-v1.1+2c495a72` | 175 |

| `label_resource` | Replay rows | CPU and coding rows | Total |
|---|---|---|---|
| `none` | 4,604 | 300 | 4,904 |
| `cpu_sandbox` | 205 | 50 | 255 |
| `inference` | 326 | 0 | 326 |
| `retrieval` | 322 | 0 | 322 |
| `mixed` | 146 | 0 | 146 |

`label_resources` membership: `cpu_sandbox` 401, `inference` 472, `retrieval` 322 (a `mixed`
step counts for each confirmed resource). Bases over all rows: `baseline_reference` 2,405,
`clean_within_noise` 1,685, `clean_exceeded_noise` 89, `contention_exceeded_threshold` 776,
`contention_below_threshold` 567, `mixed_below_threshold` 158, `mixed_confirmed` 127,
`mixed_partial` 127, `mixed_joint_only` 19.

Three of the four A05 attempts (1, 3 and 4) ran a longer `fix-mean-empty` plan: 12 leaf steps,
of which 10 are labeled (130 rows each), against 7 (91 rows) for attempt 2 and every November
`fix-mean-empty` experiment. Every `fix-mean-empty` experiment sits in train, so the training
split mixes two plan shapes. `plan_sha256` differs for every experiment, so it does not identify
the shape; the set of `step_id` values in an experiment does.

**Rejected evidence (411, all at stage `replay_label`, listed in the build report).** Nothing
is dropped silently, and no experiment is removed from the store:

- 8 `fix-window-count` experiments failed the blocking `stable_baseline` check
  (`protocol_checks_failed`, 2 from the first delivery and 6 from the batch). They stay in the
  evidence store and contribute 0 rows.
- 403 step-replays are `baseline_reference_missing` (fewer than two usable baseline copies of
  the step): step `tool-2-rejected` in each of the 25 labelable `fix-window-count` experiments
  (13 replays each), and steps `model-call-1` and `tool-2-rejected` in A05 attempts 1, 3 and 4.

A05 attempt 1 ran against an older live API that refused some records (`rejected` lines in its
journals). Those records still feed the features, because the journal is the agent's own
measurement and a delivery refusal is not a measurement defect; the experiment's failed
`evidence_delivered` check stays in `failed_checks` on its 130 rows.

### Review fixes (2026-11-07)

The format 3 successor is `steps-v1.3+aafae73eb211`, split `split-v2+febe942a2b59`.
It preserves all 5,953 rows and the 411 recorded rejections. The earlier format 2 release
remains immutable and verifiable. Its successor adds deterministic `missing_by_kind` counts
for every column of `agent_replay`, `coding`, and `cpu`, including zero null counts, and keeps
`missing` as the global totals. The release format participates in the release hash, so adding
these required statistics produces a new release instead of rewriting existing evidence.
Invalid declared replay intervals (below 1 ns, negative, zero, non-finite, or overflowing when
converted to nanoseconds) reject every labeled step of the experiment as
`declared_interval_invalid`; absent intervals remain null.

Publication and reproduction commands (2026-11-07):

```sh
make dataset
make validate-dataset
make split-dataset
make version-dataset
make push-dataset
# In an independent clone, with an empty DVC cache:
make pull-dataset
make dataset DATASET_OUTPUT=reproduced
make validate-dataset DATASET_OUTPUT=reproduced
make split-dataset DATASET_OUTPUT=reproduced
make version-dataset
```

In checkout paths containing spaces, supply `AGENTWATCH_ROOT="$PWD"` to the make targets
(the existing root-path calculation otherwise loses path components). Versioning's nine tests
passed in the independent clone's space-free path. The clone's rebuild produced identical
`steps.parquet`, `manifest.json`, `schema.json`, and split JSON bytes. SHA-256 evidence:

| Object | SHA-256 |
|---|---|
| Parquet | `4565e5e87033233401fd90ac976e533ab20637cedb2bc28646ac031dc86c988c` |
| Manifest | `bd34ab8d770e8bc0f34a08a5ada52e146d888aa6db57c5994ff7baa18977cbf7` |
| Schema | `6acfdedbac3822d32d9438a5ea2cf8e8a44afe67a021e0a0fbb546afa2560f8e` |
| Split file | `f994e66576e59bab9b1b97e66e19e04f1e50da8cd82e0945be254f641d326abc` |
| Train rows | `492835334241a14744f9bb5d3094435e337e36fc8f2c67151565615331e2ead4` |
| Validation rows | `221679d559220e46c3e9dd92c4f38a6bd087703932d4054010632f194ff6de98` |
| Test rows | `f4feaf4e791330cbe9cb51052892c4413b6085a8e004736729bf7365c1c82135` |

Verification: Ruff passed; full PostgreSQL-17/Docker-backed suite 2,040 passed, no skips;
final affected data/model/contract suites 1,060 passed; validation 85, orchestration 95,
versioning 9 passed. Four additional regression cases added after the full-suite run are
included in the final affected-suite result. GitHub CI and fresh qualified approvals remain
required before merge.

### Missingness per feature version

Nulls are never zero. Counts of null values per `feature_version`, read from the release's rows
(the manifest's `missing` holds the totals over all rows, and the split file holds the counts per
split and `feature_version`):

| Feature | Replay rows (`step-features-v1`, 5,603) | Run rows (`steps-v1.2`, 350) |
|---|---|---|
| `queue_seconds`, `execution_seconds`, `duration_seconds`, `queue_fraction`, `telemetry_sample_count`, `cpu_pressure_available`, `cgroup_available` | 0 | 0 |
| `cpu_seconds` | 4,966 | 0 |
| `workload_iterations`, `worker_capacity` | 5,603 | 0 |
| `tests_per_step` | 5,603 | 175 |
| `cpu_pressure_max_avg10` | 5,176 | 32 |
| `cgroup_throttled_usec_delta` | 5,564 | 186 |
| `telemetry_coverage` | 5,509 | 143 |

Replay `telemetry_status`: `present` 427, `empty` 3,445, `no_overlap` 1,731 (of 5,603; all 350
run rows are `present`). The causes match the design's expectation:

- `step-features-v1` reads only the CPU PSI and cgroup throttling metrics, and only samples on
  the step's own resource. Model calls (2,847 rows) and retrievals (598) have no such samples,
  so they are `empty`.
- Tool steps last milliseconds, so 1,731 of the 2,158 tool rows fall between samples at the
  0.25 s interval (`no_overlap`); the other 427 are the only replay rows with a PSI reading,
  and 39 of them have a cgroup delta (two or more readable counter samples are needed).
- The agent records no process CPU time for model calls and retrievals; `cpu_seconds` is
  present on 637 tool rows only.
- Live registrations record no workload size, worker capacity or test count.

Replay rows therefore carry mostly timing features. Their values follow `step-features-v1`
(window `[started, finished)`, live StepEvents and ResourceSamples), not the `steps-v1.2`
definitions of the run rows; `feature_version` labels each row (see
[the step features](step-features.md)).

### Quality gate result

Passed: attempt `20261106T063456443931Z-e05881f1`, against the frozen
`pipelines/validation/schema/steps-v1.3.pbtxt` (SHA-256 `c291ce98…8f97`), 5,953 examples, no
anomalies. **Drift was not compared.** The gate only uses as a baseline a release that passed
against byte-identical frozen-schema bytes, and `steps-v1.2+5954f97ef8b2` was validated with
`steps.pbtxt`, so `baseline_release` is null and the empty drift list means "not compared",
not "no drift". The design promised drift against the v1.2 release; it is unavailable in v1
(decided during D03), and comparing across frozen schemas is follow-up work.

### Split, class balance and leakage

`split-v2+febe942a2b59`, under `eval-contract-v2` (identifier `9b55506c`) and the `split-v2`
assignment (identifier `6c009002`: test task group `fix-window-count`, held-out method
`worker_queue_blocker`). `fix-mean-empty` goes to train; `fix-window-count` and both CPU and
coding task groups go to test.

| Split | Rows | Runs | Task groups | `none` | `cpu_sandbox` | `inference` | `retrieval` | `mixed` |
|---|---|---|---|---|---|---|---|---|
| train | 2,028 | 273 | 1 | 1,681 | 78 | 100 | 116 | 53 |
| validation | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| test | 3,925 | 375 | 3 | 3,223 | 177 | 226 | 206 | 93 |

- **Class balance (test, against the contract minimums): met.** Per class `none` 3,223,
  `cpu_sandbox` 177, `inference` 226, `retrieval` 206 (minimum 30 each); `clean` steps 1,150
  (minimum 100); steps labeled `mixed` 93 (minimum 30). Rows under the `mixed` condition: 275.
- **Leakage: passed, but close to the bound.** Observed maximum single-feature training AUC
  0.974242 (`queue_seconds`, `retrieval`) against the contract bound 0.98. Next:
  `duration_seconds` 0.951247 and `execution_seconds` 0.949710 for `inference`,
  `queue_fraction` 0.907298 for `inference`. Timing features alone nearly separate these
  classes in training.
- **`split-v2` checks:** independence passed (no shared `task_group`, `run_id` or
  `plan_sha256`), held-out method met (`worker_queue_blocker` only in test), mixed in test met.
- **Design encoding (report only, 901 training replay rows labeled `none` from contended or
  clean-control replays):** highest AUC for separating contended from clean replays is
  `queue_fraction` 0.685579, then `execution_seconds` 0.636542 and `queue_seconds` 0.631671.
  Live telemetry legitimately sees injected load on steps that were not slowed, so this is not a
  gate.

**`split-v3+932b2df410a7`** (2026-11-11), under `eval-contract-v3` (identifier `1cab0cbe`) and
the `split-v3` assignment (identifier `dc2c4c92`; see
[Frozen split assignment (`split-v3`)](#frozen-split-assignment-split-v3)). It splits only the
5,603 `step-features-v1` rows; the 350 `steps-v1.2` CPU and coding rows (50 runs) are in no
split. Three of `fix-mean-empty`'s 21 experiments go to validation.

| Split | Rows | Runs | Task groups | `none` | `cpu_sandbox` | `inference` | `retrieval` | `mixed` |
|---|---|---|---|---|---|---|---|---|
| train | 1,755 | 234 | 1 | 1,447 | 70 | 86 | 104 | 48 |
| validation | 273 | 39 | 1 | 234 | 8 | 14 | 12 | 5 |
| test | 3,575 | 325 | 1 | 2,923 | 127 | 226 | 206 | 93 |

- **Class balance (test): met.** `clean` steps 1,100; steps labeled `mixed` 93; rows under the
  `mixed` condition 275.
- **Leakage: passed** on the 1,755 training steps against the 0.98 bound.
- **`split-v3` checks:** independence passed (train and validation share only the task
  group, never a run or a plan), mixed in test met, held-out methods `not_met`: neither
  `worker_queue_blocker` nor `prefill-flood-openai-chat-v1` has a `step-features-v1` row in
  this release. Held-out evaluation set: 0 rows.
- **Per-split `rows_sha256`:** train `ad849324…`, validation `d91703c1…`, test `5ba15081…`.
- **Reproduce:** `uv run --package agentwatch-data python -m agentwatch_data.splits --release
  data/datasets/steps-v1.3+aafae73eb211` (the live contract is the default). The split file is
  local until the DVC pointer is updated.

### Reproduction

Copying the evidence store and building, validating and splitting again into an empty store
reproduced the same release name, Parquet SHA-256
(`64ad6cad194892ef014cc3047b8fcd40ffb6b31e8c56e6de1741a157bc0f6ebc`), `rows_sha256`, gate
statistics hash, split id and per-split `rows_sha256`; the two split files are byte-identical.
Integrity (`python -m agentwatch_data.integrity`) rebuilt the new release from the stored
evidence with 0 problems before `dvc add`. The `steps-v1.2` split `split-v1+58e921fa846a`
still loads (train 175, validation 0, test 175) with the v1 contract file and `steps.pbtxt`.

### What v1 cannot support

- **Under `split-v2`: no validation split and one training task.** The frozen assignment leaves
  `validation` empty and puts one task group (`fix-mean-empty`, 2,028 rows) in train.
  Calibration, abstention tuning, early stopping and every validation-dependent gate are
  `inconclusive`, and train holds no CPU or coding rows. `split-v3` gives validation 273 steps
  from three `fix-mean-empty` experiments; training still has one task.
- **Under `split-v2`: mixed feature definitions stop evaluation.** `mixed` steps are scored by
  `mixed-scoring-v1` (Rohit's M02 rule for item 2 of the `eval-contract-v2` proposal; see
  [the rule baseline](rule-baseline.md)), but this split's test rows use two feature definitions
  (`steps-v1.2` for CPU and coding rows, `step-features-v1` for replay rows), and evaluation
  refuses a combined population. `make rule-baseline` exits 2 with no report, and
  `make train-candidates` records a `failed` attempt and exits 1, with no model.
  `split-v3` splits only `step-features-v1` rows, so evaluation runs; the CPU and coding rows
  are then not evaluated.
- **Under `split-v3`: validation is small and clustered.** 273 steps from three experiments of
  the training task, 234 of them `none`, all of one plan shape and recorded in the same session
  as training experiments. Calibration fitted on it is weak evidence; see
  [ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md).
- **No GPU, inference-server or retrieval readings.** `step-features-v1` reads CPU PSI and
  cgroup metrics only; inference and retrieval contention is visible only through timings.
  Reading other metrics is a new feature version.
- **Drift against v1.2 is unavailable** (see Quality gate).
- **Two agent tasks on one host.** All replays come from one GPU laptop and one model; the test
  task differs from the training task, so held-out results will have wide uncertainty.

## Dataset v2 (`steps-v1.3+ad7d56dd4344`)

Built 2026-12-04 from the evidence store alone, after `make add-evidence` added the 270
experiments of `replay-batch-20261115` (144) and `replay-batch-20261117` (126) to the 104
committed experiments (270 added, none refused). Benoy recorded both batches on the GPU laptop
(Ollama `qwen3:1.7b`, protocol `agent-replay-experiment-v1`) on three new tasks:
`fix-config-precedence`, `fix-fahrenheit-offset` and `fix-slug-case`. Each batch's declaration
(targets, grid, order and a count-only stop rule) was written before recording. The batches
were validated on 2026-11-16 and 2026-11-18 against scratch copies of the store, and that
validation built the same release name, so this build reproduces it.

- **Rows:** 34,514, with 437 rejections. 411 are dataset v1's. 26 are whole experiments that
  failed the blocking `stable_baseline` check (9 from the first batch, 17 from the second); they
  stay in the store and add no rows.
- **Quality gate:** passed (`validations/steps-v1.3+ad7d56dd4344/20261204T185454865331Z-c4bbc025`,
  schema `steps-v1.3.pbtxt`).
- **Build report:** `builds/20261204T185100101881Z-e826c5a4.json`.

`split-v4+5d63eb1143b5` under `eval-contract-v4`:

| Split | Rows | Runs | Task groups | `none` | `cpu_sandbox` | `inference` | `retrieval` | `mixed` |
|---|---|---|---|---|---|---|---|---|
| train | 19,045 | 1,963 | 3 | 15,365 | 547 | 917 | 1,623 | 593 |
| validation | 4,173 | 429 | 3 | 3,388 | 117 | 207 | 339 | 122 |
| test | 10,946 | 1,378 | 2 | 8,930 | 310 | 524 | 865 | 317 |

- Train: `fix-mean-empty`, `fix-fahrenheit-offset` and `fix-slug-case`. Validation: 33 whole
  experiments of those tasks. Test: `fix-window-count` and `fix-config-precedence`.
- **Class balance: met.** `clean` test steps 3,368; steps labeled `mixed` 317; rows under the
  `mixed` condition 842.
- **Leakage: passed, close to the bound.** Highest single-feature training AUC 0.976469
  (`queue_seconds`, `retrieval`) against 0.98, then `duration_seconds` 0.974206 and
  `execution_seconds` 0.973648 for `inference`.
- **Independence: passed.** Mixed in test: met.
- **Held-out methods: `not_met`.** No `step-features-v1` row of `prefill-flood-openai-chat-v1` or
  `worker_queue_blocker` exists yet. The 350 `steps-v1.2` rows are left out; the held-out
  evaluation set is empty.
- Per-split `rows_sha256`: train `436236cc…`, validation `02cc8d8c…`, test `e3692ce1…`.

Limitations: every replay is from one laptop and one model; the test tasks' plan shapes differ
(`fix-config-precedence` runs 8 steps, the others 11); timing features still nearly separate
`inference` and `retrieval` in training.

## Dataset v3 (`steps-v1.3+9e9fc3e93ff8`)

Built 2026-12-04: dataset v2's store plus the 20 experiments of `prefill-batch-20261204`, the
first `step-features-v1` rows of a held-out injection method. Benoy recorded them on the GPU laptop
against vLLM (`Qwen/Qwen3-1.7B@70d244cc86cc`, `max-num-seqs` 2, GPU memory 0.6) with
`--inference-method prefill-flood` (`prefill-flood-openai-chat-v1`), conditions `inference` and
`mixed` (cpu + prefill flood), on `fix-median-even` only. The batch was declared before recording,
with a count-only stop rule. Its declaration, three set-aside attempts (none recorded a batch
experiment), host check and results are kept with the batch. `fix-median-even` was chosen because
it passed 15 of 15 vLLM runs in the O06 pilot, while the declared test tasks rarely pass on vLLM
(`fix-window-count` 0 of 82, `fix-config-precedence` 9 of 82).

- **Rows:** 36,308, with 623 rejections (dataset v2's 437, plus 139
  `mixed_solo_evidence_missing` and 47 `output_differs_from_source` from the batch). The batch
  ran `mixed` without a solo `cpu` condition, so `labels-v2` can confirm no mixed step from it.
- **Quality gate:** passed (`20261204T202736801342Z-1a90b614`). Build report
  `20261204T202348308825Z-5fcd44d6.json`. Integrity: verified, with the release rebuilt from
  evidence.
- **`split-v4+4191d0481638`:** train and validation are unchanged from dataset v2 (19,045 and
  4,173 rows). Test has 12,740 rows from 1,558 runs in three task groups (`fix-window-count`,
  `fix-config-precedence`, `fix-median-even`): `none` 10,640, `cpu_sandbox` 310, `inference` 608,
  `retrieval` 865, `mixed` 317. Class balance met, leakage passed (0.976469), independence passed,
  mixed in test met.
- **Held-out method rows:** 84 `inference` and 117 `none` rows of `prefill-flood-openai-chat-v1`
  alone, all on `fix-median-even`, only in test. The split's held-out check still reports
  `not_met`, because it asks for every listed method and `worker_queue_blocker` has no rows
  (see [ADR 0019](adr/0019-split-v4-second-test-task.md)).
- **Limitation:** every held-out-method row is from one task on vLLM, while every training replay
  is from Ollama, so a held-out result cannot separate the injection method from the model server
  or the task.

## Dataset v4 (`steps-v1.4+0281b301593d`)

Built 2026-12-04 from the same 394-entry evidence store as dataset v3, with the replay rows
computed as `step-features-v2` (build report `20261204T222912499828Z-ea896395.json`): 36,308 rows
and 623 rejections, as for v3. `steps-v1.4.pbtxt` was re-frozen from it and the quality gate
passed (`20261204T223209505148Z-dd24c209`). Versioned in `data/datasets.dvc` (`55855a46…`).

- **`split-v5+c98bdd1fd1b1`:** train 19,045, validation 4,173, test 12,740 rows, in the same
  task groups as `split-v4` on dataset v3. Leakage, class balance and independence passed; the
  split's held-out check is `not_met` because no test row holds `worker_queue_blocker` (the
  contract's one held-out method is met by the prefill-flood rows).
- **Its test rows are not independent held-out evidence.** They are `split-v4`'s test tasks on
  the same evidence, and the `step-features-v2` design followed the `cpu_sandbox` weakness first
  seen on `split-v4`'s test rows. Results on them are development evidence; see
  [test-split uses](evaluation-contract.md#test-split-uses).
- **Counter features present** (any of the four; they are present or absent together on this
  release), read from the release on 2026-12-05: 30,581 of 36,308 rows (84.2%). By step type:
  model calls 90.9%, retrievals 100%, tool steps 74.0%. By label: `none` 83.4%, `cpu_sandbox`
  70.2% (719 of 1,024), `inference` 91.3%, `retrieval` 90.9%, `mixed` 91.4%.
- **The original gap is only partly closed.** `step-features-v2` was added because the
  `step-features-v1` CPU features were missing on 80% to 99.6% of training rows, which left
  `cpu_sandbox` weakly attributed. The counter features are present far more often, but least
  often on `cpu_sandbox` rows (70.2% against 84.2% overall), the class they were meant to help,
  and on tool steps. On the replay journals (ADR 0020's read-only check of 756 journals), 504
  tool steps never started and 728 finished after the run's last sample, so no reading closes
  their bracket. The calibration report counts missing inputs per class
  (`missing_features.by_class`), so this gap is visible in every evaluation.

## Held-out A06 evidence (in no release)

The A06 natural-overload sweeps of 2026-11-11 ([capacity record](capacity-record.md)) are
held-out test evidence and must never be used for training, calibration, threshold selection
or tuning. `split-v3` (`dc2c4c92`, 2026-11-11) holds all of it out, as listed below; it is still
in no release, because no builder ingests sweep output yet. This covers:

- **Natural-overload replays**, under sweep protocol `natural-overload-sweep-v1`. They carry no
  injection method, so `split-v3` matches them by sweep protocol: a row whose `protocol_sha256`
  is one of the three listed (cfg-default `22e26dc7…`, cfg-hardware `1608deee…`, preflight dry
  run `a16b2a14…`) is held out of train, validation and test as a separate evaluation set, and a
  `natural-overload-sweep-v1` row with an unlisted hash is refused. The builder that ingests
  them (A06 PR 3) must write `protocol_version` and `protocol_sha256` on every row. Scoring the
  set needs a natural-overload label rule, since `labels-v2` would label every step `none`.
- **Injected runs** using `prefill-flood-openai-chat-v1` ([ADR 0011](adr/0011-prefill-flood-held-out-injection-method.md)).
  `split-v3` lists this method in `held_out_injection_methods`.
- **`fix-median-even` task runs, including ordinary non-sweep replays.** `fix-median-even` r1 is
  a new task and is to stay out of training (Benoy's decision, 2026-11-11). `split-v2` does not
  name it, so it would place the task by its `split-v1` hash position, 0.622, which falls in
  **train**. `split-v3` puts `fix-median-even` in `test_task_groups`. A release split under
  `split-v2` must still hold no `fix-median-even` rows; the `split-v2` code does not enforce it.

Today's code keeps the sweep's own evidence out of every release: sweep output has no
`experiment.json` or `results.json`, and the API source accepts only `coding` and `cpu` runs, so
`make add-evidence` and `make dataset` cannot take it in (Akshay, review of PR #65).

**What the A06 label validation validates.** The sweep checks the noise rule alone (duration
over the N = 1 baseline by more than max(0.01 s, 3σ), the `[noise]` values of this card's
`labels-v2`) against vLLM's measured queue time. A `validated` verdict supports that noise
threshold as a proxy for inference wait. It is not a validation of `labels-v2` under natural
overload: `labels-v2` labels a resource only under an injected condition, so every
natural-overload step would be `none`. A test pins the sweep's thresholds to `labels-v2.toml`.

**Where it is.** The evidence is versioned with DVC in `data/held-out/a06-20261111/` (pointer
`data/held-out/a06-20261111.dvc`; 1,917 files, 950 MB, with a `README.txt` and `SHA256SUMS`).
It is a separate store from `data/evidence/` and `data/datasets/`, so it stays out of releases:
- **Not built.** `make dataset` reads `data/evidence/` by default, and this folder has no
  directory the extractor treats as a run (`cpu`, `coding` or `llm` names).
- **Not checked by the store gate.** `make version-dataset` snapshots only the two stores, and
  its append-only check covers only them.
- **Not pulled by default.** `make pull-dataset` downloads only the two stores. To download it:
  `make pull-dataset TARGET=data/held-out/a06-20261111`.

The [capacity record](capacity-record.md#reproduce) shows how to re-analyse it and regenerate
its tables. Rohit decided the `split-v3` assignment with Benoy on 2026-11-11
([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md)).

**Held-out scores (2026-11-12, A06 PR 3).** `score-held-out` scored `rules-v1` and the frozen
M03 classifier with its M04 calibration (`training-v1+a34ea0be`, `calibration-v1+08119e78`, on
`split-v3+932b2df410a7`) on the frozen sweeps' `sweep-truth-v2+c211f3e8` truths; the result is
the capacity record's [attribution baseline](capacity-record.md#attribution-baseline) (attempt
`20261113T011157Z-f2e0c7`, 1,740 model calls scored, with the same scores and predictions as
attempt `20261112T222540Z-d3316f`, which lacked the later checks). It supersedes attempt
`20261112T025531Z-220363` (run 2026-11-12 02:55 UTC), which used the agent's former per-step
truth command (`sweep-truth-v1`), a classifier retrained on `split-v2` and every step type. The truths and
scores stay local in `.data/a06-scoring/`: `sweep-truth-v2/` for this attempt's steps and truths,
`scores/` for every attempt, `superseded/` for the earliest attempt's truths, and `truth/` and
`steps/` for a later `sweep-truth-v1+3b75882f` labelling from the #74 work. The superseded
attempt's own truth files are no longer on disk; its `report.json` `inputs.truth` identifies them
by hash, and that attempt's code (`29df6fc`) can regenerate them. All of it is in no dataset
release and outside `data/held-out/`. The classifier was trained
and calibrated on dataset v1's train and validation splits only; no A06 row was used for
training, calibration, threshold selection or tuning. `make add-evidence` refuses the truth and
score folders (`pipelines/model/tests/test_score_held_out.py`), and `make dataset` reads only its configured
sources (the evidence store and the API), so neither can take them in. Versioning the scores is
out of scope.

## Sweep truth rule `sweep-truth-v2` (held-out A06 sweeps only)

`sweep-truth-v2` labels the steps of the frozen A06 natural-overload sweeps so that held-out
scoring has truths to compare against. It is a versioned rule in `pipelines/data`
(`sweep-truth-v2.toml`, `sweep_truth.py`), run as `make sweep-truth STEPS=<dir>` on the output of
`make agent-capacity-sweep-steps SWEEP=<folder>`. The agent service records the steps and decides
nothing; this rule decides every truth and reason. Reviewer: Akshay.

**History.** On #70 (2026-11-12) Rohit and Akshay agreed to take the scoring branch's rule on
(named `sweep-truth-v1` there) and review it in its own pull request, with two exclusions: tool
steps are unscored rather than `none`, and the root `agent-run` step is excluded. `sweep-truth-v2`
is that rule after Akshay's review of #74, which added the changes under "What v2 changed".
Acceptance is the approvals of #74 on its final version, as was done for `eval-contract-v3`.

**Provenance.** The values and the model-call definitions come from the scoring branch's truths,
which had already produced descriptive, no-gate results on these two sweeps (attempt
`20261112T025531Z-220363`). Nothing was changed in response to those results. The only changes
since are Akshay's two exclusions (#70) and, in v2, unfinished clean-batch calls being null. None
of them depends on results. Editing a TOML comment does not change the fingerprint.

**What v2 changed (Akshay's review of #74, 2026-11-12).**
- A model call in a clean batch that did not finish gets `protocol_clean` null `not_completed`
  instead of `none`: a call whose state is not `completed`, or that has no duration, was not
  measured, so it cannot be called clean.
- The recorder writes `recorder_sha256`, the fingerprint of its own code, into `steps.json`, and
  `truth.json` carries it.
- The three hashes below are pinned for both frozen sweeps.
- The wording of provenance, acceptance and the queue threshold above and below.

In both frozen sweeps every model call completed: 825 in cfg-default and 915 in cfg-hardware,
including the 45 and 30 in clean batches. So no truth on these sweeps changes between v1 and v2.

| Step | `queue` | `slower` | `protocol_clean` |
|---|---|---|---|
| model call | `inference` when vLLM's measured queue time exceeds the threshold, else `none` | `inference` when duration minus the N = 1 baseline mean exceeds the threshold, else `none`; null `not_applicable` on ramp N = 1 | `none` for a completed call with a duration in a ramp or control batch at N = 1; null `not_completed` for an unfinished call there; else null `not_applicable` |
| root step (no parent) | null `root_step` | null `root_step` | null `root_step` |
| any other step type | null `no_queue_reference` | null `no_queue_reference` | null `no_queue_reference` |

The baseline of a step is the mean and sample standard deviation (`statistics.stdev`) of its
runner-tick duration over the completed steps with the same (replay plan, step id) in the ramp
N = 1 batches the analysis keeps, with at least 3 values; the recorder computes it. The threshold
is max(0.01 s, 3 x baseline stdev), the `[noise]` values of `labels-v2`; the floor alone applies
only to a null stdev, which a baseline of at least 3 runs never has and only hand-made input can
carry. A model call that cannot be judged gets a null truth with a reason, in this order:
`not_completed`, `malformed`, `no_baseline` (no baseline, or fewer than 3 baseline runs), then,
for `queue` only, `span_not_measured`. `malformed` is a defensive branch: the input check refuses
a negative or non-finite duration for the whole sweep, so it cannot reach the rule on validated
input. The input check also refuses the sweep when a step's queue and execution seconds don't add
up to its duration within 1e-6 s (the live contracts' timing-breakdown tolerance), and when
`steps.json`'s `steps_sha256` isn't the hash of the `steps.jsonl` beside it.

Precedence: on ramp N = 1, `slower` is `not_applicable` even when the step is `not_completed` or
has `no_baseline`, while `queue` keeps the specific reason; and `protocol_clean` in a clean batch
is `none` only when the call is `completed` with a duration, null `not_completed` otherwise.

**Why `queue` uses this threshold.** `queue` compares vLLM's measured queue seconds with a
threshold built from the step's own duration spread at N = 1. A wait inside the step's
run-to-run jitter cannot be told apart from noise, so it is not counted as `inference`. The same
values are what `label_validation` in the capacity record uses.

**Exclusions and why.** Tool, retrieval and other steps have no vLLM queue reference, so their
queue wait cannot be judged: they are null `no_queue_reference`, not `none`. The root `agent-run`
step spans the whole run and is not a unit of work: null `root_step`. Neither gets
`protocol_clean = none`. These two exclusions are the only difference from the scoring branch's
earlier truths on the frozen sweeps, and every model-call truth is unchanged there (pinned by
`tests/contract/test_sweep_truth_frozen.py`). In general the only other difference is that a
malformed duration refuses the sweep instead of labelling one step `malformed`.

**Label version:** `sweep-truth-v2+c211f3e8` (the fingerprint covers the rule values and the
truth and input-validation code; comments and formatting in the TOML do not change it, but any
edit to `sweep_truth.py` or `sweep_steps_input.py`, comments included, does). The baseline
statistics are computed by the recorder, outside that fingerprint, so a truth set is identified by
`label_version` together with `steps_sha256`, `steps_summary_sha256` and `truth_sha256`, all
recorded in `truth.json`. `score-held-out` (A06 PR 3) fails the attempt (recorded and tracked,
with no predictions) on any other label version, on a `truth_sha256` that is not the hash of the
`truth.jsonl` beside it, and on malformed `steps_sha256`, `steps_summary_sha256` or
`recorder_sha256`, and records the first three of them, with the label version, for each sweep.
`steps.json` also carries `recorder_sha256`, the fingerprint of the recorder's own source and the
code behind its baselines: `sweep_steps.py`, `sweep_labels.py`, `experiment.py`,
`sweep_analysis.py` and `sweep_protocol.py`. Any edit to those five modules, comments included,
moves it, and with it `steps_summary_sha256`. `truth.json` also records the validated rule
values (`rule`), so a rule loaded with `--rules` can be reconstructed from its output, and
`truth_sha256`, the hash of the `truth.jsonl` it was written with. Counts from the real run of
2026-11-12, model calls by class, with the null reasons below. The three hashes, pinned in the
contract test:

| | cfg-default (`2d75ea`) | cfg-hardware (`b4ad4a`) |
|---|---|---|
| `steps_sha256` (`steps.jsonl`) | `7598a42e00fc0a3cf46dcc945646bf723339e280b0f008a0005c527796e81162` | `0ebe5446d0ef9a571d211dff32174ff8dece618dd1e302926bbf495c2d496bfe` |
| `steps_summary_sha256` (`steps.json`) | `8f49eb141ff4867f974e6411cac3835072e414a05771a7f65b58811665384560` | `9c797b5920975716fccb2493dae36eeb32295c2b1e91fbfba25b04328c33349c` |
| `truth_sha256` (`truth.jsonl`) | `92da54bca1be5b897e32ec72e6dc1f34dad1bb6695fd8a643b84bf3d19d0debe` | `069a8303ac376c58a821b453ade440347fee94d591ce92a5f22f06a838b71308` |

Counts:

| | cfg-default (`2d75ea`) | cfg-hardware (`b4ad4a`) |
|---|---|---|
| steps / model calls | 1,896 / 825 | 2,104 / 915 |
| `queue` inference / none | 686 / 139 | 8 / 907 |
| `slower` inference / none | 715 / 80 | 663 / 222 |
| `slower` null `not_applicable` | 30 | 30 |
| `protocol_clean` none / null `not_applicable` | 45 / 780 | 30 / 885 |
| `root_step` (each truth) | 165 | 183 |
| `no_queue_reference` (each truth) | 906 | 1,006 |

The frozen-sweep contract test (`tests/contract/test_sweep_truth_frozen.py`) pins these counts
and hashes and skips when the DVC data is not pulled. The preflight dry-run sweep
(`data/held-out/a06-20261111/preflight-dry-run/`, the third held-out protocol hash) is held out
but has no truths: the recorder accepts only the two protocol sweeps. This rule never feeds
`make dataset` or a release: its output stays in `.data/a06-scoring/`, and the sweeps remain
held-out evidence (see above). This document reports no model results.

## Sources

Every row records its origin in `source`.

| `source` | Meaning | Allowed in the final test split |
|---|---|---|
| `measured` | Real runs from AgentWatch experiments | Yes |
| `simulated` | Generated rows calibrated to measured and public agent traces | No |
| `rcaeval` | External RCAEval fault cases, evaluated as a separate track | No |

### Extraction guarantees

Measured runs come from the ingestion API (`GET /v1/runs` and each run's `samples.jsonl`) or
from local run directories named `cpu`, `coding`, or `llm`, or starting with `cpu-`,
`coding-`, or `llm-`, anywhere under a data directory.
`pipelines/data/src/agentwatch_data/extract.py` enforces:

- Every run, sample, and API history row is validated **strictly** against the ingestion
  contracts. Values of the wrong JSON type are rejected rather than coerced: `true` is not a
  number, `"10"` is not an integer, and neither an integer nor a numeric string such as
  `"1791200000"` is a timestamp (`created_at` must be an RFC 3339 date and time with an
  offset). A run that fails is recorded as a rejection with its reason; the other runs still
  extract. That includes a number too large for the contract to convert (a nanosecond
  timestamp that overflows seconds).
- JSON is parsed strictly: an object that repeats a key is rejected rather than silently
  keeping the last value, and JSON nested more than 64 levels deep (recorded evidence nests 4)
  rejects its run instead of aborting the extraction. The limit is explicit so the result is
  the same on every supported Python version.
- Directories and evidence files must be real, not symbolic links: a linked directory (a run,
  or a folder of runs) or a linked `results.json` or `samples.jsonl` is rejected with a reason,
  never skipped or read from outside the data directory. A directory that cannot be read is
  rejected too; an unreadable data directory fails the source.
- The evidence must match its declared kind: a `coding` run declares `tests_per_step`, and a
  `cpu` run does not. A run in an `llm-*` directory must carry the agent evidence
  (`result["agent"]`); without it the LLM loop did not finish.
- Experiment check names must be lowercase identifiers (`[a-z][a-z0-9_]*`), so `failed_checks`
  stays unambiguous.
- The API URL must be `http://` or `https://` with a host. Network failures are retried with
  bounded exponential backoff for timeouts, connection errors, and HTTP 429, 500, 502, 503, and
  504. Each response must arrive within one overall deadline (the request timeout bounds the
  whole body, not each read) and within 64 MiB. If a source still cannot be read, or returns a
  malformed response, extraction stops with an error instead of producing a partial dataset.
- History pages must keep the API's contract: no more runs than the requested limit, and a
  `next_cursor` only after a full page, strictly smaller than the last. A page without
  `next_cursor` counts as malformed, never as the last page.
- A run found more than once, locally or through the API, is kept once. Copies whose
  normalized evidence disagrees are all rejected, including copies already set aside as
  duplicates, and that run ID stays rejected when the extraction is later combined with other
  sources. Which identical copy is kept never depends on source order: an API copy, then the
  earliest saved time, then the most telemetry (`present`, `empty`, `missing`), then the
  smallest raw-evidence hash.
- Each run records whether it carried resource samples: `present`, `empty`, or `missing`
  (no samples file). The API cannot distinguish an absent file from an empty one.
- Identical samples at the same timestamp are collapsed; disagreeing samples reject the run.

Flattening and labeling also reject untrustworthy runs one at a time, with a reason, while the
other runs continue (`flatten_runs` and `label_rows` return rows and rejections), and so does
schema validation, which checks each run's rows on its own. Only invalid label rules, an
unreadable source, no usable rows, or a defect in the builder itself stop a build, so one bad
run can never block every later build.

### Evidence store

Releases are built from `data/evidence/`, a curated store of recorded runs, rather than from
scratch output. `.data/` remains where demos and diagnostics write; a run becomes dataset
evidence only when it is added deliberately:

```sh
make add-evidence RUN=.data/coding-demo       # one or more recorded run directories
```

`python -m agentwatch_data.evidence` (`pipelines/data/src/agentwatch_data/evidence.py`)
validates each run with the same rules as extraction (`read_run`) and copies its
`results.json` and `samples.jsonl` byte for byte into `data/evidence/<kind prefix>-<run_id>/`.
An entry is never changed: adding the same evidence again does nothing (even if the JSON was
reformatted), and different evidence under a stored run ID, or the same run ID under another
kind, is refused. A missing samples file and an empty one are different evidence. Re-running a
demo, which overwrites its output directory, therefore cannot change versioned evidence. Copies
are staged under a hidden `.adding-*` name and renamed into place.

`make add-evidence` also accepts agent replay experiment directories (a directory holding an
`experiment.json`). Before copying, the experiment is read with `replay_evidence.read_experiment`
and every journal line is read strictly; an unreadable experiment is refused with its reason. A
readable experiment that failed its protocol checks **is** added, because labeling rejects it
with a recorded reason and the failure is evidence. Its entry is named from its own content,
not its delivery folder: `replay-<task_id>-<started_at as %Y%m%dT%H%M%SZ>-<first 6 hex of the
SHA-256 of experiment.json>`, so the same experiment delivered under two folder names is one
entry. The entry holds exactly `experiment.json`, `source/` and `replays/<NN>/` (each
`agent-evidence.json` and `live-journal.jsonl`) and `injections/<NN>.json`, byte for byte; any
other file is refused and hidden files are never copied. The same immutability rules as run
entries apply.

## Releases

Build a release with `make dataset`, which reads the evidence store; set `DATASET_SOURCES` to
combine sources, for example
`make dataset DATASET_SOURCES="local:data/evidence api:http://127.0.0.1:8090"`. Only a release
built from the evidence store alone can be rebuilt from its versioned evidence. The command runs
`python -m agentwatch_data.build` (`pipelines/data/src/agentwatch_data/build.py`), prints the
release directory, and exits 1 with a reason when the build fails.

A release is an immutable directory under `data/datasets/` named by its `dataset_version`.
Every successful build, whether it creates a release or reuses one, also writes its own report
under `data/datasets/builds/`:

| File | Contents |
|---|---|
| `<version>/steps.parquet` | Every row, every schema column, with Arrow types and nullability taken from `schema.py`; rows ordered by run, then condition, then baseline repeat |
| `<version>/schema.json` | The column contract (names, types, roles, nullability, allowed values, bounds), for tools that cannot import `schema.py` |
| `<version>/manifest.json` | Content only: release format (currently 3); dataset, schema, label, and builder versions; row, run, and task counts; label, basis, condition, and telemetry-status counts; from `steps-v1.3`, counts per `label_version` (`label_versions`), `feature_version`, `kind` and `label_resources` member, and the null count of every column (`missing`), and in format 3, per-kind/per-column null counts (`missing_by_kind[kind][column]`, including zeros); from `steps-v1.7`, `step_timings`, which labels the step timings' source and their backfill from `agent-evidence.json` ([Step timing backfill](#step-timing-backfill-steps-v17)); SHA-256 of the canonical rows, the Parquet file, and `schema.json`. With the same code and locked dependencies, rebuilding the same evidence reproduces it byte for byte |
| `builds/<build id>.json` | That build's events: build time, the release it created or reused (`reused_release`), per-source run and rejection counts, duplicate copies, the number of replay experiment directories read (`experiments`, including those that produced no rows), and every rejection with its stage and reason |

The command prints the release and report paths. Because rejections live in each build's
report, a rebuild whose accepted rows are unchanged still records evidence rejected that time.

**Replay rows** (`pipelines/data/src/agentwatch_data/replay_rows.py`). For each stored
experiment the build labels it with `labels-v2` (see [Replay labels](#replay-labels-labels-v2)),
then joins every labeled step, on `(run_id, step_id)`, to the `step-features-v2` row (from
`steps-v1.4`; `step-features-v1` in `steps-v1.3` releases) computed
from that replay's own `live-journal.jsonl`, with the declared sampling interval from the same
replay's `agent-evidence.json` (coverage stays null when it is missing). The join rejects a step
with no terminal feature row (`feature_row_missing`) and a step whose feature timings differ
from the `experiment.json` timings the label used by more than 1e-6 s
(`feature_timing_mismatch`): the label and the features would describe different windows. An
unreadable journal or evidence file (`feature_evidence_unreadable`) or an invalid declared
interval (`declared_interval_invalid`) in any labeled replay rejects every labeled step of the
experiment, naming the replay. Journal lines that record delivery outcomes (`rejected`,
`remote_closure`) are validated but add no records; records the live API refused still feed
the features, since the journal is the agent's measurement. Replay rows are `measured`, and a
reading the journal lacks stays null; the CPU/coding feature window is never reused for them.

A release is **published** only when a committed build report names it, and consumers should
select releases with `published_releases()` in `build.py`. They are ordered by their latest
report, so the newest is the release the last successful build created or reused, and
`make dataset` followed by `make validate-dataset` checks what was just built. A report
publishes nothing unless it names a real release directory (not a link) whose manifest
carries that version. Builds never delete releases, so
concurrent builds cannot remove each other's datasets. The report is staged before the release
directory appears, so most write failures leave nothing behind; if committing the report still
fails, the build fails and may leave an unpublished release directory, which the next
successful build verifies and publishes.

- `dataset_version` is `<schema version>+<first 12 hex digits of a SHA-256 over the rows' digest,
  the column contract, and the release format>`, so the same evidence, rules, and code always
  produce the same version, whatever the order of the sources and whatever time zone the API
  reports saved times in (they are hashed in UTC, as Parquet stores them). A changed run, rule, label fingerprint, contract, or release format
  produces a new one.
- Releases are never rewritten, so a release in an older format is never upgraded in place. A
  format 1 release (from before `schema.json` existed) stays as it was, and the next build
  publishes a new format 3 release of the same rows beside it, which becomes the newest
  published release. If the old release was never versioned and the current pipeline cannot
  rebuild it, `make retire-release` removes it before the store is versioned (see Versioning).
- Building a version that already exists verifies its format and the hashes of its rows,
  Parquet file, and contract instead of rewriting it; a mismatch fails the build.
- A build writes everything into a staging directory, fsyncs it, and renames it into place only
  when it is complete, so a failed or crashed build never leaves a partial release, and never
  publishes one.
- The build fails, writing nothing, when a source cannot be read, the label rules are invalid,
  no usable rows remain, or the builder itself produces an invalid release. Individual
  untrustworthy runs, including runs whose rows break the schema (`stage: "schema"`), are
  rejected and listed in that build's report instead.
- Host paths never appear in a manifest or report: local sources are labeled by directory name, such as
  `<local:coding-demo>`, and the home directory by `~` (skipped when there is no home, or it
  is `/`, as in some containers).
- Staging directories and staged reports left by a killed build are hidden and harmless, but
  are not yet cleaned up automatically; that sweep is part of the planned hardening pass.

## Quality gate

`make validate-dataset` checks the newest published release with TensorFlow Data Validation
(`pipelines/validation`, a separate project with its own environment because TFDV brings
TensorFlow; it supports CPython 3.13 on Linux x86_64 and macOS arm64). It exits 1 when the gate
fails, so Airflow and scripts can stop on it.

- Every release ships its column contract as `schema.json` (hashed in the manifest). The gate
  verifies the Parquet and contract hashes before reading anything, then refuses the release if
  any Parquet column's physical type differs from the contract. This happens before columns are
  converted for TFDV, so a string column holding `"1"` cannot pass as an integer or boolean.
  It also refuses what TFDV cannot see once columns are converted: NaN in a float column
  (pandas would turn it into a missing value), an empty or whitespace-only string, and a
  release with no rows (TFDV checks nothing on zero examples).
- TFDV statistics are compared with a **frozen schema**,
  `pipelines/validation/schema/steps-v1.4.pbtxt` (the default `VALIDATION_SCHEMA` since
  2026-12-04; first frozen from the golden fixture release, then re-frozen on 2026-12-04 from
  the first real release, `steps-v1.4+0281b301593d`, which added `value_count { min: 1 max: 1 }`
  to the 25 columns with nulls, as was done for `steps-v1.3`).
  `pipelines/validation/schema/steps-v1.3.pbtxt` stays for `steps-v1.3` releases (it was
  re-frozen from the first real `steps-v1.3` release, which added `value_count { min: 1 max: 1 }`
  to the 21 columns with nulls: exactly one value in each row where the column is present), and
  `pipelines/validation/schema/steps.pbtxt` for `steps-v1.2` releases. A release checked against a frozen
  schema whose header names another schema version is refused before TFDV runs, naming both
  versions and the schema file to use (a `steps-v1.3` release against the `steps-v1.4` default
  would otherwise fail as four missing columns); no attempt is committed. A frozen schema is generated by `make freeze-dataset-schema` and changed only in a
  reviewed PR. Its domains come from the contract, not from the values
  seen so far: all four resource classes and `mixed` are allowed whether or not a release holds them, and
  free-text columns such as `workload` and `task_id` have no domain, so new tasks are not
  anomalies. Float columns disallow ±inf. Required columns have a fixed shape (one value in
  every row). Nullable columns have no shape and no presence requirement, so a column that is
  null in only some rows, such as `tests_per_step` when coding and CPU runs are mixed, passes;
  `steps-v1.3.pbtxt` only requires one value per row where they are present.
- **Schema anomalies fail the gate:** a missing or unexpected column, a type change, a value
  outside its range, an unknown category, a missing required value, or a violated dataset
  constraint.
- **Drift is reported but does not fail the gate.** `label_resource`, `condition`,
  `label_basis`, `telemetry_status`, and `kind` are compared with the most recent passing
  release; a category share moving by more than 0.25 (L-infinity, a proposed threshold) is
  listed as drift. New contention or tasks legitimately shift these distributions.
- Each run of the gate is an **attempt**, committed as one immutable directory,
  `data/datasets/validations/<release>/<attempt>/`, holding `result.json` and the TFDV
  statistics it was computed from. The files are written to private staging and the directory
  is renamed into place, so a result is never paired with another attempt's statistics, and
  concurrent attempts never share files. `result.json` records the status, anomalies, drift,
  baseline release, the release's Parquet and contract hashes, the frozen schema's hash, the
  statistics' hash, and the gate and TFDV versions.
- A release's verdict is its **latest committed attempt**, ordered by validation time;
  earlier attempts are kept as evidence. Attempt files are fsynced before and after the
  rename. A committed attempt whose result is missing, unreadable, or names another attempt or
  release, or one validated in the future, makes the verdict **unknown** instead of letting an
  older attempt stand in for it; inspect it, and the verdict returns once it is repaired or
  removed.
- The drift baseline is the most recently validated other release whose verdict is a pass
  against the **same frozen schema**, using the exact statistics of that passing attempt
  (checked against its recorded hash). A release whose verdict is unknown is never a baseline.
  A release with no such baseline records `baseline_release: null` and an empty drift list,
  which means drift was not compared. This is the case for `steps-v1.3+aafae73eb211`: the only
  earlier release passed against `steps.pbtxt`, so drift against `steps-v1.2` is unavailable.
- Main-suite tests fail if the frozen schema's columns or the gate's test fixture drift from
  this contract.

## Splits

`make split-dataset` freezes the train, validation, and test splits of the newest published
release (`pipelines/data/src/agentwatch_data/splits.py`).

- **Only gated releases.** The release must verify against its manifest, and its latest
  committed quality-gate attempt must be a pass for exactly its current Parquet and contract
  hashes and for the reviewed frozen schema. Otherwise nothing is written and the command says
  to run `make validate-dataset`.
- **Settings come from the evaluation contract** (`pipelines/model/evaluation-contract.toml`):
  the split method, the 70/15/15 fractions, the group key, the sources allowed in the test
  split, the class minimums, and the leakage bound. `split-v1` groups by `task_id`; `split-v2`
  groups by `task_group` and reads the frozen assignment file the contract names. The test
  sources must be known sources. The release's schema version and every label version it holds
  must be ones the contract evaluates. The split records the contract version and its 8-digit
  hash, and the split id is prefixed with the method. The current contract is
  `eval-contract-v2` (`9b55506c`, `split-v2`); `eval-contract-v1` (`3022770b`, `split-v1`) is
  kept as `pipelines/model/evaluation-contract-v1.toml`, so `steps-v1.2` splits still rebuild
  when that file and `pipelines/validation/schema/steps.pbtxt` are passed:
  `uv run --package agentwatch-data python -m agentwatch_data.splits --release data/datasets/steps-v1.2+5954f97ef8b2 --contract pipelines/model/evaluation-contract-v1.toml --frozen-schema pipelines/validation/schema/steps.pbtxt`.
- **Grouped and stable.** Under `split-v1` each task is assigned by hashing `split-v1:<task_id>`, so all of a
  task's runs, baselines, and replays share one split. While the contract's fractions are
  unchanged, a task keeps its split in every later release: new tasks never move old ones, and a
  task once tested is never trained on. Changing the fractions moves tasks near the boundaries,
  so it needs a new contract version and a new test split. The fractions hold over many tasks,
  not for a handful.
- **Measured runs only in test.** A run whose source the contract does not allow in the test
  split is excluded there, not moved to training, and listed under `excluded_runs`.
- **Leakage check on the training split.** For every feature and class, the one-vs-rest AUC
  (Mann-Whitney, ties averaged, a missing reading ranked below every value, folded so that 1.0
  means perfect separation in either direction). Any feature above the contract bound (0.98)
  makes the check `blocked` (compared before rounding); fewer than two classes in training makes
  it `inconclusive`. The split is still written, as evidence, and the command warns that
  evaluation must not use it.
- **Held-out injection methods** are reported: a method counts as held out only if it appears
  in test and not in training or validation while training has another method. `split-v1`
  reports this requirement but does not force it; `split-v2` forces it through the assignment
  file (see [Frozen split assignment](#frozen-split-assignment-split-v2)).
- **`split-v2` statistics.** A `split-v2` file also records the assignment's version and
  8-digit hash; the D02 checks (`split_v2_checks`: independence, held-out method, mixed in
  test); the test split's `class_balance` against the contract minimums (30 per class, 100
  `clean` steps, 30 steps labeled `mixed`), where `clean` means condition `clean` (baselines are
  the label reference and do not count) and `mixed` means steps labeled `mixed`, with the count of
  rows under the `mixed` condition beside it; missing feature readings per split and
  `feature_version`; and a report-only `design_encoding` check: among training replay rows
  labeled `none`, each feature's AUC for separating contended from clean-control replays. It is
  not a gate, because live telemetry legitimately sees injected load on steps that were not
  slowed.
- **Leakage counts membership.** The one-vs-rest leakage AUC treats a step as positive for
  every class in its `label_resources`, so a `cpu_sandbox,inference` step is positive for both,
  and `none` means an empty `label_resources`. Counting a mixed step as a negative for its own
  resources would add label noise and lower the AUCs, hiding a leak. For rows without
  `label_resources` (before `steps-v1.3`) and for CPU and coding rows, membership equals
  `label_resource`, so `split-v1` results are unchanged.
- The split is written to `data/datasets/splits/<release>/<split id>.json`. Its content is
  deterministic and the split id is a hash of it, so rerunning reuses the file and a changed
  file is refused. It records each task's split, per-split counts (rows, runs, tasks, labels,
  conditions, sources, injection methods), and each split's `rows_sha256`, a hash of the
  release version and its rows' `(run_id, step_id)`: the test-split hash evaluation reports
  record.
- Training and evaluation read rows with `load_split(path, "train", contract, frozen_schema)`.
  On every read it rechecks the quality gate (the release's latest committed verdict must
  still be a pass against `frozen_schema`), then **rebuilds the split** from the release, the
  contract, and that schema and refuses the file unless it matches exactly. An edited
  assignment, exclusion, leakage status, or contract field is refused even if the file's id
  was recomputed, and so is a split kept from before a later failed validation, a schema
  change, or a contract change. There is no option to skip this.
- The verdict is read by the gate's own rules: a committed attempt that is missing its result,
  unreadable, malformed, or validated in the future makes it unknown, and the split stage
  refuses rather than falling back to an older attempt. The gate and the split stage run in
  separate environments, so each has its own reader; one shared table of cases
  (`pipelines/validation/tests/verdict_cases.json`) runs in both test suites, so they cannot
  disagree about a verdict.
- It refuses a split whose leakage check did not pass. Exploration can opt in with
  `allow_unchecked_leakage=True`, which skips only that check; its results must not be reported
  as an evaluation.

## Replay labels (`labels-v2`)

Status: used by `steps-v1.3` releases since D03 (2026-11-06) for every agent replay row; CPU
and coding rows keep `labels-v1.1`. Rohit accepted `eval-contract-v2`, which evaluates both rule
sets (see [the proposal](evaluation-contract-v2-proposal.md)). Rules are in
`pipelines/data/src/agentwatch_data/labels-v2.toml`; the label version is `labels-v2` plus an
8-hex fingerprint of the rule values and the labeling code, pinned in
`pipelines/data/tests/test_replay_labels.py` (`PINNED_REPLAY_LABEL_VERSION`, currently
`labels-v2+d803a9c6`). `labels.toml` and the `labels-v1.1` rule values are untouched; its pin
in `test_dataset_labels.py` is now `labels-v1.1+2c495a72`. Both fingerprints moved during D03
because hashed source changed (`labels.py`, and for `labels-v2` also `replay_evidence.py`); the rule versions did not,
because no label value or eligibility changed for any manifest the agent produces.

Usage: `python -m agentwatch_data.replay_labels <experiment directory>`. It labels one
`agent-replay-experiment-v1` directory (`experiment.json`, `injections/`, per-replay
`agent-evidence.json` and `live-journal.jsonl`) and prints rows and rejections. Output is
deterministic: the same evidence gives the same rows and `label_version`.

**Which evidence is labeled.**

- Experiment: `status` must be `completed` and the checks `baseline_replays_complete`,
  `stable_baseline`, `same_steps_every_replay` and `injectors_cleaned_up` must all be `true`.
  A missing blocking check counts as failed. Failing any gives one experiment-level rejection
  (`protocol_checks_failed`) and no rows; these are protocol-validity checks, not rule
  outcomes. Other failed checks are listed in `failed_checks` and do not block labels.
- Replay: warm-ups are never labeled. A replay needs `state == "completed"`,
  `task_passed is True` and a recorded `run_id`, and a contended replay needs
  `injection_active`. Replays with a duplicate or negative index are rejected, and so is a
  replay whose injector `contended_resource_class` disagrees with its condition.
- Step: only leaf steps (no child steps) are labeled, because parent steps cover their
  children's time. A step must be `completed` with a finite positive `total_seconds`. A step
  whose `matches_source` is false did different work and is rejected
  (`output_differs_from_source`); a differing baseline step is left out of the reference.

Two kinds of problem differ:

- **Unreadable experiment.** `ReplayEvidenceError` means the experiment cannot be read, so
  nothing is labeled and the CLI exits 1: duplicate or negative replay indexes, bad or
  out-of-experiment paths, oversize files, invalid JSON, non-finite or negative durations, a
  missing replay record, or an invalid journal line in any replay. A read defect in one replay
  aborts the whole experiment (fail closed). D03 kept this deliberately: per-replay tolerance is
  a non-goal of dataset v1.
- **Rejections.** The codes below are rule-level outcomes recorded beside the labeled rows.

Rejections use one of `experiment_not_completed`, `protocol_checks_failed`,
`replay_not_succeeded`, `injection_inactive`, `resource_class_mismatch`, `step_not_completed`,
`output_differs_from_source`, `baseline_reference_missing`, `mixed_solo_evidence_missing`.
Evidence is never dropped silently.

**Reference and noise.** For each `step_id`, B is the mean `total_seconds` over the baseline
replays where that step is usable, and the threshold is
`max(0.01 s, 3.0 × sample stdev)`, the `labels-v1.1` values. Fewer than two usable baseline
values is `baseline_reference_missing`. A step exceeds noise only when `T − B` is strictly
greater than the threshold; exactly at the threshold is not exceeded. Total time is the labeled
quantity, as in `labels-v1.1`; queue and execution time stay separate columns.

**Labels.** `cpu` maps to `cpu_sandbox`, `inference` to `inference`, `retrieval` to
`retrieval`. A step slowed by two contentions shows both resources, and each resource in a mixed
label needs its own evidence: the same step, replayed under that resource's contention alone,
must also have exceeded noise.

| Replay role / condition | Step outcome | `label_resources` | `label_resource` | `label_basis` |
|---|---|---|---|---|
| `baseline` | any | empty | `none` | `baseline_reference` |
| `clean_control` | within noise | empty | `none` | `clean_within_noise` |
| `clean_control` | exceeded noise | empty | `none` | `clean_exceeded_noise` |
| solo `X` | within noise | empty | `none` | `contention_below_threshold` |
| solo `X` | exceeded noise | `X` | `X` | `contention_exceeded_threshold` |
| `mixed` | within noise | empty | `none` | `mixed_below_threshold` |
| `mixed` | exceeded; every member's solo step exceeded | all members | `mixed` | `mixed_confirmed` |
| `mixed` | exceeded; some members' solo steps exceeded | those members | that class if one, else `mixed` | `mixed_partial` |
| `mixed` | exceeded; no member's solo step exceeded | all members | `mixed` | `mixed_joint_only` |

- `label_resources` is a sorted, comma-separated list of classes and is the multi-resource
  target. It uses the empty string `""` for none; in `steps-v1.3` it is the only release column
  where the value check and the quality gate accept an empty string.
- `label_resource` is the single class when one resource is listed, `mixed` when two or more,
  and `none` when empty. `mixed` is a label value only; it is not added to `RESOURCE_CLASSES`.
- No resource is ranked above another, so there are no ties to break. `mixed_joint_only` steps
  slowed only when both contentions ran, so each was necessary; the distinct basis lets
  evaluation report them separately.
- A mixed step that exceeds the noise threshold needs exactly one labelable solo replay per mixed member class. Zero or more
  than one, or a solo copy of the step that is not a usable leaf, rejects the step with
  `mixed_solo_evidence_missing`.
- `control_exceeded_noise` records whether the clean control after a contended replay exceeded
  noise on the same step (null when the control is unusable). It never changes a label.
- `injection_method` is the solo method, the sorted member methods joined by `+` for mixed, or
  `none`.
- Step type is not filtered: a model call slowed by the CPU injector is `cpu_sandbox`. The
  label names the contention that was applied, an operational proxy (see Known limitations).
  `step_type` stays on every row for per-type reporting.

**Regression target.** `label_excess_fraction = max(0, min(1, (T − B) / T))` against the
per-step baseline. For a mixed step it is the whole step's excess and is never split by
resource, because the evidence has one total duration per step.

**Identity and non-features.** Each row carries the real `task_id` and `task_group`, the task
name without its `-r<revision>` suffix. The labeler's output columns are declared in
`REPLAY_LABEL_COLUMNS` in `schema.py`; `steps-v1.3` carries them in the release under the names
in [Column roles](#column-roles) (`role` and `condition` become `replay_role` and
`replay_condition`). `label_resources`, `label_basis`, `control_exceeded_noise`,
`injection_method`, `role`, `condition`, `task_group` and the injection-log fields are `LABEL`,
`LINEAGE` or `ID` columns and never features; tests assert none is in `feature_columns()` and
that replay step IDs and evidence directory names carry no condition. The replay timings
recorded under contention (`duration_seconds`, `queue_seconds`, `execution_seconds`) stay
features; every `split-v2` file checks whether they encode the condition another way (the
leakage check and the design-encoding report, see [Splits](#splits)).

## Frozen split assignment (`split-v2`)

**Effect on existing CPU and coding runs.** `worker_queue_blocker` is the `injection_method` of every current `labels-v1.1` CPU and coding row. Now that `steps-v1.3` carries both row kinds, `split-v2` sends every CPU and coding task group to test, and training contains only the non-held-out replay task rows (today `fix-mean-empty`). This changes the rows #45 and #46 trained on; their `split-v1` results still rebuild with `evaluation-contract-v1.toml` and `steps.pbtxt` (see [Splits](#splits)).

`split-v2` is used when the evaluation contract selects it: `eval-contract-v2` does (accepted
2026-11-05), `eval-contract-v1` does not. `make_split` and `load_split` call
`split_assignment.partition_v2` for it (D03). The assignment is
`pipelines/data/src/agentwatch_data/split_assignment.py` plus the data-owned file
`split-assignment.toml`, versioned and hashed (`Assignment.sha256`, recorded in each split as
the assignment identifier, `6c009002` today):

- `held_out_injection_methods = ["worker_queue_blocker"]`. Every task group with a row using a
  held-out method goes entirely to test. Training learns `cpu_sandbox` from
  `cpu-spin-processes-v1`. Holding out `cpu-spin-processes-v1` instead would send every mixed
  row to test, and the only inference or retrieval method cannot be held out without removing
  that class from training.
- `test_task_groups = ["fix-window-count"]`. With two agent tasks, 70/15/15 hashing cannot place
  one in test reliably, so the test task is declared. The rule was fixed before any label was
  seen: the highest `split-v1:<name>` hash position (`fix-window-count` 0.502, `fix-mean-empty`
  0.476).
- Other groups use the `split-v1` hash and the contract's fractions, so new tasks never move
  frozen ones. Changing the file requires `split-v3` and a new test split.

Checks, delivered as functions over labeled rows (recorded in the split file as
`split_v2_checks`, and recomputed by `make_split` and `load_split`):

- **Independence (raises `AssignmentError` in `partition_v2`):** no `task_group`, `run_id` or `plan_sha256` appears in more
  than one split.
- **Held-out method:** each declared method appears only in test, and training has another
  method for each class it produces in test. Otherwise `not_met`. The classes come from
  `label_resource` of the held-out rows, excluding `none` and `mixed`.
- **Mixed in test:** the test split has mixed-condition rows. Otherwise `not_met`.

The `split-v1` gates also apply to `split-v2`: quality-gate recheck, reconstruct-and-compare on
read, measured-only test sources, the training leakage check, and the contract's count
minimums (`class_balance`). With two agent tasks, validation is empty; `split-v2+febe942a2b59`
records 0 validation rows.

## Frozen split assignment (`split-v3`)

`split-v3` is used when the evaluation contract selects it: `eval-contract-v3` does
(2026-11-11). `make_split` and `load_split` call `split_assignment.partition_v3` for it. The
assignment file is `split-assignment-v3.toml` (identifier `dc2c4c92`), and every rule in it
was fixed before any label of the split was seen
([ADR 0012](adr/0012-split-v3-held-out-a06-evidence-and-validation.md)):

- `feature_versions = ["step-features-v1"]`. Rows of other feature definitions are in no split;
  the split file counts them under `split_v3_checks.excluded_feature_versions`.
- `held_out_injection_methods = ["worker_queue_blocker", "prefill-flood-openai-chat-v1"]`, as in
  `split-v2`.
- `test_task_groups = ["fix-window-count", "fix-median-even"]`.
- `[held_out_protocol]`: the natural-overload protocol and the three listed sweep hashes (see
  [Held-out A06 evidence](#held-out-a06-evidence-in-no-release)). The set is recorded under
  `split_v3_checks.held_out_evaluation` (rows, runs, task groups, hashes).
- Validation: within a task group assigned to train, a whole experiment goes to validation when
  its `split-v3:<experiment>` hash position is below validation / (train + validation), 0.15 /
  0.85 under the contract. Train and validation may share a task group, never a run or a plan.

The `split-v2` checks and gates apply unchanged. Changing the file requires `split-v4` and a new
test split.

## Frozen split assignment (`split-v4`)

`split-v4` is used when the evaluation contract selects it: `eval-contract-v4` does
(2026-12-04). It keeps every `split-v3` rule, and `make_split` and `load_split` call
`split_assignment.partition_v3` for it. The assignment file `split-assignment-v4.toml` differs
from `split-v3`'s only in `test_task_groups`, which adds `fix-config-precedence`
([ADR 0019](adr/0019-split-v4-second-test-task.md)). Validation experiments keep their
`split-v3:<experiment>` hash positions. The split file records its checks under
`split_v4_checks`. Changing the file requires `split-v5` and a new test split.

## Frozen split assignment (`split-v5`)

`split-v5` is used when the evaluation contract selects it: `eval-contract-v5` does
(2026-12-04). It keeps every `split-v3` rule (`split_assignment.partition_v3`). The assignment
file `split-assignment-v5.toml` differs from `split-v4`'s only in `version` and in
`feature_versions = ["step-features-v2"]`
([ADR 0020](adr/0020-step-features-v2-bracketing-cpu-counters.md)), so the same tasks,
experiments, methods and sweeps are placed as under `split-v4`, now for `step-features-v2` rows.
A `steps-v1.3` release has no `step-features-v2` row, so `split-v5` splits none of its rows;
split it with `evaluation-contract-v4.toml`. The split file records its checks under
`split_v5_checks`. Changing the file requires `split-v6` and a new test split.

## Frozen split assignment (`split-v6`)

`split-v6` is used when the evaluation contract selects it: `eval-contract-v6` does
(2026-12-05). It keeps every `split-v3` rule (`split_assignment.partition_v3`). The assignment
file `split-assignment-v6.toml` differs from `split-v5`'s only in `version` and in
`test_task_groups`, which adds `fix-duration-hours` and `fix-page-offset`
([ADR 0021](adr/0021-split-v6-two-new-test-tasks.md)). Those two are the first two of the four
second-set tasks when sorted by `sha256("split-v6:" + name)`, a rule fixed before any of their
runs was recorded; `fix-price-rounding` and `fix-limit-default` train (`split-v1` hash positions
0.604 and 0.524), with whole experiments in validation by their `split-v3` hash position.

Dataset v4 has no rows of the four new tasks. A declared test group with no rows places nothing
and the split is not refused, so `split-v6` places a release without them exactly as `split-v5`
does, under its own split identity. The split file records its checks under `split_v6_checks`.
The evaluated `split-v5+c98bdd1fd1b1` is rebuilt with `evaluation-contract-v5.toml`. Changing the
file requires `split-v7` and a new test split.

## Frozen split assignment (`split-v9`)

`split-v9` (2026-12-06, local, [ADR 0025](adr/0025-step-features-v5-live-step-timings.md)) is
selected by `eval-contract-v9` (proposed). Its assignment file `split-assignment-v9.toml` equals
`split-v7`'s apart from `version` and `feature_versions = ["step-features-v5"]`, and it keeps
every `split-v3` rule (`split_assignment.partition_v3`, the `split-v3:` hash), so the same
tasks, experiments and methods land in the same splits. It refuses a release without
`step-features-v5` rows, and `split-v7` refuses a `steps-v1.7` release. The split file records
its checks under `split_v9_checks`. `split-v9+08abb3e976ce` of `steps-v1.7+66d9c40a59b0` was
checked against `split-v7+8f30a508bba3` of `steps-v1.5+6e19097f890b`: the same groups, 129
validation experiments, excluded runs and row counts (train 49,387, validation 14,638, test
30,615), and the same train and validation `(run_id, step_id)` sets; test was compared by groups
and counts only, without loading its rows. `eval-contract-v9` changes only the split and the
pinned schema; it keeps the `split-v5` to `split-v7` test tasks, so an evaluation on its test
split spends one of that test lineage's remaining uses.

## Versioning

The evidence store and the dataset store (releases, build reports, quality-gate attempts, and
split files) are versioned with [DVC](https://dvc.org). Git holds two small pointer files,
`data/evidence.dvc` and `data/datasets.dvc`; DVC keeps the files in its cache and a remote.
Until the team remote exists, gated releases are shared as zip archives in
[`data/shared/`](../data/shared/README.md); these are interim copies, not versions.

```sh
make version-dataset   # verify both stores, then snapshot them; commit the data/*.dvc changes
make push-dataset      # upload the snapshot to the DVC remote
make pull-dataset      # download what this commit versions (TARGET=data/datasets/<release> for one)
make dataset-status    # what is not yet versioned, and (with a remote) what is not yet uploaded
make retire-release RELEASE=<release>  # remove a never-versioned release the pipeline can no longer build
```

Held-out test evidence has its own pointer files under `data/held-out/` (today
`data/held-out/a06-20261111.dvc`; see [Held-out A06 evidence](#held-out-a06-evidence-in-no-release)).
It is added once with `dvc add` and never changed, `make push-dataset` uploads it with the
stores, and `make pull-dataset` skips it unless `TARGET` names it.

- **DVC runs in its own project**, `pipelines/versioning` (DVC 3.67.1 with GCS support, about
  120 packages, its own `uv.lock`, CPython 3.13 and 3.14), so the shared workspace and
  `make bootstrap` are unchanged. The committed `.dvc/config` turns off DVC's usage analytics
  and update checks and holds no remote. CI runs the data and versioning tests on both
  versions, and the versioning tests drive the Makefile's own dataset targets, so a broken
  target fails CI.
- **Nothing damaged or unreproducible is versioned.** `make version-dataset` first runs
  `python -m agentwatch_data.integrity`, which lists every problem and refuses to continue
  unless:
  - every evidence entry is a valid run under its own `<kind>-<run_id>` name, holding only
    `results.json` and `samples.jsonl`, and no run ID appears twice;
  - every replay experiment entry (`replay-...`) holds only its experiment evidence files, can
    be read (every journal strictly), is stored under the name its own `experiment.json` gives
    it, and names no replay run ID that another run or experiment entry already has;
  - every release is exactly what its content produces: it holds only the files its format
    declares (`steps.parquet`, `schema.json`, `manifest.json`; format 1 had no `schema.json`),
    its files match the manifest's hashes, and the row digest, the content-addressed name
    (recomputed from the rows and the contract the release ships), every row's version
    columns, and every content-derived manifest field are recomputed and must match. A release
    edited together with its manifest is therefore refused, not just one whose hashes differ;
  - every release's rows satisfy the frozen column contract of their schema version
    (`pipelines/data/src/agentwatch_data/contracts/<schema version>.json`, byte for byte what
    the builder ships), checked before anything reads them: exactly the contract's columns and
    Arrow types, and every value valid. A release must ship exactly that contract (format 1
    shipped none and is held to its version's), and a schema version with no frozen contract is
    refused. A `steps.parquet` that matches its hash but is not readable Parquet, lacks or
    retypes a column, or holds a value the contract forbids is refused rather than crashing
    the check. A schema change freezes the new contract beside the old ones (a test enforces
    it), so releases of every version stay verifiable;
  - every row of a release names exactly the evidence stored for its run (run ID and
    raw-evidence hash, checked row by row, so one run's rows cannot name different evidence),
    so it can be rebuilt from versioned evidence;
  - every release not yet versioned **is** what its stored evidence builds: its runs, and the
    replay experiments its rows name, are
    rebuilt from the evidence store under the current label rules, through the same code the
    build uses, and must reproduce its rows exactly (and, for the current format, its Parquet
    bytes). Agreeing hashes alone only prove a release names its evidence; this refuses an
    edited value, a dropped row, a re-encoded file, or a release built from other sources (an
    API build records save times the store does not hold). A release that cannot be rebuilt
    (for example one built before the label rules changed) blocks versioning until it is
    retired: `make retire-release RELEASE=<release>` removes it with its build reports,
    quality-gate attempts, and splits, and refuses, removing nothing, if DVC already holds any
    of those files (in the committed version or a snapshot). Releases DVC reports unchanged since the committed
    version (`dvc data status --unchanged`) were rebuilt when they were versioned and the
    append-only check keeps them identical, so they are not rebuilt again, and changing the
    rules or the code later never blocks versioning;
  - every build report is readable and names a release that exists;
  - every quality-gate attempt is readable and holds exactly `result.json` and the
    `statistics.pbtxt` whose hash its result recorded;
  - every split file hashes to its id and belongs to an existing release;
  - nothing in either store is a symbolic link, or a folder where a file belongs (or the
    reverse): a version must hold the content itself, not a pointer to files outside it;
  - everything can be read: an unreadable file or folder, or JSON nested deeper than the
    decoder allows, is reported as a problem rather than stopping the check.
- **The stores are append-only.** Before snapshotting, `make version-dataset` asks DVC
  (`dvc data status --granular`) which already-versioned files were deleted or modified since
  the last snapshot or commit, and refuses if any were. A failed quality-gate verdict, a
  release, or evidence therefore cannot quietly disappear from the next version.
- **Nothing half-written or hidden is versioned.** `.dvcignore` excludes the hidden staging
  names every command writes before renaming its output into place (`.building-*`,
  `.adding-*`, `.attempt-*`, `.*.tmp`) and every other hidden entry inside the stores, such as
  macOS `.DS_Store` files; the dataset build skips hidden directories too. Integrity skips and
  counts hidden entries inside run and replay experiment entries alike, and adding an
  experiment never copies its hidden files into the store.
- **Snapshots are incremental and history stays retrievable.** Every store file is
  immutable and new releases add new directories, so a new version uploads only new files, and
  checking out an older commit and pulling restores the stores exactly as they were then.
- **A versioned release is reproducible.** `pipelines/versioning/tests` versions the recorded
  run, pulls it into a fresh clone, and rebuilds there from the pulled evidence: the dataset
  version is the same and every release file is byte-identical. Quality-gate attempts and split
  files are pulled with the release, so `load_split` can still recheck the gate.
- **Reading a version.** Training and evaluation can `make pull-dataset`, or pull one release
  with what `load_split` needs to recheck it:
  `make pull-dataset TARGET="data/datasets/<release> data/datasets/validations/<release>
  data/datasets/splits/<release>"` (the release folder alone has no gate verdict or split). A
  single file can also be read at any git revision without pulling:
  `dvc.api.read("data/datasets/<release>/steps.parquet", rev="<commit>", mode="rb")`.

**Working with others.** Each pointer file is one checksum for a whole store, so two people
versioning different additions from the same commit change the same line. Because the stores
are append-only, the right merge is always the union, and DVC's merge driver computes it
(`.gitattributes` assigns it to `data/*.dvc`). Once per clone, run `make
dataset-merge-driver`. Then, to bring `main` into a branch that also versioned data:

```sh
git fetch origin
make fetch-dataset           # the driver reads both versions' listings from the DVC cache
git merge origin/main        # data/*.dvc merge into the union, without a conflict
make pull-dataset            # check out the other side's additions
make version-dataset         # confirms the merge lost nothing (append-only check)
```

GitHub's merge button does not run custom merge drivers, so a pull request whose pointer files
conflict with `main` is merged locally this way and pushed. `make pull-dataset` also refuses to
overwrite evidence or releases you added but have not versioned: version (or move) them first,
and never answer with DVC's suggested `--force`, which deletes them.

**Remotes.** Two remotes are committed (2026-10-27), both pointing at the bucket
`agentwatch-dvc`: `gcs` (`gs://agentwatch-dvc/agentwatch/dvc`, the default, used for pushing)
and `public` (`https://storage.googleapis.com/agentwatch-dvc/agentwatch/dvc`, used by
`make pull-dataset` and `make dataset-status`). The bucket is publicly readable because it holds
only data that is already public in this repository; writing is limited to the team. Pushing
needs `gcloud auth application-default login` with write access; pulling needs no login. The
Airflow DAG pushes only to the remote named by `AGENTWATCH_DVC_PUSH_REMOTE`, so a clone without
write access still completes a run. A local remote for experiments stays out of git:
`uv run --project pipelines/versioning dvc remote add --local -d storage <directory>`. CI and a
scheduled Airflow use a service account, never a key in the repository. The bucket uses DVC's
content-addressed layout, so files are found through the pointers rather than by release name.

## Column roles

Only **feature** columns may be model inputs. Labels, rule output, and lineage columns are kept
for training targets, baseline comparison, and traceability.

`steps-v1.3` keeps every `steps-v1.2` column name, type and role, and appends the agent replay
columns (`feature_version` through `configuration_sha256`). CPU/coding run rows set
`feature_version = steps-v1.2`, `task_group = task_id` and `label_resources`, and leave the
other replay columns null. Agent replay rows (`kind = agent_replay`) set
`feature_version = step-features-v1`, `task_group` to the task name without its `-r<revision>`
suffix, the replay columns from their labels, `source = measured`, `workload = agent replay
<task_id>`, `run_passed` from the experiment, and `workload_iterations`, `worker_capacity`,
`tests_per_step`, `rule_prediction` and `rule_version` null (the evidence records none of
them). The same 14 feature column names carry both feature versions; `feature_version` says
which definition each row follows.

`steps-v1.4` keeps every `steps-v1.3` column name, type, role, nullability and bound, and
appends four FEATURE columns (`cpu_psi_stall_fraction` through `cpu_window_seconds`). Only
`feature_version`'s allowed values change: replay rows now follow `step-features-v2`, so the
column allows `steps-v1.2` and `step-features-v2`. A replay row's other 14 feature values are
the `step-features-v1` values, unchanged. Run rows leave the four new columns null.

`steps-v1.5` keeps every `steps-v1.4` column name, type, role, nullability and bound, and
appends two FEATURE columns (`model_server_psi_stall_fraction`,
`model_server_psi_full_stall_fraction`). Only `feature_version`'s allowed values change: replay
rows now follow `step-features-v3`, so the column allows `steps-v1.2` and `step-features-v3`. A
replay row's other 18 feature values are the `step-features-v2` values, unchanged. Run rows,
steps that are not model calls, and replays recorded without the model server cgroup reader
leave the two new columns null.

`steps-v1.7` keeps every `steps-v1.5` column name, type, role, nullability and bound, and
appends 37 nullable FEATURE columns (`model_output_seconds_per_token` through
`execution_seconds_to_run_median`, the `step-features-v5` features). Only `feature_version`'s
allowed values change: replay rows now follow `step-features-v5`, so the column allows
`steps-v1.2` and `step-features-v5`. A replay row's other 20 feature values are the
`step-features-v3` values, unchanged. Run rows leave the 37 columns null, and each is null,
never zero, wherever its step type does not apply, an operand is missing, a denominator is zero
or the run has no earlier value ([step features](step-features.md#step-timings-and-run-context-step-features-v5)).
Bounds: durations, counts, rates, ratios, GPU readings and host stall fractions are at least 0
(stall fractions have no upper bound, as for `cpu_psi_stall_fraction`); GPU utilizations and PSI
`avg10` values are at most 100, and `host_psi_avg10_change_since_run_start` lies between −100
and 100. The other differences (`model_first_output_to_last_chunk_seconds`,
`model_runner_overhead_seconds`, `previous_step_gap_seconds`, `test_startup_seconds`,
`test_outside_subprocess_seconds`, `retrieval_outside_service_seconds`) may be negative. The
exact bounds are in `schema.py` and `contracts/steps-v1.7.json`.

### Step timing backfill (`steps-v1.7`)

Every replay in the evidence store was recorded before `agent-runner-v8`, so its terminal step
events lack the timings the step-own `step-features-v5` features read. The builder fills them
from the same replay's `agent-evidence.json` with the mapping the runner uses live
(`agentwatch_sdk.evidence_timings`, applied by `agentwatch_data.timing_backfill`), then computes
the rows through the same feature code. The evidence's `configuration.runner_version` decides:
a journal of `agent-runner-v8` or later is used as recorded (never overwritten or completed),
an earlier one, or one whose evidence names no runner, is backfilled, and a journal that carries
timings although its evidence names an earlier runner or none is rejected. Only the terminal
event of an executed step of the matching type is filled, matched by step_id; a repeated
evidence step_id, or a filled event the live contract refuses, makes that step invalid
(rejected as `feature_row_missing`, never guessed), and its terminal event is left out, as live
ingestion would never have applied it, so the step is in no other step's history. Each `steps-v1.7` manifest carries a `step_timings`
object naming the source fields, the backfill method and the journals it fills, and the build
logs the number of backfilled events per experiment. In `steps-v1.7+66d9c40a59b0`, every one of
the 94,640 replay rows reads backfilled timings where its step has one: 46,176 of 46,936 model
calls have model server values (vLLM calls and calls without an Ollama timing have none),
16,570 tool steps have test timings and all 10,411 retrievals have retrieval timings. A
backfilled value is one the live event could have carried, but it was not delivered live.

### Identity

| Column | Type | Description |
|---|---|---|
| `run_id` | string | Experiment run UUID |
| `step_id` | string | Step name within the run. Values such as `contended` reveal the condition, so it is never a feature |
| `task_id` | string | Task identity and the split grouping key |
| `kind` | string | Experiment kind recorded by the ingestion API |
| `source` | string | Data origin, see above |
| `recorded_at` | timestamp (UTC), nullable | When the run was saved |
| `task_group` | string | Task family that splits keep together; equals `task_id` on run rows |
| `experiment` | string, nullable | Replay experiment name; null on run rows |
| `plan_sha256` | string, nullable | SHA-256 of the experiment plan the replay ran; null on run rows |
| `replay_index` | int, nullable | Position of the replay in its experiment (at least 0); null on run rows |
| `step_type` | string, nullable | Kind of step recorded by the agent run; null on run rows |

### Features

| Column | Type | Description |
|---|---|---|
| `queue_seconds` | float | Measured wait before a worker started |
| `execution_seconds` | float | Worker start to finish wall time; includes scheduling delays, so it is not pure work |
| `duration_seconds` | float | Submission to finish wall time |
| `cpu_seconds` | float, nullable | Process and child CPU time; null when the step recorded none |
| `queue_fraction` | float | `queue_seconds / duration_seconds` |
| `workload_iterations` | int, nullable | Fixed work size of the step; null where none is recorded |
| `tests_per_step` | int, nullable | Tests executed by the tool step |
| `worker_capacity` | int, nullable | Sandbox workers available; null where none is recorded |
| `cpu_pressure_max_avg10` | float, nullable | Maximum host CPU PSI `some avg10` (%) over the samples inside the step; null unless every one of them carried PSI |
| `cpu_pressure_available` | bool | Whether every sample inside the step carried a PSI reading (and there was at least one) |
| `cgroup_throttled_usec_delta` | int, nullable | cgroup v2 throttled time gained between the first and last samples inside the step, a lower bound for the whole step; `telemetry_coverage` shows how much of the step the samples span |
| `cgroup_available` | bool | Whether a throttling delta was measured: at least two samples in the window, every one with a readable counter, and no decrease between consecutive readings |
| `telemetry_sample_count` | int | Resource samples inside the step window |
| `telemetry_coverage` | float, nullable | Samples inside the window (from submission to finish, both inclusive; a sample exactly where touching steps meet counts in both, so each step's throttling delta starts or ends at the same counter reading) ÷ whole declared sampling intervals in the step (`floor(duration / sampling_interval_seconds)`, in integer nanoseconds), capped at 1. A declared interval must be at least 1 ns. Judged against the declared interval because a measured one cannot reveal uniform sample loss. Null when telemetry is not `present`, no interval is declared, or the step is shorter than one interval |
| `cpu_psi_stall_fraction` | float, nullable | `steps-v1.4`, `step-features-v2`: gain of the host CPU PSI `some` total (`cpu.psi.some.total_usec.v1`, µs) between the readings bracketing the step (latest at or before its start, earliest at or after its finish, on the step's clock, from any resource) ÷ the bracket length in µs. At least 0; kept above 1 if the counter says so. Null on run rows and when a bracketing reading is absent or unmeasured, any reading between them is unmeasured, the counter decreased, or the bracket has zero length |
| `cgroup_psi_stall_fraction` | float, nullable | As `cpu_psi_stall_fraction`, for the runner's cgroup CPU PSI `some` total (`cpu.cgroup.psi.some.total_usec.v1`) |
| `cgroup_cpu_usage_rate` | float, nullable | As `cpu_psi_stall_fraction`, for the runner's cgroup CPU usage (`cpu.cgroup.usage_usec.v1`): CPU cores used on average across the bracket, so it can exceed 1 |
| `cpu_window_seconds` | float, nullable | Length of the host PSI bracket in seconds; it covers the whole step and can be longer by up to about one sampling interval at each end. Null exactly when `cpu_psi_stall_fraction` is null |
| `model_server_psi_stall_fraction` | float, nullable | `steps-v1.5`, `step-features-v3`: gain of the model server container's cgroup CPU PSI `some` total (`inference.server_cgroup.cpu.psi.some.total_usec.v1`, µs) between the readings taken at the model call's edges ÷ the bracket length in µs, between 0 and 1.05 ([ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)). Null on run rows, on steps that are not model calls, and when a reading is missing, unmeasured, too far from its edge, too slow to read, or inconsistent |
| `model_server_psi_full_stall_fraction` | float, nullable | As `model_server_psi_stall_fraction`, for the `full` total (`inference.server_cgroup.cpu.psi.full.total_usec.v1`) |
| `model_output_seconds_per_token` | float, nullable | `steps-v1.7`, `step-features-v5` (backfilled before `agent-runner-v8`): model call's server output-evaluation seconds ÷ output tokens. Null on other step types, without an Ollama timing (vLLM) or with zero tokens |
| `model_prompt_seconds_per_token` | float, nullable | The same for prompt evaluation and prompt tokens |
| `model_server_load_seconds` | float, nullable | Model call: the server's model-load seconds |
| `model_server_unattributed_seconds` | float, nullable | Model call: server total minus load, prompt and output evaluation seconds (estimate) |
| `model_client_outside_server_seconds` | float, nullable | Model call: the runner's wall time around the request minus the server total (estimate across two clocks) |
| `model_time_to_first_output_seconds` | float, nullable | Model call: seconds from the request to the first streamed output (includes queueing, prefill and the network; not a measured queue delay) |
| `model_first_output_to_last_chunk_seconds` | float, nullable | Model call: time to the last chunk minus time to the first output, seconds; may be negative |
| `model_request_offset_seconds` | float, nullable | Model call: seconds from the step's start tick to its request tick |
| `model_output_tokens` | int, nullable | Model call: output tokens the server reported |
| `model_prompt_tokens` | int, nullable | Model call: prompt tokens the server reported |
| `model_runner_overhead_seconds` | float, nullable | Model call: `execution_seconds` minus the runner's wall time around the request; signed |
| `gpu_utilization_mean_percent` | float, nullable | Mean whole-device GPU utilization (`gpu.nvml.utilization.gpu.v1`) over `[start − 0.25 s, finish + 0.25 s]` on the step's clock, else the latest reading at or before the window; 0 to 100. Null without a measured, single-source reading |
| `gpu_utilization_max_percent` | float, nullable | The maximum of the same readings |
| `gpu_sm_clock_mean_mhz` | float, nullable | Mean GPU SM clock (`gpu.nvml.clock.sm_mhz.v1`) over the same window, MHz |
| `gpu_power_mean_watts` | float, nullable | Mean GPU power (`gpu.nvml.power.usage_watts.v1`) over the same window, watts |
| `gpu_memory_utilization_mean_percent` | float, nullable | Mean GPU memory utilization (`gpu.nvml.utilization.memory.v1`) over the same window, 0 to 100 |
| `previous_step_gap_seconds` | float, nullable | Submission tick minus the finish tick of the previous history step on the same clock, seconds; may be negative. Null for the first history step on its clock and outside the history (unexecuted, `other`, cancelled steps) |
| `test_subprocess_wall_seconds` | float, nullable | Test run (`run_tests` or the runner's verification): the runner's wall time around the test subprocess |
| `test_startup_seconds` | float, nullable | Test run: subprocess wall minus the elapsed time unittest reported; signed |
| `test_cpu_seconds_per_wall_second` | float, nullable | Test run: `cpu_seconds` ÷ subprocess wall |
| `test_outside_subprocess_seconds` | float, nullable | Test run: `execution_seconds` minus subprocess wall; signed |
| `retrieval_service_wall_seconds` | float, nullable | Retrieval: the search's wall time |
| `retrieval_service_cpu_seconds` | float, nullable | Retrieval: the search's thread CPU time |
| `retrieval_cpu_seconds_per_wall_second` | float, nullable | Retrieval: service CPU ÷ service wall |
| `retrieval_outside_service_seconds` | float, nullable | Retrieval: `execution_seconds` minus service wall; signed |
| `host_psi_stall_fraction_before_start` | float, nullable | Host CPU PSI `some` total (`cpu.psi.some.total_usec.v1`) gain from the latest reading at or before start − 1 s to the earliest at or after the start ÷ that span |
| `host_psi_peak_stall_fraction` | float, nullable | The largest such fraction over consecutive readings overlapping `[start − 0.5 s, finish + 0.25 s]` |
| `host_psi_avg10_before_start` | float, nullable | Latest host `cpu.psi.some.avg10.v1` at or before the start (%) |
| `host_psi_avg10_max` | float, nullable | Maximum `avg10` over `[start − 1 s, finish + 0.25 s]`, else the latest before it (%) |
| `host_psi_avg10_change_since_run_start` | float, nullable | `host_psi_avg10_before_start` minus the run's first `avg10` reading; signed |
| `model_output_seconds_per_token_to_run_median` | float, nullable | Model call: `model_output_seconds_per_token` ÷ the median over the run's earlier model calls with a value. Null without an earlier value or when the median is not above 0 |
| `model_prompt_seconds_per_token_to_run_median` | float, nullable | The same for `model_prompt_seconds_per_token` |
| `model_client_outside_server_seconds_to_run_median` | float, nullable | The same for `model_client_outside_server_seconds` |
| `model_server_unattributed_seconds_to_run_median` | float, nullable | The same for `model_server_unattributed_seconds` |
| `model_server_load_seconds_to_run_median` | float, nullable | The same for `model_server_load_seconds` |
| `test_subprocess_wall_seconds_to_run_median` | float, nullable | Test run: `test_subprocess_wall_seconds` ÷ the median over the run's earlier test runs |
| `execution_seconds_to_run_median` | float, nullable | `execution_seconds` ÷ the median over the run's earlier history steps of the same step type and step-id prefix |

Missing readings stay null and are paired with an availability flag. They are never stored as
zero, because a measured zero and an unavailable reading mean different things. On macOS, PSI and
cgroup v2 readings are always unavailable.

### Labels

| Column | Type | Description |
|---|---|---|
| `label_resource` | string | Resource that caused excess waiting, or `none`; `mixed` is a `labels-v2` value only |
| `label_resources` | string | Sorted, comma-separated confirmed contended resources; the empty string (never null) means none. On run rows it is `label_resource`, or empty for `none`. The only column where an empty string is valid |
| `label_excess_fraction` | float | `max(0, min(1, (T − B) / T))`, where T is the step duration and B the clean baseline mean |

Labels come from the experiment design and a frozen noise threshold: a step is labeled with a
resource only when contention was applied and its slowdown exceeds the threshold. They do not
come from the rule baseline, so model and rule can be compared fairly.

The rules live in `pipelines/data/src/agentwatch_data/labels.toml` (`labels-v1.1`):

- B is the mean duration of the run's own `baseline` steps; at least two are required.
- The noise threshold is `max(min_seconds, stdev_multiplier × baseline stdev)`, currently
  `max(0.01 s, 3 × stdev)`.
- A `contended` step gets the resource its experiment kind contends (`cpu_sandbox` for the CPU
  and coding experiments) only when `T − B` exceeds the threshold; otherwise `none`. Its
  `injection_method` is the declared method (`worker_queue_blocker`: a competing task submitted
  ahead to a single-worker pool); other steps record `none`.
- `baseline` and `clean` steps are always `none`, because no contention was applied.
- `label_version` is the rules version plus the first 8 hex digits of a fingerprint of the
  validated rule values and the labeling code (`labels.py`, line endings normalized). A retuned
  threshold or a changed labeling rule produces a new version; comments, formatting, equivalent
  spellings such as `3` and `3.0`, and Windows line endings do not. The packaged label version
  is pinned in `test_dataset_labels.py`, so any change to the rules or `labels.py` fails CI
  until the PR updates the pin, and a change that can alter labels also bumps `version` (which
  the evaluation contract pins).
- A step's condition comes from its position in the run result (`baseline.steps`, `clean`,
  `contended`), and its `step_id` must agree; a renamed step fails instead of changing role.
- Steps must run one after another in that order, with no overlapping windows, and every step
  must report the same nonblank output `checksum`. Steps may touch (one finishing at the
  nanosecond the next is submitted). A baseline overlapping contention would bias
  the reference, and a step that did different work explains its own slowdown; the producer's
  `same_workload_output` check covers only clean against contended.
- Runs with unknown conditions, unknown or mixed kinds, repeated step IDs, fewer than two
  baseline steps, other than exactly one clean and one contended step, or any duration that
  is not a finite positive number (NaN, infinity, zero, booleans, or non-numeric) fail
  labeling instead of being guessed. Mixed contention is not defined in `labels-v1.1`; it is
  defined in `labels-v2` (see [Replay labels](#replay-labels-labels-v2)), which labels the
  agent replay rows of `steps-v1.3`.
  Flattening always yields exactly one clean and one contended row per run, because the
  ingestion contract has one of each, so that check only guards direct callers of
  `label_rows` and changes no label the pipeline produces.
- A run that failed `same_workload_output` did different work under contention, so its
  slowdown is not attributable and the run is rejected from the dataset with that reason. Other failed checks are recorded in
  `failed_checks` but do not block labels: dropping runs because the rule disagreed would select
  the dataset by the rule's own answer.
- Rule files must have exactly the expected keys and finite numbers; NaN, infinity, booleans,
  misspelled or unknown keys, and invalid TOML are rejected before any labeling runs.

`label_basis` records why each row got its label:

| `label_basis` | Meaning |
|---|---|
| `baseline_reference` | Baseline step used to compute B |
| `clean_within_noise` | Clean control within the noise threshold |
| `clean_exceeded_noise` | Clean control slower than the threshold; a data-quality signal, still `none` |
| `contention_exceeded_threshold` | Contention applied and the slowdown exceeded the threshold |
| `contention_below_threshold` | Contention applied but the slowdown stayed within noise, so `none` |

### Rule baseline

| Column | Type | Description |
|---|---|---|
| `rule_prediction` | string, nullable | Resource named by the threshold rule (the `resource` field in run results); null where the evidence has no rule output |
| `rule_version` | string, nullable | Version of the rule that produced it |

### Lineage

| Column | Type | Description |
|---|---|---|
| `condition` | string | Experiment condition from the step's position: `baseline`, `clean`, or `contended` |
| `workload` | string | Human-readable workload description |
| `injection_method` | string | How contention was applied to the step (`worker_queue_blocker`), or `none` |
| `agent_model` | string, nullable | Model that invoked the tool in LLM runs, such as `qwen3:1.7b`; null otherwise. Distinguishes LLM-driven coding runs, which share `kind` with direct coding runs |
| `run_passed` | bool | Whether every experiment check passed |
| `failed_checks` | string, nullable | Comma-separated names of failed experiment checks, in alphabetical order |
| `telemetry_status` | string | Run telemetry: `present`, `empty`, `missing` (no samples file), `no_overlap` (samples exist but none fall inside any step), or `unaligned` (a `step-features-v1` status: samples with no clock mapping to the steps) |
| `sampling_interval_seconds` | float, nullable | Interval the run's sampler declared in its step telemetry (0.25 s for the current worker); null when not recorded. A declared value that is not a finite positive number, or clean and contended values that disagree, rejects the run |
| `measured_sampling_interval_seconds` | float, nullable | Median gap between the run's samples. Compare with the declared interval to spot sampler drift or bursts; never used for coverage |
| `baseline_mean_seconds` | float | Clean baseline mean duration B used for the regression label |
| `noise_threshold_seconds` | float | Run-specific slowdown threshold derived from the frozen rules |
| `label_basis` | string | Why the step received its label; see the table above and the `labels-v2` bases |
| `label_version` | string | Labeling rules version plus fingerprint, for example `labels-v1.1+1a2b3c4d` |
| `schema_version` | string | Dataset schema version the row was built with (`steps-v1.4`) |
| `dataset_version` | string | Dataset release this row belongs to |
| `source_sha256` | string | SHA-256 of the run's results and its samples as received, before contract normalization, serialized as canonical JSON (sorted keys, samples ordered by timestamp, then by content). Any change to a value produces a new hash; key order, sample order, and whitespace do not |
| `feature_version` | string | Feature definition the row's feature values follow: `steps-v1.2` for run rows, `step-features-v2` for replay rows (`step-features-v1` in `steps-v1.3`). They use different windows and inputs |
| `replay_role` | string, nullable | Replay role: `baseline`, `contended`, or `clean_control`; null on run rows |
| `replay_condition` | string, nullable | Injected replay condition: `clean`, `cpu`, `inference`, `retrieval`, or `mixed`; null on run rows |
| `control_exceeded_noise` | bool, nullable | Whether the clean control exceeded noise on this step; null on run rows and when no usable control exists |
| `configuration_sha256` | string, nullable | Digest of the replay's registered configuration; null on run rows |

## Leakage rules

- `step_id`, `condition`, `rule_prediction`, `baseline_mean_seconds`, `label_basis`,
  `injection_method`, `run_passed`, `failed_checks`, `replay_role`, `replay_condition`,
  `replay_index`, `control_exceeded_noise`, and `experiment` are never features.
- Injector configuration and logs are used for labeling only.
- All clean and contended replays of a task stay in the same split.
- Preprocessing is fitted on the training split only.
- The split stage runs the contract's single-feature leakage check on the training split before
  any evaluation (see [Splits](#splits)).

## Slices and bias

`make slice-dataset` slices the newest release, with its newest split when one exists
(`pipelines/data/src/agentwatch_data/slices.py`, method `slices-v2`), and writes
`.data/reports/<release>/slices.json` and a readable `slices.md`. The report is derived from the
release, so it lives outside the versioned stores.

- **Slices.** The dataset has no demographic attributes. It is sliced by the attributes along
  which the data or a model could be skewed: `task_id`, `kind`, `label_resource`, `condition`,
  `injection_method`, `agent_model`, `source`, `telemetry_status`, and the availability of PSI
  (`cpu_pressure_available`) and cgroup readings (`cgroup_available`), plus `feature_version`
  and `replay_condition` when the release has them: 12 attributes for a `steps-v1.3` release,
  10 for a `steps-v1.2` release, whose missing columns are omitted rather than filled in.
  Availability is not the host platform: Linux hosts can lack cgroup readings too. A split is
  read by its own group key (`task_id` or `task_group`).
- **Per slice:** rows, runs, share of the release, label balance, positive (non-`none`) rate,
  how often each nullable reading is missing (missing is never counted as zero), rows per split
  (train, validation, test, excluded, unassigned), and agreement with the rule baseline. Rule
  agreement is not a model evaluation: on CPU-only data the label is the rule's prediction.
- **Flags, against thresholds declared 2026-10-26 before any model is evaluated:**
  - under-represented: fewer than 30 rows or under 5% of the release;
  - single class: every row of the slice has one label;
  - positive-rate gap above 20 points between values of one attribute;
  - missing-readings gap above 20 points between values of one attribute, per reading;
  - absent from the train or test split while that split has rows.

  `condition`, `injection_method` and `replay_condition` decide the label by design, so they
  are not checked for single-class slices or label-rate gaps. They also split the rows as the
  label does, so their missing-readings gaps are reported once, under `label_resource`. An
  availability flag is not compared with its own reading.
- **Mitigation.** Each flag carries its mitigation, and each attribute carries balancing
  weights (`total / (values × slice rows)`) that give every value the same total weight for
  re-weighted training.

### Findings on `steps-v1.2+5954f97ef8b2`

The slice report for `steps-v1.3+aafae73eb211` has not been generated and reviewed yet; the
findings below are for the earlier release.

The shared release (350 rows, 50 runs) raises 17 flags. To reproduce, unzip
`data/shared/agentwatch-dataset-steps-v1.2-5954f97ef8b2.zip` and run
`uv run --package agentwatch-data python -m agentwatch_data.slices --release <unzipped>/data/datasets/steps-v1.2+5954f97ef8b2 --newest-split`.
The main ones:

| Bias | Evidence | Effect |
|---|---|---|
| Task and kind confounded with the split | Train holds only the CPU task (175 rows), test only the coding task (175); validation is empty | A model would be trained on one workload and tested on another; per-slice evaluation is impossible |
| Missing readings track the label | Negatives miss `telemetry_coverage` on 48% of rows and `cgroup_throttled_usec_delta` on 62%; positives miss neither | A model can learn "reading missing → no contention", a shortcut, not a resource signal |
| Missing readings track the workload | `telemetry_coverage` missing on 81% of CPU rows, 1% of coding rows; cgroup delta on 85% vs 21% | Errors would concentrate on the CPU workload |
| Platform slices with one class | All 186 rows without cgroup readings and all 32 without PSI are `none`; positive rate 0% vs 30.5% by cgroup availability | Hosts without cgroup readings never show contention, so a model cannot be judged there. At least 154 of the 186 rows have PSI readings, which only Linux produces, so this is not only macOS |
| Class imbalance | 50 `cpu_sandbox` rows (14.3%) against 300 `none` | Balancing weights: 3.5 for `cpu_sandbox`, 0.583 for `none` |

### What was done, and the trade-offs

1. **Detection runs on every release** and its thresholds are fixed; they are not tuned to
   clear a flag.
2. **Evaluation is blocked on this split.** The leakage check already blocks it (six features
   separate the classes above AUC 0.98, including `cgroup_available`), and `load_split` refuses
   a blocked split, so no biased evaluation can be reported from it.
3. **Re-weighting is prepared, not applied.** The balancing weights are in the report for model
   training to use. No model exists yet, so there is no overall-performance trade-off to
   measure; re-weighting raises variance on the small positive class, and that cost is to be
   reported when it is applied.
4. **Collection is the real fix** (data pipeline plan, step 10): real `task_id`s with more tasks
   per kind so every slice reaches train and test, contended runs on hosts with and without
   cgroups, and Linux collection where PSI and cgroup readings exist.
5. **Model-level slicing** (Fairlearn's `MetricFrame` per slice on the frozen test split, with a
   largest acceptable gap declared before evaluation) belongs to model evaluation once a model
   and a non-empty training split exist.

## Known limitations

- CPU and coding data covers one fixed task per kind and two classes; agent replays cover two
  tasks (`fix-mean-empty`, `fix-window-count`) recorded on one host with one model.
- **Labels were trivially predictable on the CPU and coding data.** With only the CPU queue experiment, the
  contention directly creates queue waiting: on 7 real runs (49 rows), `label_resource` equals
  `rule_prediction` on every row, and `queue_fraction` alone separates the classes (lowest
  positive 0.847, highest negative 0.003). On those rows any model looks near-perfect and
  model-versus-rule comparisons carry no information; the agent replays add inference,
  retrieval and mixed contention. The split stage runs a leakage check before any evaluation.
- **Clean controls sometimes exceed the noise threshold** (`clean_exceeded_noise`): 2 of 7 real
  runs recorded on 2026-10-08 (+0.047 s and +0.035 s against thresholds near 0.02 s) and 0 of 7
  recorded on 2026-10-09. In `steps-v1.3+aafae73eb211`, 82 of 1,724 replay clean-control steps
  and 7 of the 50 CPU and coding clean steps are `clean_exceeded_noise`. The rate varies between collections, so it is reported per release
  and never tuned away.
- **Telemetry is sparse for short steps.** The worker samples every 250 ms while many steps last
  0.2–0.5 s, so 20 of 42 rows in six real runs had 0–1 samples. `telemetry_coverage` exposes
  this; faster sampling belongs to the worker.
- `task_id` is an interim placeholder (`kind:workload:iterations`): one project at different
  work sizes becomes several tasks, so a grouped split cannot yet guarantee unseen tasks from
  it. Agent replays carry their real task name and `task_group`.
- Hardware telemetry is unavailable on macOS hosts.
- Experiment labels are operational proxies and still need natural-overload validation.
- **Step-type spillover.** `labels-v2` names the contention that was applied, not the step's
  type. The CPU injector also slows model calls (CPU load slows the model server), and the
  retrieval flood slows every runner thread, so a step of another type can carry the label.
  `step_type` stays on each row so evaluation can report each class by step type.
- **Only two agent tasks exist** (`fix-mean-empty-r1`, `fix-window-count-r1`), so the
  `split-v2` validation split is empty and training is one task group. `split-v2` sends every
  CPU and coding row to test with `fix-window-count` (see
  [Frozen split assignment](#frozen-split-assignment-split-v2)).
- **Replay telemetry is mostly null.** Only 427 of 5,603 replay rows have telemetry `present`
  (all tool steps); model calls and retrievals are `empty` and most tool steps `no_overlap`
  (see [Missingness per feature version](#missingness-per-feature-version)). Replay rows carry
  mostly timing features, and `step-features-v1` has no GPU, inference-server or retrieval
  reading.
- **Replay timings under contention are features, and they nearly separate the classes.** The
  `steps-v1.3` split's leakage check passed with a maximum training AUC of 0.974242
  (`queue_seconds`, `retrieval`) against the 0.98 bound, and the design-encoding report shows
  timings partly encode contended versus clean replays (highest AUC 0.685579). Both are
  recorded in every `split-v2` file.
- **Real step names and types.** Real replays use step IDs such as `model-call-2`,
  `tool-1-search_docs` and `verify-tests`, and step types `model_call`, `tool` and `retrieval`;
  the synthetic test fixture uses `tool-call-1` and `model_call`/`tool_call`. Tool names can
  contain words like `search`, so `step_id` stays a non-feature (`LEAKY_COLUMNS`).
- **Some evidence produces no rows.** 8 `fix-window-count` experiments failed `stable_baseline`
  and the step `tool-2-rejected` never has two usable baselines, so it is never labeled (see
  [Rows](#rows)).


### Replay identity checks (2026-11-10)

Builds reject all experiments sharing a replay run UUID, including renamed copies
and manifests from partial and final snapshots. Curation refuses a new entry if any
of its replay run UUIDs already belongs to a stored experiment. Existing evidence
and published releases are never rewritten. Publication uses the store's hidden
`.replay-publication-lock` directory; a concurrent writer fails with a retry message.
After an interrupted writer, verify that no curation process is active before removing
that empty lock directory and retrying. Hidden staging directories are not evidence.
The current evidence filename contract supports replay indices 00–99; larger
experiments are refused rather than partially stored.

Non-blocking follow-ups from the D03 review remain: the row source fingerprint does
not include injection logs; replay journal registration payloads need stricter plan
identity checks; and the v1.2 frozen-schema quality-gate fixture should be restored.
These require separate regression work and, where row derivation changes, a new
immutable release. They do not change the frozen release described above.
