# Instrumentation overhead acceptance protocol, version 8

Status: declared 2026-12-06, before any measurement under it, on the local branch
`feature/overhead-protocol-runner-v8`. Proposed by Benoy Joseph (benoyj20) with
`agent-runner-v8` ([ADR 0024](adr/0024-live-step-timings.md)) and the `step-features-v5`
inputs that depend on it. It is accepted only through approval of the pull request that adds it
by the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner,
Rohit (r7bb); until both approve, it is a proposal. No measurement under it exists. Protocol
version `instrumentation-overhead-acceptance-v8`. Version 6 is
[`instrumentation-overhead-acceptance-v6`](instrumentation-overhead-protocol-v6.md). It is kept
unchanged, and so are its results.

## Relationship with version 7

Version 7 (`instrumentation-overhead-acceptance-v7`, for `agent-runner-v7`'s step-task readings,
ADR 0023) is declared on the unmerged local branch `feature/per-step-cpu-wait`, in
`docs/instrumentation-overhead-protocol-v7.md` there. It is not on this branch. Version 8 does
not depend on it and does not replace it: each measures a different instrumentation change made
on top of `agent-runner-v6`. Version 8 takes the next unused names so the two never collide:

| Taken by v7 (other branch) | Used by v8 (this branch) |
| --- | --- |
| `instrumentation-overhead-acceptance-v7` | `instrumentation-overhead-acceptance-v8` |
| `agent-overhead-v2` | `agent-overhead-v3` |
| `resource-sampling-overhead-v5`, `-v6` | `resource-sampling-overhead-v7`, `-v8` |
| `overhead --step-task-readings`, `sampling-overhead --step-task-readings` | `overhead --step-timings`, `sampling-overhead --step-timings` |

**Merge order.** ADR 0024 intends `feature/per-step-cpu-wait` (runner v7, protocol v7), then
`feature/live-step-timings` (runner v8), then `feature/step-features-live-timings`. This branch
goes with runner v8: it merges after `feature/live-step-timings` and before or together with
`feature/step-features-live-timings`. Its overhead measurement must be taken from a commit
holding runner v8 and this branch's tools; the planned commit is
`feature/step-features-live-timings` with `feature/live-step-timings` and this branch merged in.

**When both runners merge.** A runner that takes both the step-task readings and the step
timings (a later `agent-runner-v9`, or v8 merged over v7) is measured by neither v7 nor v8
alone: v7's instrumented repetitions carry no step timing, and v8's take no step-task reading.
That combination needs its own declared protocol whose measurement tools take both, with the
attempt count starting at zero. The tools' flags are independent, but no measurement protocol
name covers both flags together yet. Merging the two branches also touches the same lines in
`overhead_verdict.py` (`PROTOCOL`, `PROTOCOLS`, `CONDITIONS`), `overhead.py` and
`sampling_overhead.py`; the merge keeps every protocol name of both branches.

## Why an eighth version

**The instrumentation changes.** `agent-runner-v8` sends each executed model call's, test run's
and retrieval call's timings on its terminal live step event (`model_call_timing`,
`test_run_timing`, `retrieval_timing`), built by `agentwatch_sdk.evidence_timings` from the
evidence record the runner writes. A model call's request timing is now computed before its
terminal event, inside the step. Each terminal event is a few hundred bytes larger. The protocol
v6 verdicts measured `agent-runner-v6`, which sends none of these, so they do not cover data
recorded with them. The repository rules require a new overhead measurement whenever
instrumentation changes, and ADR 0024 records that a model trained on these inputs must not be
promoted until it is re-measured.

**The tools did not measure it.** Before this version, `overhead` ended its instrumented step
with no CPU time and no timing, and timed only the test subprocess, so anything the runner does
after the subprocess (building the timing) fell outside the timed wall. `sampling-overhead` sent
each request unstreamed on the measuring thread, with no step at all, so no model call step,
stream timing or model-call timing was measured. Both tools now take the timings under new
measurement protocol names, when given `--step-timings`:

- `overhead --step-timings` runs `agent-overhead-v3`. Each instrumented repetition ends its
  `tool` step as `agent-runner-v8` ends a `run_tests` step: the terminal event carries the test
  run's process CPU time and its `test_run_timing`, built by the runner's own mapping from the
  test run's subprocess wall and output tail. As in a run, the step's finish tick is taken when
  the test run ends and the timing is built after it, so neither the step's window nor the
  subprocess wall contains that work. v3 therefore times the whole path in the runner's thread,
  from just before the step's start (its running event) to just after its terminal event was
  recorded; uninstrumented repetitions time the workload call alone and record no step. Each repetition also keeps its test subprocess
  wall (`test_wall_seconds`). The step events are delivered live to the ingestion API, which
  validates the new fields as a production worker does.
- `sampling-overhead --model-server-cgroup-reader --step-timings` runs
  `resource-sampling-overhead-v7` (v3's probes plus the timings) or
  `resource-sampling-overhead-v8` (v4's probes plus the timings). Every request, in both
  conditions, is sent as a run sends it: streamed, on a request thread. Inside its edge readings,
  each sampled request runs as a run's model call step: the step starts, a `StreamTimer` observes
  every chunk, the finish tick is taken once the reply is parsed, and the step completes after
  the request timing is computed, its terminal event carrying `model_call_timing`. Its three events are journaled. All of it is inside the
  request's timed wall. Unsampled requests stream to a callback that records nothing and take no
  step. Without a cgroup reader URL the flag exits 2 without measuring.

Both outputs report `step_timings`: `steps` (instrumented steps measured), `terminal_events`,
`with_timing` (terminal events carrying each timing object) and `reported_values` (per timing
object, how many of each value were reported rather than null). Without the flag the tools still
produce `agent-overhead-v1` and `resource-sampling-overhead-v1` to `-v4`, unchanged.

## Unchanged from version 6

Version 6 keeps version 5 word for word, and v5 carries v4's rules. All of them apply word for
word, except the measurement table below and the instrumentation each attempt must show. That
covers:

- v4's line-ending check for the attempt script;
- the host conditions of v3, v4 and v5, including v5's rules for the cgroup reader;
- the rules v4 carries from v3 and v2: budget and decision rule, sampling coverage, identical
  settings, shared evidence and redaction, outputs, the gate rule (all three combined verdicts
  `within_budget`), attempts and their limits, and deviations;
- v6's rule that its verdicts are put forward for acceptance whatever they are, and that no
  further version re-measures a result without the owner's decision.

The budget, the decision rule and every threshold are unchanged. Thresholds must not be tuned
after results are seen. The attempt count starts at zero under v8. Attempts measured under v7,
v6 or earlier are never counted for v8.

## Measurements the gate requires

All on one host, the RTX 5070 Laptop with WSL2, host label `rtx5070-laptop-wsl2`, from a clean
clone of a commit that includes `agent-runner-v8` and these tools. Each command runs from the
clone's root, in WSL Ubuntu, as
`uv run --package agentwatch-agent python -m agentwatch_agent <command>`. For measurements 2 and
3, the cgroup reader runs first (`make cgroup-reader-up`, on Windows), and the model server's
container publishes the port the command calls.

| # | Measurement | Command | Protocol |
| --- | --- | --- | --- |
| 1 | Per-step instrumentation with the test-run timing | `overhead --step-timings`, against an ingestion API run in WSL from the same clone (`AGENTWATCH_AUTH_MODE=open`, as `make dev-worker` sets it) on a dedicated database, `agentwatch_overhead_v8`; no model server running | `agent-overhead-v3` |
| 2 | Sustained sampling, edge readings and model-call timing, GPU Ollama | `sampling-overhead --model-backend ollama --model qwen3:1.7b --ollama-url http://127.0.0.1:11435 --model-server-cgroup-reader http://127.0.0.1:18090 --step-timings`, against the pinned GPU Ollama in `agentwatch-ollama-1`, **with no `--dcgm-url` and no `--gpm-file`**; `AGENTWATCH_DCGM_URL` and `AGENTWATCH_GPM_FILE` unset | `resource-sampling-overhead-v7` |
| 3 | Sustained sampling, edge readings and model-call timing, GPU vLLM | `sampling-overhead --model-backend vllm --model-server-cgroup-reader http://127.0.0.1:18090 --step-timings` with the pinned model, against vLLM in `agentwatch-vllm-1` at `cfg-default` (`max-num-seqs` 2, GPU memory 0.6), **with `--dcgm-url` and `--gpm-file`** | `resource-sampling-overhead-v8` |

Before the first attempt of a measurement, the operator checks that its output names the protocol
in the table. An attempt whose output names another protocol is not this measurement. It is
reported and never counted. A command without `--step-timings` names `agent-overhead-v1`,
`resource-sampling-overhead-v3` or `-v4`, so it is never counted for v8.
`sampling-overhead --step-timings` with no cgroup reader URL (neither
`--model-server-cgroup-reader` nor `AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL`) exits 2 without
measuring. The operator unsets that variable and passes the flag explicitly.

### Instrumentation evidence each attempt must show

Every attempt must also show, in its own output, that it measured the `agent-runner-v8`
instrumentation. An attempt that does not show all of it measured other instrumentation: it is
reported and never counted, and it does not use up one of the measurement's attempts only if it
was stopped before its first measured repetition.

- **Measurement 1:** the output names runner version `agent-runner-v8` and protocol
  `agent-overhead-v3`. Its `step_timings` shows 30 `steps`, 30 `terminal_events`,
  `with_timing.test_run_timing` 30 and `with_timing.model_call_timing` and
  `with_timing.retrieval_timing` 0, and `reported_values.test_run_timing.subprocess_wall_seconds`
  30. `reported_values.test_run_timing.reported_test_seconds` is reported, not required. Its
  `delivery` shows `complete` true and `refused` 0: every timing-carrying event was accepted by
  the ingestion API of the same commit. The per-step workload has no model call or retrieval.
- **Measurements 2 and 3:** the output names runner version `agent-runner-v8` and reports
  `sampling.final_rounds` greater than zero. As in v5, its `model_server_cpu.identity.status` is
  `resolved`, and `model_server_cpu.read_latency.reads` is twice the sampled requests (60 for 30
  repetitions). Its `step_timings` shows 30 `steps`, 30 `terminal_events`,
  `with_timing.model_call_timing` 30 and the other two 0, and
  `reported_values.model_call_timing` shows 30 for `client_wall_seconds` and for
  `request_tick_ns`.
  - Measurement 2 (Ollama) also shows 30 for `prompt_tokens` and `server_total_seconds`: the
    server's own values reached the event.
  - Measurement 3 (vLLM) reports those as they are (0 is expected: ADR 0024 sends no vLLM server
    values live); they are not required.

The order is measurement 1, then 2, then 3. Measurement 1 runs with no model server. Ollama and
vLLM never run together. The DCGM exporter runs only for measurement 3. The cgroup reader runs
for measurements 2 and 3, and nothing else reads it.

`overhead_verdict` judges the attempts with `--acceptance-protocol
instrumentation-overhead-acceptance-v8` and judges them against the instrumentation budget, as
before. It never combines attempts of different measurement protocols, but it does not tie an
acceptance protocol to its measurement protocols: it would also judge an `agent-overhead-v1` or
`resource-sampling-overhead-v3` file under v8. So the operator gives it only attempts whose
output names a protocol in the table above and shows the evidence above, and the evidence
declaration pins the measurement protocol of each required verdict.

## Host conditions, in addition to v6's

- The ingestion API for measurement 1 runs from the same clone and commit as the measurement, so
  it accepts the `agent-runner-v8` step event fields. A worker that predates them refuses those
  events, which the attempt would show as `refused` greater than 0.
- No real agent run, injector or other measurement runs during an attempt.

## Evidence declaration

This version changes no overhead evidence declaration or evaluation contract.
`pipelines/model/overhead-evidence.toml` (`overhead-evidence-v10`, for `eval-contract-v7`) still
requires and accepts the protocol v6 measurements. The overhead evidence declaration for the
evaluation contract that uses `step-features-v5` (`eval-contract-v9`, proposed on
`feature/step-features-live-timings`) must require these three measurements under
`instrumentation-overhead-acceptance-v8`. Writing that declaration is a later task.

## Limitations

These are v6's limitations, and so v5's. In addition:

- `agent-overhead-v3`'s instrumented wall runs from just before the step's start to just after
  its terminal event was recorded, so it includes journaling the running event, building the
  timing, and validating and journaling the larger terminal event. `agent-overhead-v1` timed only
  the test subprocess, so their verdicts are not comparable; `test_wall_seconds` keeps the
  subprocess wall of both conditions. Live delivery runs on the flusher thread, so its cost (a
  larger batch body) shows in runner CPU per repetition, not in the timed wall.
- `resource-sampling-overhead-v7` and `-v8` stream every request on a request thread, as a run
  does. v1 to v4 sent requests unstreamed on the measuring thread, so their walls are not
  comparable. Inside its timed wall, the sampled request's step also journals its three events and
  its stream timer ticks once per chunk; v1 to v4 left all of that out, so v7 and v8 count it.
- Measurements 2 and 3 journal the step events and do not deliver them live; measurement 1
  measures live delivery on the per-step workload. Requests carry no W3C trace context header,
  which a run sends with every vLLM call; the header is in neither condition.
- The per-step fixture has no model call and no retrieval, and the sampling measurements have one
  request shape and no retrieval, so `retrieval_timing` is not exercised by any measurement. It
  is built from two values the retrieval tool already measures and adds one small object to one
  event per search; this is stated, not measured.
- The timings' values in the overhead outputs come from the measurement's own requests and test
  runs. They are evidence that the timings were built and carried, not evidence about contention.
