# Live lifecycle ingestion (B01)

The worker serves `live-contracts-v1` at `http://127.0.0.1:8090/v1/live/runs`.
The Team Planner records owner-reported three-team acceptance of C01 on October 13, 2026.
The [shared record contract](shared-event-contracts.md) defines identity, clocks and evidence;
[live OpenAPI](../api/openapi/live.json) defines request/response shapes. Python producer
models/client live in `agentwatch_sdk`; generated TypeScript types are exported by
`@agentwatch/sdk`. Existing `/v1/runs` imports, history and downloads remain separate.

## Transport and producer flow

Every route below needs `Authorization: Bearer <token>`: an SDK key (`aw_live_...`) or a member
session records and reads the runs of its own enterprise, and a platform principal reads all
runs or one enterprise's. A run of another enterprise is `404`, exactly like an unknown UUID.
An absent credential is `401` in the default `required` mode and the platform service in `open`
mode (local development only; the worker refuses to start in `open` mode when the database holds
an enterprise account unless `AGENTWATCH_ALLOW_OPEN_WITH_ENTERPRISES=1`). A run's policy view
(`GET /v1/live/runs/{UUID}/policy`) returns `operator`, `reason` and `request_id` as `null` to
members and SDK keys and in full to platform principals. Principals, modes, the route access table and the
per-enterprise `request_id` rule are in
[ingestion-api](ingestion-api.md#authentication-and-tenancy).

1. `POST /v1/live/runs` with a retained `request_id`, `task_id`, lowercase SHA-256
   `configuration_digest`, unique `clock_ids` and resource/service registrations. The digest
   identifies configuration; the service cannot verify the underlying inputs. Resources are
   immutable IDs for actual measurement/process lifetimes. Retain the server-created UUID
   for subsequent requests. Exact creation retries return that UUID (`200`, `created: false`);
   new creations return `201`.

   Optional `sampling_interval_seconds` declares the producer's configured resource-sampling
   interval in seconds: at least `1e-9` (1 ns) and finite in both seconds and nanoseconds,
   exactly the range live feature computation accepts; other values return `422`. The agent
   runner sends its configured value. Live step features (`agentwatch_features.live`) judge
   `telemetry_coverage` against this declaration; when it is absent or null, coverage stays
   null (a missing model input) rather than being computed from an assumed default. An
   undeclared interval is omitted from the stored registration, so retrying a registration
   created before the field existed stays an exact retry; reusing a `request_id` with a
   different (or newly declared) interval returns `409`.

   Optional `model` labels the model the producer ran: 1 to 128 characters with a non-blank
   character and no control, format, line-separator or unassigned characters, otherwise `422`.
   The agent runner sends its configured model name; the SDK and worker never guess one, so a
   run registered without it has no model recorded. Like the interval, an unset label is omitted
   from the stored registration, so retrying a registration created before the field existed
   stays an exact retry; reusing a `request_id` with a different (or newly declared) `model`
   returns `409`. The label is the producer's claim, not a verified model identity. The web Home
   groups an enterprise's runs by it and lists runs without one as "No model recorded" (see the
   [operator runbook](enterprise-accounts.md#enterprise-home)). Registration
   bodies are strict, so a worker that predates the field answers `422` to a registration that
   carries it (the agent runner always sends its model name): upgrade the worker before its
   producers.
2. `POST /v1/live/runs/{UUID}/state` with a retained `change_id`, `expected_revision`, `state`
   and explicit nullable `reason`. Revision zero starts queued. Allowed transitions are
   queued → running → completed/failed/cancelled, or queued → failed/cancelled. Failure and
   cancellation require a redacted reason; other states require null. Exact retries return
   their original revision, even after later transitions. Different content or a stale
   revision returns `409`; refresh before issuing a new command.
3. `POST /v1/live/runs/{UUID}/records` with `{"records": [...]}` containing StepEvent and/or
   ResourceSample. Run/task/clock/resource/service must match registration. The batch is
   atomic: one invalid record or identity conflict rolls back all additions. Record UUIDs
   share one namespace across record types within a run. Since migration `0007` they are
   unique per run, so the same UUID in another run, even of the same enterprise, is a separate
   record (before `0007` it was `409`).
4. Poll `GET /v1/live/runs/{UUID}?after=0&limit=256` for current run/validated step states,
   derived timings, closure/change history, gaps and a bounded record page. Drain pages using
   `next_cursor`; retain the largest received record `sequence` for later polls, including
   the final page when `next_cursor` is null. `after` filters immutable arrivals, not changes
   to disposition. Always consume the full `steps` and `gaps` snapshot: older pending records
   can become applied/expired without a new arrival. Reconnect with the selected UUID/cursor.
5. `GET /v1/live/runs?limit=50&before=...` lists live registrations and current run states.
   Optional `q`, repeated `state` and `include_counts=true` search and count the whole history
   in the caller's scope; see [ingestion API](ingestion-api.md#searching-the-live-run-list).
   History cursors decrease; record cursors increase. A missing selected live UUID is `404`.
   Both cursor parameters are bounded by PostgreSQL's signed bigint maximum (`2**63 - 1`);
   out-of-range cursors return `422` and the SDK rejects them before sending a request.

The integration transport is polling, not SSE/WebSocket delivery. Producer instrumentation
is an A02 follow-up; the dashboard's live consumer (F02) now polls the live read API. Poll
intervals are caller choices; B01 makes no live-latency or instrumentation-overhead claim.

`GET /v1/live/runs/counts` (2026-12-02) counts every run in the caller's read scope, the same
scope as the list (members and SDK keys their own enterprise; platform principals everything,
or one enterprise or `unassigned` with `?enterprise=`), by stored state: `total`, `queued`,
`running`, `completed`, `failed` and `cancelled`, with the oldest and newest `created_at`
(`first_created_at`, `last_created_at`, null only when `total` is 0). It is one aggregate
statement over `live_runs`, not a page, and is bounded by the same 5 s statement timeout; the
enterprise Home uses it for all-time totals beside its newest-50 page.

## Bounds, retries and gaps

| Bound | Limit |
| --- | --- |
| Raw live write body, including chunked requests | 1 MiB; 10 seconds to receive |
| Records per batch/page | 1–256 |
| Live history page | 1–100 runs |
| Registered resources/clock domains | Up to 64 each; at least one clock |
| Steps / retained records per run | 1,000 / 100,000 |
| Pending records per run | 256 after applying contiguous prefixes |
| Step revision | Integer 0–1023 |
| Pending expiry | 300 seconds from server receipt |
| Database connect / lock / statement timeout | 3 / 3 / 5 seconds |

Sequences start at queued revision zero. Only a contiguous validated prefix becomes the
step state. Future revisions are acknowledged `pending` with the missing sequence; retry
missing records using original UUIDs/content. A UUID with different content, an occupied
step revision, or a repeated sample key occupied by another UUID is `409`. Sample keys are
resource/service/clock/metric/tick within the run. JSON comparison ignores object key order;
equivalent timezone offsets normalize to UTC.
Numeric retry comparison uses PostgreSQL JSONB equality, preserving exact retries of large
finite floating-point readings even when JSONB renders their stored form as an integer.

Individually impossible events (including unstarted revision-two terminal events) return
`422` before storage. Every adjacent stored revision is checked even without a queued prefix;
an arriving record that contradicts existing step identity/timing/state returns `409` and
rolls back its whole batch. The previously accepted record remains immutable. If an older
server already retained an impossible pending history, close that run as failed and create
a new run; do not edit or delete the original evidence to obtain a successful lifecycle.

Expiry is evaluated transactionally on reads/writes of that run. Expired records remain
retained with a durable gap indicator. Filling earlier gaps never revives expired evidence;
retries report `expired`. Explicitly fail the run and start another when evidence cannot be
recovered. No timer fabricates completion. Parents must exist in the same batch or already
be known; cycles/self-parenting are rejected. Step identity, submission/domain and recorded
start ticks are checked even on pending evidence. Completed steps cannot receive new revisions;
exact retries remain valid. Completed runs cannot receive new step events; registered late
samples are permitted.

Errors: `401` absent, malformed, unknown, revoked or expired credential, `403` a principal the
route does not allow or one whose enterprise is suspended, `404` unknown run or one outside the
caller's enterprise, `400` unparseable body/invalid Content-Length, `413` body size, `408` body
timeout, `422` invalid/unsupported data or capacity bound, `409` identity/lifecycle conflict,
`503` database unavailable or lock/statement timeout, and `500` unexpected internal storage
failures. Oversized declared lengths are rejected before requesting a body/100 Continue; a chunked body
without a length is read only until it exceeds the cap, then refused with `413`. The body bounds
run before authentication, so an unauthenticated caller can receive `400`, `408` or `413`, and
malformed JSON can receive `422` before the credential is checked.
Compressed bodies are not decompressed. Large integer/deep nesting parser limits can produce
`400`; data parsed successfully but incompatible with the request envelope produces `422`.
NUL/unpaired-surrogate text and timestamps outside the UTC datetime range are rejected as
`422`, without misreporting a database outage. Validation responses omit supplied input.
`ErrorResponse.detail` is a string for semantic/HTTP errors or a list of validation issues;
OpenAPI and TypeScript declare both forms. Record registration errors include the batch index.
After uncertain transport outcomes retry only with retained identities/content. The Python
client bounds responses to 8 MiB and defaults to a 10-second **socket inactivity timeout**.
This is not a total request deadline: a continuously delivering peer can take longer.
Callers requiring a total deadline must enforce it in their orchestration. The client validates
known response fields and propagates transport/API errors without automatic retries.

## Terminal states, cancellation and measurements

A terminal step never closes its run. Run completion requires no unfinished steps or
pending/expired gaps. Failure/cancellation retains closure-time `unfinished_steps`, unchanged
by late evidence. Known unfinished steps can receive late evidence after failed/cancelled
closure; new steps cannot be created there.

Cancellation persists `cleanup_requested: true` in the selected run snapshot. Producers must
poll, stop their designated work, release resources and emit actual terminal step evidence.
The service does not execute producer commands or terminate processes. `cleanup_confirmed`
remains null: cancellation receipt proves no cleanup. Isolation/cleanup enforcement is A03.

Ticks are relative monotonic nanoseconds in registered domains, within JavaScript's safe
integer range. Derived seconds use compatible ticks. Queue delay, execution wall time and
process CPU time remain distinct. Unstarted failed/cancelled steps have null queue/execution/CPU
and a total notification duration. Zero-duration steps have null queue fraction.

The metric registry (`METRICS` in `agentwatch_sdk.live`) accepts:

| Metric | Class | Unit, bounds | Meaning |
| --- | --- | --- | --- |
| `cpu.psi.some.avg10.v1` | `cpu_sandbox` | percent 0–100 | Host CPU PSI `some avg10` gauge |
| `cpu.cgroup.throttled_usec.v1` | `cpu_sandbox` | microseconds ≥ 0 | Cumulative cgroup throttling counter |
| `cpu.psi.some.total_usec.v1` | `cpu_sandbox` | microseconds ≥ 0 | Cumulative host PSI `some` stall time |
| `cpu.cgroup.usage_usec.v1` | `cpu_sandbox` | microseconds ≥ 0 | Cumulative CPU time of the producer's cgroup |
| `cpu.cgroup.psi.some.total_usec.v1` | `cpu_sandbox` | microseconds ≥ 0 | Cumulative PSI `some` stall time of that cgroup |
| `gpu.nvml.utilization.gpu.v1` | `inference` | percent 0–100 | Share of NVML's sample period with a kernel running |
| `gpu.nvml.utilization.memory.v1` | `inference` | percent 0–100 | Share of NVML's sample period with device memory busy |
| `gpu.nvml.memory.used_bytes.v1` | `inference` | bytes ≥ 0 | Device memory in use by every process |
| `gpu.nvml.power.usage_watts.v1` | `inference` | watts ≥ 0 | Device power draw gauge |
| `gpu.nvml.clock.sm_mhz.v1` | `inference` | megahertz ≥ 0 | Current SM clock |
| `inference.vllm.requests_running.v1` | `inference` | requests ≥ 0 | vLLM requests in the engine's batch |
| `inference.vllm.requests_waiting.v1` | `inference` | requests ≥ 0 | vLLM requests waiting in its queue |
| `inference.vllm.kv_cache_usage.v1` | `inference` | fraction 0–1 | Share of vLLM's KV-cache blocks in use |
| `inference.vllm.request_<phase>.seconds_total.v1` | `inference` | seconds ≥ 0 | Cumulative `queue`, `prefill`, `decode` or `e2e` time of finished requests |
| `inference.vllm.request_<phase>.requests_total.v1` | `inference` | requests ≥ 0 | Finished requests counted by the matching sum |
| `inference.vllm.first_token.seconds_total.v1`, `….requests_total.v1` | `inference` | seconds, requests ≥ 0 | Cumulative time to first token, and its count |
| `inference.vllm.preemptions_total.v1` | `inference` | preemptions ≥ 0 | Cumulative engine preemptions |
| `inference.vllm.prompt_tokens_total.v1`, `….generation_tokens_total.v1` | `inference` | tokens ≥ 0 | Cumulative prompt and generated tokens |
| `gpu.dcgm.utilization.gpu.v1`, `gpu.dcgm.utilization.mem_copy.v1` | `inference` | percent 0–100 | DCGM device utilization and memory-copy utilization |
| `gpu.dcgm.energy.total_mj.v1` | `inference` | millijoules ≥ 0 | Cumulative device energy since boot |
| `gpu.dcgm.temperature.gpu_c.v1` | `inference` | celsius ≥ 0 | GPU temperature |
| `gpu.dcgm.prof.{sm_active,sm_occupancy,tensor_active,dram_active}.v1` | `inference` | fraction 0–1 | DCGM profiling ratios, where the device supports them |
| `gpu.gpm.{graphics_active,sm_util,sm_occupancy,tensor_active,dram_bw_util,fp32_util,fp16_util}.v1` | `inference` | percent 0–100 | NVML GPM activity over the Windows-side exporter's latest window |
| `gpu.gpm.pcie_tx.v1`, `gpu.gpm.pcie_rx.v1` | `inference` | mebibytes_per_second ≥ 0 | PCIe throughput over that window |
| `inference.server_cgroup.cpu.psi.some.total_usec.v1`, `….psi.full.total_usec.v1` | `inference` | microseconds ≥ 0 | Cumulative PSI `some` and `full` stall time of the model server container's own cgroup, read at each model call's edges |
| `inference.server_cgroup.read_seconds.v1` | `inference` | seconds ≥ 0 | How long that edge reading's read took, between the ticks around it |

The three cumulative CPU counters (A04, [ADR 0005](adr/0005-cpu-counters-retrieval-timing-and-step-correlation.md))
measure a window by their increase across it; any decrease is a reset with no delta. Host PSI
covers the whole kernel (in WSL2 the whole VM, including Docker) and the cgroup counters cover
the producer's whole cgroup, so none is step-exclusive. GPU entries (A04,
[ADR 0003](adr/0003-gpu-and-inference-measurement.md)) are whole-device
NVML gauges, never per process, and NVML utilization cannot resolve activity shorter than its
own period or establish saturation. vLLM entries (M2,
[ADR 0007](adr/0007-vllm-request-traces-and-server-metrics.md)) describe the whole server for
the run's served model: the cumulative ones sum every finished request, so a window's increase
covers all requests completed in it, not one step's own wait, which comes from vLLM's request
span in local evidence. DCGM entries are whole-device and sit on their own `nvidia-dcgm`
resource; on the GPU laptop the profiling ratios are always `unavailable`. GPM entries (M2,
[ADR 0008](adr/0008-windows-gpm-exporter-for-wsl2.md)) are the same kind of activity read on the
Windows host for WSL2 runs, on their own `nvidia-nvml-gpm` resource; each describes the
exporter's latest window, ending before the sample's tick, and a window is never sent twice.
Model server cgroup entries (agent-runner-v6,
[ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)) are not sampled on the
cadence: the runner reads them just before each model call starts and just after it ends, on
the call's own inference resource, at the midpoint tick of each read, with the read's duration,
so their increase between a call's two readings covers that call; they include any competing
request the server handled. New signals (for
example retrieval) need new versioned names; a definition never changes meaning in place. The change is additive, but an older
service refuses metrics it does not define, and **every** agent `run` sends all of them
(the model server cgroup entries only with a cgroup reader configured): it
always registers the GPU and reports it as `unsupported` where NVML is missing (macOS,
CPU-only hosts), and a CPU counter a host lacks as `unsupported` or `unavailable`. Deploy the
service first; a runner reporting to an older service ends every run with refused records
(exit 5). With 10 records per round, the longest `--run-timeout` the per-run sample budget
allows at 250 ms is 2,000 s on every host (4,000 s for the CPU-only `overhead` protocol). A vLLM
run adds 16 records per round (769 s), and DCGM 8 more (588 s with both). All five availability
states survive history; absent readings never become measured zero. B02 alignment, deltas and
coverage are defined in [shared step features](step-features.md); `step-features-v1` reads only
`cpu.psi.some.avg10.v1` and `cpu.cgroup.throttled_usec.v1`, so the GPU readings and the newer
CPU counters need a new feature version. No predictions or host-saturation diagnosis are
produced here; [Attribution](#attribution) serves step verdicts and model predictions.

### Optional step timings (agent-runner-v8)

A terminal StepEvent of an executed step (a start tick and state `completed`, `failed` or
`cancelled`) may carry one optional timing object, chosen by its step type
([ADR 0024](adr/0024-live-step-timings.md)). Each object is strict: every key is present, and
a value the runner or model server did not report is `null`, never 0. Seconds are finite and
at least 0, counts are whole numbers from 0 to 2^53 − 1, and ticks are on the step's clock.

| Field | Step type | Keys |
| --- | --- | --- |
| `model_call_timing` | `model_call` | `prompt_tokens`, `output_tokens`; `prompt_eval_seconds`, `output_eval_seconds`, `server_load_seconds`, `server_total_seconds` (the server's own report); `server_unattributed_seconds` (server total minus load, prompt and output evaluation); `client_wall_seconds` (the runner's wall time around the request); `client_outside_server_seconds` (that wall minus the server total); `request_tick_ns` (when the request was sent, within the step's execution); `time_to_first_output_seconds`, `time_to_last_chunk_seconds` (runner-clock offsets from the request) |
| `test_run_timing` | `tool` | `subprocess_wall_seconds` (the runner's wall time around the test subprocess); `reported_test_seconds` (the elapsed time unittest printed, `Ran N tests in Xs`) |
| `retrieval_timing` | `retrieval` | `service_wall_seconds`, `service_thread_cpu_seconds` (the search alone) |

Server values come from Ollama's response; the vLLM backend reports its breakdown only after
the run, from trace spans, and its usage counts the whole prompt rather than the tokens the
server evaluated, so its server values and token counts are `null` here (the usage stays in
the run evidence). The two differences are estimates across the runner's and the server's
clocks; one below zero within the request timing's 1 µs tolerance (rounding, reported as
consistent) is 0, and one further below is `null` (inconsistent), not clamped. When the run
stopped waiting for a request (its time limit), `client_wall_seconds` and
`time_to_last_chunk_seconds` are `null`: the request may still have been running. Time to first
output includes the server's queue and prefill and the network. None of these is a measured
queue delay.

A timing on a non-terminal or unexecuted event, on another step type, with a request tick
outside the step's execution, or with a missing, extra or malformed key returns `422`, and the
whole batch is rolled back. The fields are part of the record: an exact retry is idempotent,
and the same `event_id` with another timing (or without it) returns `409`. An event without a
timing is stored and returned exactly as before; payloads are JSONB, so no migration was
needed and existing history reads unchanged. Responses add the fields only where present. As
with new metrics, an older service refuses events that carry them (strict bodies, `422`):
deploy the service before agent-runner-v8 producers. `agentwatch_sdk.evidence_timings` builds
the objects from the runner's evidence records; the same mapping can fill them from the
evidence of runs recorded earlier: the opt-in `steps-v1.7` build backfills them that way
(`agentwatch_data.timing_backfill`, [ADR 0025](adr/0025-step-features-v5-live-step-timings.md)).

## Attribution

B03 serves one attribution per terminal step of a live run
([attribution OpenAPI](../api/openapi/attribution.json); `AttributionPage`, `AttributionItem`
and `ModelStatusView` in `agentwatch_sdk.attribution` and `@agentwatch/sdk`). The prediction
semantics follow the [model serving contract](model-serving-contract.md); configuration, model
states and the latency measurement are in [attribution serving](attribution-serving.md).

- `GET /v1/live/runs/{UUID}/attributions?after=0&limit=50` returns `run_id`, the serving
  `model` status, `attributions` oldest first and `next_cursor`. `after` is the largest
  `sequence` already received (0 to `2**63 - 1`); `limit` is 1–256, default 50. `next_cursor`
  is set only when more rows exist: drain with it, then keep polling with the largest
  `sequence` received. Out-of-range values return `422`. A run's rows commit in `sequence`
  order (its inserts are serialized), so that cursor never skips a row.
- `GET /v1/live/attribution/model` returns the same `model` object on its own; it is platform-only.
- `POST /v1/live/drift` (platform-only) counts the serving model's live feature rows into bins
  the caller sends, for
  [model drift monitoring](superpowers/specs/2026-12-07-model-drift-monitoring-design.md). The
  body holds `feature_version`, `window_hours` (1-168), `max_runs` (1-500) and 1-80 `features`,
  each a `numeric` feature with up to 64 strictly increasing `edges` or a `category` feature with
  up to 64 `categories`. The worker reads at most `max_runs` runs closed within the window (the
  database clock; a run's close time is its `updated_at`), newest first, without locking them,
  and returns per feature `counts` (`len(edges) + 1` bins, a value equal to an edge in the lower
  bin; `len(categories) + 1` with the last for unseen values, keyed by `str(value)`) and
  `missing`. A missing, NaN, non-finite or non-numeric reading of a numeric feature is counted in
  `missing`, never in a bin.
  - Only `completed` steps are counted (`steps` and every count): the model scores completed
    steps only, so failed and cancelled steps are not the population a reference describes. A
    closed run with no completed step returns zero counts, not an error.
  - The response also has `runs`, `skipped_runs` (closed runs whose evidence could not become
    feature rows, or that vanished before they were read), `steps`, `truncated`, `truncated_by`,
    `serving_key` and the model `identity`. `truncated` is true when the newest closed runs were
    read but not all of them: `truncated_by` is `max_runs` (more closed runs than asked for) or
    `deadline` (the read stopped after 20 seconds of wall time, checked before each run; the
    counts cover the runs read), and is null otherwise.
  - A closed run's `updated_at` moves when a late resource sample arrives, so such a run can
    re-enter a later window. Model inputs no live code measures (`workload_iterations`,
    `tests_per_step`, `worker_capacity`) come back entirely in `missing`.
  - A `feature_version` other than the served one, or no served model, is `409`; a feature that
    is no input of the served version, `422`. The worker holds no reference and computes no PSI
    or threshold.
- Attribution pages follow run scope: a member or key reads the attributions of its own
  enterprise's runs and a foreign UUID is `404`, with no attribution work done for it. The
  per-run `model` object and learned-model readings in those pages are visible to the run's own
  enterprise; the model status route (and any future promotion or audit route) is platform-only.

An unknown UUID returns `404` (`Live run not found`); the service never substitutes another
run. A run that exists but has no terminal step returns `200` with an empty `attributions`
list. Both differ from model unavailability, which is reported in `model.state` beside the
rows. The transport is polling, as for the run snapshot, not SSE.

A row is attempted after the commit of a `POST .../records` batch that holds a terminal
`step_event`, and after a `POST .../state` that closes the run. That pass runs after the
response is sent: a database failure in it is logged (type and SQLSTATE only) and never
fails or rolls back the acknowledged ingest. Every attributions read first attributes the
run's terminal steps that lack a row for the current serving key, so a failed pass, or a
terminal event applied later by a non-terminal batch that fills its gap, is reconciled by
the next poll.

Rows are append-only and never rewritten. Each carries the `serving_key` (rules version plus
model state, reason and identity) that produced it. After the worker restarts with other
rules or another model pair, the next read appends rows for the new key beside the old ones;
a page can therefore hold rows of more than one key, and the current one is
`model.serving_key`. `model.feature_version` names the feature definition rows are written with
now: the served pair's, or `step-features-v2` when no pair is served; it is optional, and a
status without it (an older worker) means `step-features-v2`. `committed_at` (row written) and `step_terminal_received_at` (terminal
event received) are both database-clock times. A step's feature row is computed once; when a
later pass would compute a different one (a sample inside the step's window arriving late),
the stored row keeps its record and `evidence_changed` becomes `true`. Background passes run
after a batch holding a terminal step event and after a run closes. A read runs a pass only when
a terminal step lacks a row for the current serving key. Those passes compute features only for
the steps that lack a row, so a pass costs the steps it attributes, not the whole run. Once a
run is closed, a pass also audits the stored rows not yet audited (`evidence_audited`), so
`evidence_changed` is set at the run's close: a sample that arrives in a step's window before
then is not flagged earlier. The pass after the close does it, and if that pass fails or the
worker restarts first, the next read does; audited rows are never re-checked, so a settled run
costs a read two cheap queries. Only rows of the current serving key are audited; rows of a
superseded key keep the flag they had. Passes read the run's records without the run row lock,
so they never delay ingest. A step whose record cannot be built, whose evidence fails
validation, or whose prediction failed for a reason that may not repeat is logged by error type
and left pending, and the steps after it are still attributed; a pass that fails before a read
leaves the read returning the rows already stored. `evidence_changed` can turn `true` after its
row was served. The cursor returns each
row once, by `sequence`, so an incremental poller that keeps the largest `sequence` never sees
that change: only a re-read from `after=0` shows a row's current flag. A consumer that needs
the flag must re-read the run from `after=0` periodically (no change feed exists).

| `model.state` | Meaning |
| --- | --- |
| `not_configured` | No model pair is configured; rows carry the rules verdict and model outcome `unavailable`. |
| `load_failed` | The configured pair failed a load check, named in `reason`. |
| `not_promoted_refused` | The pair loaded but its promotion gates did not pass and serving it is not allowed; its `identity` is reported, nothing is predicted. |
| `ready_not_promoted` | That unpromoted pair is served because `AGENTWATCH_ALLOW_UNPROMOTED_MODEL` allows it; label its predictions not promoted. |
| `ready_promoted` | A pair whose gates passed is served. |

`identity` (versions, artifact hashes, temperature, abstention threshold, class order and
`blocks_promotion`) is set whenever a pair was loaded, including a refused one;
`not_promoted` is null when none was. Each `record` (typed as `AttributionRecord`, with
`RulesVerdictView` and `ModelPredictionView`; FastAPI validates every returned row against it)
holds `run_id`, `step_id`, `step_state`, `feature_version`, the stored
`feature_row`, `missing_inputs`, `telemetry_status`, `rules` (`version` and a `verdict`; the
rules never abstain and carry no confidence) and `model` (the serving labels, then
`outcome`). The model scores only `completed` steps: `outcome` is `predicted` or `abstained`
with calibrated probabilities, `confidence` and `abstention_threshold`; `not_scored_step_state`
for failed and cancelled steps; `unavailable` with a `reason` when no pair is served, a
prediction was not finite or the served pair raised on the step. An abstention is its own state with `predicted_class` null, never
`none`. `excess_fraction_estimate` is the regressor's estimated share of the step's duration
spent as excess waiting, not a measured queue delay; `queue_seconds` stays in the feature row.
`feature_row` is the `step-features-v1` FeatureRow ([shared step features](step-features.md));
the contract leaves it an untyped object.

The two `reason` fields differ. A status view's `reason` (`GET .../attribution/model` and a
page's `model`) is the load check code for `load_failed` and null in every other state,
`not_configured` and `not_promoted_refused` included. A record's `model.reason` is never null
when `outcome` is `unavailable`: it equals the state for `not_configured` and
`not_promoted_refused`, the same check code for `load_failed`, `non_finite_prediction` when
a served pair's prediction was not finite, and `prediction_failed` when the served pair rejected
that step's values (the rules verdict is still recorded). It is null for the other outcomes.

`missing_inputs` lists the model inputs passed as missing (NaN, never 0). Three are always
missing live, because no live feature measures them: `workload_iterations`, `tests_per_step`
and `worker_capacity`. Others are missing when their reading is, for example
`telemetry_coverage` for a run registered without `sampling_interval_seconds`. Show them beside
the prediction. A verdict or prediction attributes the resource a step likely waited on; it
does not establish a cause, so never describe it causally.

## Run analyses

Two read-only reports over the ended runs in the caller's read scope (2026-12-03), scoped exactly
like `GET /v1/live/runs` (members and SDK keys their own enterprise, whatever `?enterprise=`
says; platform principals everything, or one enterprise or `unassigned`). Contract:
`api/openapi/analysis.json` (TypeScript `packages/sdk-typescript/src/analysis.ts`, Python
`agentwatch_sdk.analysis`; `AgentWatchClient.slow_runs()` and `run_paths(task, model_server)`).
Implementation: `run_analysis.py` (calculations), `run_analysis_store.py` (statements),
`run_analysis_cache.py` (reuse) and `run_analysis_api.py` (routes) in
`services/worker/src/agentwatch_worker/`. Each report is read in one repeatable-read transaction
under the worker's 5 s statement timeout; no rows are locked or written, and no index or
migration was added (the statements are measured in the [project checklist](project-checklist.md)).

**Reuse** ([ADR 0018](adr/0018-run-analyses-reused-until-their-runs-change.md), 2026-12-03). The
worker keeps the newest report per endpoint, resolved read scope and query parameters, at most
128 per process (least recently used dropped first). Every request first reads the scope's
change marker (one statement over the scope's ended runs, a few milliseconds) and gets the kept
report only when the marker equals the one read with it; otherwise the report is recalculated.
The marker changes with a new ended run, a state change, records added to an ended run, a run
moved to or from the scope and a policy link added to an ended run; runs that have not ended
and step attributions are not read, so they change nothing. A row in another table that
references an ended run by foreign key only takes a key-share lock on the `live_runs` row, which
leaves its `xmin` alone, so it changes nothing either (`test_run_analysis_cache.py`). A failed
marker read fails the request (503) instead of serving the kept report, and a failed calculation
is never kept.
Reports are kept per worker process, so each process and each restart calculates its own.
`computed_at` (optional, absent from older workers) is the database time a report's data was
read; a reused report keeps it.

`GET /v1/live/analysis/slow-runs` groups the newest `completed` and `failed` runs by registered
`task_id` (exactly as registered), model server and limit setting. Cancelled runs are not read,
as in the paths report below. Only a group's completed runs set its baseline (2026-12-04,
review of #121): its median, 95th percentile, typical parts and typical estimate come from
them, so quick failures cannot lower the time the group's runs are judged against; completed
and failed runs are both judged against it.

- **Model server** is the distinct `service_id`s of the run's model calls, joined with `+`, or
  "not recorded" when it made none.
- **Limit setting** comes from the concurrency policy versions linked to the run (`No limit
  set`, `Limits turned off`, `Inference requests limited to 1`, `Limit changed while the run was
  open`), or null when none was linked; such a group says so and is in effect grouped by task and
  model server.
- **Run time** is the single top-level step's started-to-finished ticks (nanoseconds on the
  run's one monotonic clock; ticks on different clocks are never subtracted). **Parts**, from
  its direct children: `queue` (submitted to started, waiting for a runner slot), `model`,
  `tools`, `retrieval` (started to finished of those step types) and `other` (the rest of the run
  time), so the parts add up to the run time. Runs without one timed top-level step, with a child
  that has not ended or lacks ticks, with steps on several clocks or with overlapping children
  are counted in `untimed_runs` by reason and left out, never timed as zero.
- **Unusual** is slower than the 95th percentile (linear interpolation) of the group's
  completed runs and more than twice their median (`rule`: `percentile` 0.95,
  `median_multiple` 2, `min_group_runs` 20; named constants in `run_analysis.py`). Groups with
  fewer than 20 timed completed runs are not judged, however many failed; the first 20 are
  listed in `small_groups`. Each group gives `runs` (timed completed and failed runs) and
  `baseline_runs` (timed completed runs).
- Each slow run (at most 50, most extra seconds first) has its seconds, the sum of the
  completed runs' per-part medians as `typical_seconds`, each part against the completed runs'
  median part, and its slowest step against that step's median over the completed runs.
  `extra_by_part` sums the parts' extra seconds over every slow run.
- `estimated_model_queue` (per run and in total) is an **estimate** for vLLM runs whose resource
  samples recorded the server's `inference.vllm.request_queue.seconds_total.v1` and
  `inference.vllm.request_queue.requests_total.v1` counters on one resource and clock: the
  change in queue seconds per request over the run's samples, times the run's model calls,
  capped at its model time. The counters are server-wide, so runs open at the same time share
  it; it is reported beside the measured parts and never added to or subtracted from them. Its
  typical value needs 20 completed runs of the group with estimates. The counters only grow
  while the server runs, so a reading lower than the one before it (a server restart or reset
  inside the run's window) makes the run's estimate unavailable (null) rather than a wrong
  number.

`GET /v1/live/analysis/paths?task=&model_server=` lists up to 100 tasks with their passed
(ended `completed`) and failed (ended `failed`) run counts, comparable tasks (at least one of
each) first and then most failed runs. A live run records no separate task result; cancelled
runs are left out. With `task` it also compares that task's runs (with `model_server`, only runs
on that server; `server_outcomes` counts each server):

- A run's **path** is its steps under the top-level step other than model calls, in submission
  order, each named from its step id (`tool-<n>-<name>` gives `<name>`; another id loses a
  trailing number), with its occurrence (the second `read_file` is occurrence 2) and whether it
  failed (state `failed`, which includes a call the runner refused), with the most common
  recorded reason (at most 200 characters). Runs whose steps are on several clocks cannot be
  ordered; they are counted in `unordered_runs` and left out.
- The most common passed path and the most common failed path are aligned by longest common
  subsequence into `rows` (an index into each path, or null when that side skipped the step);
  `difference_rows` are the rows only one side took. Up to 10 rarer paths per outcome are in
  `other_passed_paths` and `other_failed_paths`. Each path carries its model servers, limit
  settings and first and last `created_at`, so a reader can see what else differs.
- `comparison` is null when the task has no passed or no failed run in that scope and server.

Both read at most the newest 10,000 completed and failed runs and 400,000 step events;
`truncated` is true when either bound cut the read, and the run the step bound cut mid-way is
dropped with every older run.
`task` and `model_server` are 1 to 128 characters, not blank and without NUL (`422` otherwise).
Only the step id, type, state, parent, clock, service id, ticks and reason are read; tool
arguments are not recorded, so no report names a file.

## Producer and frontend handoff

```python
from uuid import uuid4
from agentwatch_sdk import LiveClient, RunCreate, RunChange

# The address is read from AGENTWATCH_API_URL (or pass it as the first argument) and the key
# (Settings > SDK keys) from AGENTWATCH_API_KEY; pass api_key= to override.
client = LiveClient(timeout_seconds=10)
registration = RunCreate(
    contract_version="live-contracts-v1",
    request_id=uuid4(),  # Retain for retries, including uncertain creation responses.
    task_id=task_definition_id,
    configuration_digest=configuration_sha256,
    clock_ids=[producer_clock_id],
    resources=[],  # Register actual targets before emitting resource records.
    sampling_interval_seconds=producer_sampling_interval_seconds,  # Omit if not sampling.
    model="qwen3:1.7b",  # Optional label of the model that ran; omit if there is none.
)
run_id = client.create_run(registration).run_id
client.change_state(run_id, RunChange(
    change_id=uuid4(), expected_revision=0, state="running", reason=None,
))
snapshot = client.get_run(run_id)
```

The task/configuration/clock variables must come from actual producer settings; this snippet
creates no measured telemetry. [`packages/sdk-python/examples/record_run.py`](../packages/sdk-python/examples/record_run.py)
is a complete minimal run (register, one step, finish) that the tests run against a real worker.
A key the worker refuses raises `AgentWatchAuthError` (an `HTTPError` for `401` or `403`) whose
message names `AGENTWATCH_API_KEY`; the key never appears in it. The client reads the key once,
rejects one containing whitespace or non-ASCII characters before sending, and does not forward it
across a redirect; see the [SDK README](../packages/sdk-python/README.md). Retain each change object before sending, for idempotent retries.
Benoy/Akshayaa can emit shared `StepEvent`, `ResourceSample` and `LiveBatch` models. Meghana can
consume `RunSnapshot`, `RunPage` and `BatchResult` types after validating external responses;
wire types alone cannot validate runtime measurements. Regenerate schemas/types with
`uv run python -m agentwatch_worker.export_live_contracts`; drift is regression-tested.

Producer request models remain strict and reject unknown fields/metrics. Response models
ignore additive fields at every nested level and retain newer metric names without applying
an older writer's metric registry; known types and availability/value semantics remain
validated. An unfamiliar returned metric is evidence to retain, not a metric an old client
can interpret or emit. Compatible response additions therefore do not prevent a producer
from polling cancellation. Changed meanings, required fields or incompatible enum/type changes
still need explicit contract/version coordination.

## Migration, recovery and verification

**After migration `0007` (enterprise identity), rolling the application back is not safe.** The
pre-`0007` application has no authentication and no tenant isolation, so a rollback removes
ALL of both, and its `request_id` lookup becomes ambiguous (it can return another enterprise's
run) once enterprises share ids. Roll back the application alone only on a private
single-operator network before any enterprise data exists; otherwise restore the backup taken
before the upgrade. See [ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md) and the
Recovery paragraph of [ingestion API](ingestion-api.md#authentication-and-tenancy). The rest of
this section describes the migrations before `0007`.

Startup applies ordered `0002_live_lifecycle.sql` under existing migration locking and
transactionality. It adds live tables/indexes without rewriting runs/spans/samples. Back up
before deployment. For application rollback across migrations before `0007`, retain added
tables and migration records; the old application ignores them. Never drop history or rewrite an applied migration. A failed
migration transaction rolls back; repair its cause and restart. Operational backup/restore
verification remains D04, distinct from B01's populated-schema upgrade regression.
Live queries select explicit columns so additive future table columns do not leak into the
wire response or break an application rollback. Audit migration `0003_remove_duplicate_live_step_index.sql`
removes only the redundant step index; the unique constraint supplies the same index ordering.
The populated-0002 upgrade preserves evidence and retry/conflict behavior. Existing migration
files remain unchanged. For migrations before `0007`, an application rollback needs no index
restoration because the unique index remains available to both application versions.

### Per-minute record totals (migration 0009)

Migration `0009_live_record_minutes.sql` adds `live_record_minutes`: per run and UTC minute of
`received_at`, the number of step events and resource samples stored, their payload sizes
(`pg_column_size(payload)`, an approximation of disk use) and the number of accepted batches. It
is kept for the platform-admin Server load analysis, which reads only this table. Ingestion adds
a batch's newly inserted records to it in the same transaction (`ingest_rollup.count_inserted`),
so a duplicate or retried record is never counted twice and a rejected batch (`409`, `422`)
rolls its counts back with its records. `received_at` is the transaction's start time, so one
batch always lands in one minute and counts as one batch.

The migration locks `live_records` in `SHARE` mode (ingestion waits; reads continue) and
backfills from every existing record in the same transaction. On a copy with 1,835,811 records
(2.2 GB) the migration and backfill took 8.1 s; the roll-up has 6,289 rows (896 kB). Plan for
that pause when deploying to a large history; it grows with the number of records.

Choice of roll-up over an index on `received_at`, measured with `EXPLAIN ANALYZE` on that copy:
the preview's full analysis took 11.0 s; a day by hour count and payload-size scan took 1.6 s
cold (a parallel sequential scan with a 750 MB sort on disk). A temporary `received_at` index
(0.4 s to build, 14 MB) made an hourly count an index-only scan of 152 ms, but adding payload
sizes still read the heap (963 ms), because `pg_column_size` needs the row; index-only scans also
depend on the visibility map, and both costs grow with every record. The whole analysis over the
roll-up takes 0.07 s. The cost is one upsert per accepted batch per run.

Check and repair: `uv run --package agentwatch-worker python -m agentwatch_worker.ingest_rollup
verify` compares the roll-up with a fresh count from `live_records` and exits `1` listing up to
20 differing rows (2.6 s on that copy); `... ingest_rollup rebuild` locks `live_records`, then
replaces the roll-up from the records in one transaction. Both read `DATABASE_URL`. Rebuild after
restoring `live_records` from a backup taken without the roll-up, or if a version without this
change wrote records after `0009` was applied (a rolling deploy, or an application rollback: the
older application ignores the table and does not count, so `verify` reports the gap). Rolling the
application back is otherwise safe; the table and its migration record stay. The roll-up keeps
each run's enterprise as it was when its records were counted; no API moves a run to another
enterprise, but a run moved by hand in SQL keeps its old enterprise in the roll-up until
`rebuild`, which reads the run's current enterprise. Counting and `rebuild` write only
`live_record_minutes`: the foreign key takes a key-share lock on the run's `live_runs` row and
never rewrites it (`test_ingest_rollup.py`).

The roll-up records what was stored, not how the server coped: no request timings, rejected
requests, CPU or memory are collected, so Server load is volume, not strain (see the known gap
in the [operator runbook](enterprise-accounts.md#known-limits)).

Run `AGENTWATCH_TEST_DATABASE_URL=<dedicated test database> uv run pytest` and
`uv run ruff check .`. Live tests use isolated schemas for retries, ordering, identities,
rollback, cancellation, gaps, late evidence, availability, pagination, concurrent creation
and populated-schema upgrades. Synthetic fixtures are test-only evidence. Authentication,
enterprise scoping, the SDK-key and session store and the first-admin command are implemented in
the worker (tests `test_auth.py`, `test_identity_*.py`, `test_tenancy_*.py`; migration `0007`;
[ADR 0016](adr/0016-worker-owns-identity-and-tenancy.md)); the web sign-in and admin pages that
use it are described in the [operator runbook](enterprise-accounts.md). The SDK API-key header,
the `model` label and the enterprise Home (grouped by that label) are done. Not done: assigning
existing runs to an enterprise, and opaque per-scope cursors (global `sequence` values still let one enterprise
infer the other enterprises' aggregate volume). Containerized deployment of the worker remains
B04 work.
