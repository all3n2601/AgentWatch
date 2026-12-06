# 0024: live step events carry each step's model-call, test-run and retrieval timings

Date: December 6, 2026. Status: proposed on the local branch `feature/live-step-timings` (not
pushed). Adds runner `agent-runner-v8`, three optional StepEvent fields of
`live-contracts-v1` (`model_call_timing`, `test_run_timing`, `retrieval_timing`) and the
shared mapping `agentwatch_sdk.evidence_timings`. Keeps every existing field, metric, feature
version, dataset schema, split and evaluation contract unchanged.

**Version names.** The unmerged local branch `feature/per-step-cpu-wait` already uses
`agent-runner-v7`, `step-features-v4`, `steps-v1.6`, ADR 0023, overhead acceptance protocol v7
and `coverage-v8`. This change takes the next unused runner version, `agent-runner-v8`, and ADR
number 0024, and does not touch the coverage method (it changes no sampling). The feature
version that uses these timings is a separate change on top of this one (`step-features-v5`,
ADR 0025, branch `feature/step-features-live-timings`).

**Merge order.** Intended order: `feature/per-step-cpu-wait` (runner v7), then this branch
(v8), then `feature/step-features-live-timings`. The two runner changes touch different code
(step-task schedstat readings versus terminal-event timings) and different contract parts
(new metrics versus new StepEvent fields); the overlap is `config.RUNNER_VERSION`, its comment
and the tests that assert it, and the runner's model, tool and verification steps. If this
branch merges first, `main` has runner v8 without v7; the versions stay unique and every check
compares runner versions as numbers, so the gap is harmless, but the later merge must keep the
higher version (v8 or a new v9 that includes both) and re-measure overhead for the combination.

**Context.** A study of readings the runner already records (2026-12-06, train-only grouped
CV on split-v7, then validation once) found that per-call model-server timings, test
subprocess timings and retrieval service timings raise `cpu_sandbox` average precision far more
than any other unused reading. They were written only to `agent-evidence.json`: live
ingestion received step events (ticks and process CPU time) and resource samples, so a live
run's attribution could not compute inputs from them. A model may only use inputs computable
from one live run's own readings.

**Decision.**

- **Contract: optional fields on terminal step events, not a new record type or new metrics.**
  Each timing belongs to one step and is known when the step ends, so it rides on that step's
  terminal event and is correlated by the event itself (no tick matching). Resource samples are
  resource gauges or counters on a clock; a new record type would need its own identity,
  ordering and storage rules. The three objects are allowed only on the terminal event of an
  executed step (a start tick) of the matching type: `model_call_timing` on `model_call`,
  `test_run_timing` on `tool`, `retrieval_timing` on `retrieval`. Each is strict (every key
  present, no extra key); a value not reported is null, never 0. A model call's
  `request_tick_ns` must lie within its step's execution. Units are in every name.
- **Backward compatible.** The fields default to null and are omitted from dumps when null, the
  pattern `RunCreate.sampling_interval_seconds` and `model` use, so an event without them
  serializes byte-for-byte as before: an older producer's exact retry stays idempotent and old
  records stay valid. Read models (`StepEventSnapshot`, the web schema) accept them as optional.
  An older worker refuses events that carry them (strict bodies), so the service must be
  deployed before agent-runner-v8 producers, as for every earlier contract addition.
- **Storage.** Step events are stored whole in `live_records.payload` (JSONB), and idempotency
  compares the stored payload with the new one. The timings are part of that payload, so an
  exact retry adds nothing, the same `event_id` with another timing or without it is a `409`
  conflict, and a batch with one invalid record is rolled back whole. No column, index or
  constraint changes, so no migration was added; a test inserts a terminal event as an older
  worker stored it (without the keys) and shows it reads back unchanged and that an exact retry
  of it is still idempotent.
- **What is carried.** `model_call_timing`: Ollama's prompt and output token counts and its
  prompt-evaluation, generation, load and total durations; the request timing's two derived
  differences (`server_unattributed_seconds`, `client_outside_server_seconds`); the runner's
  wall time around the request; the request tick; time to first output and to the last chunk.
  `test_run_timing`: the test subprocess's wall time and the elapsed time unittest printed.
  `retrieval_timing`: the search's wall time and thread CPU time. These are the readings the
  study's input families M_server, T_subtiming and W_withinrun need.
- **One mapping for live and backfill.** `agentwatch_sdk.evidence_timings` builds each object
  from the runner's evidence record (a `model_calls` entry, a test run's evidence, a search
  call's evidence). The runner calls it with the record it is about to write; the dataset
  builder can call it on the evidence of runs recorded before agent-runner-v8. To keep the two
  identical, it uses only what the runner knows when the step ends: server values only from an
  Ollama request timing (`ollama-request-timing-v1`), never the vLLM breakdown the runner joins
  from trace spans after the run (null for vLLM), and the client wall time from
  `request_wall_seconds`, except for a request the run stopped waiting for
  (`abandoned_request`), whose wall and last chunk are null because the request may still have
  been running. A value that is absent, not a number, negative or non-finite is null; a derived
  difference below zero within the request timing's own 1 µs tolerance, which that timing
  reports as consistent, is 0.
- **Runner.** A model call's request timing is now computed before its terminal event (a pure
  calculation on values already measured, microseconds), so the event carries it; the step's
  finish tick is taken before that work, so building a timing never lengthens a step's
  execution. A failed call carries what the runner measured (its wall time and stream timing).
  `run_tests` and the runner's verification carry `test_run_timing` on completion and on a
  failure that recorded test evidence, including one cut short by the run limit; `search_docs`
  carries `retrieval_timing`. Other tools and steps that never started carry none. A test
  asserts every terminal event's timing equals the mapping applied to the evidence the run
  wrote.

**Consequences.**

- Live runs of agent-runner-v8 deliver everything the planned `step-features-v5` needs, and
  earlier recordings can be backfilled from their evidence through the same mapping; the
  backfill must be labelled as such wherever it is used.
- **Overhead measurement required before promotion.** The runner now sends more bytes per
  terminal step event and computes the request timing before the event. The work is small (a
  few hundred bytes per event, no extra reads or requests), but it changes what is delivered
  live, so a model trained on these inputs must not be promoted until instrumentation overhead
  is re-measured for agent-runner-v8 under a declared protocol. Not done here: the measurement
  needs GPU runs, which need the owner's go-ahead.
- `coverage-v7` is unchanged: no sampler, probe or cadence changed.

**Limitations.**

- vLLM calls carry no server breakdown or token counts live (only client-side values); a vLLM
  breakdown would need the trace join to finish before the step's event, which it does not.
  vLLM's streamed usage is known at the step's end, but its prompt count is the whole prompt,
  not the tokens the server evaluated as Ollama's `prompt_eval_count` is, so it is not carried
  under the same keys; it stays in the evidence (`metrics.vllm.usage`).
- The derived differences cross two clocks (runner and server); they are estimates. One below
  zero within the 1 µs tolerance is 0; one further below is null (inconsistent), not clamped.
- `reported_test_seconds` is parsed from the redacted output tail; a framework other than
  unittest, or a tail that lost the summary line, gives null.
- Not verified live: no agent-runner-v8 run has been recorded against a live worker yet; the
  runner, contract and worker are verified by tests with test doubles and PostgreSQL.
