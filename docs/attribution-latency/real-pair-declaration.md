# Real-pair attribution latency: declared workload and acceptance

Declared on 2026-12-04 (UTC), committed before any measurement session, as the synthetic
workload was in `796c38e`. It fixes how the `attribution_latency` promotion gate
(`eval-contract-v5`, `[overhead] max_attribution_latency_p95_seconds = 15.0`) is measured for
the first real model pair: real agent runs on the GPU laptop, the live worker serving that pair,
and the dashboard's poll interval. The 2026-11-18 reports in this folder measured the synthetic
test pair and can never count for a real pair. The run procedure is in
[attribution serving](../attribution-serving.md#measuring-a-real-pair-on-real-agent-runs).
The session ran on 2026-12-04 under `eval-contract-v5`, and its report names `eval-contract-v5`.
Later on 2026-12-05 the live contract became `eval-contract-v6`
([ADR 0021](../adr/0021-split-v6-two-new-test-tasks.md)) and then `eval-contract-v7`
([ADR 0022](../adr/0022-step-features-v3-model-server-cpu-stall.md)), with the same limit, and
the latency tools name the live contract unless told otherwise. A re-run for this `eval-contract-v5` pair
must pass the v5 contract: `AGENTWATCH_LATENCY_CONTRACT=pipelines/model/evaluation-contract-v5.toml`
for the session script (`--contract` for `agentwatch_worker.agent_run_latency`), or the gate
refuses the report for a calibration under `evaluation-contract-v5.toml`.

## Model pair

- **Which pair.** The first classifier, regressor and calibration trained on `step-features-v2`
  (18 model inputs) and calibrated under `eval-contract-v5`. It did not exist when this was
  declared; its identity was added below before the session, as the next item requires.
- **Identity fixed before the session.** The script's `preflight` mode starts the worker with the
  pair folders, checks that the worker serves them and writes `pair-identity.json`
  (`training_version`, `calibration_version` and the SHA-256 of the classifier, regressor,
  preprocessing and calibration files). Those six values are added to the table below in a
  commit before the measurement session starts. That commit changes nothing else in this file.

  | Field | Value |
  | --- | --- |
  | `training_version` | `training-v3+71c4dd58` |
  | `calibration_version` | `calibration-v1+08119e78` |
  | `classifier_sha256` | `5f5124fc89b2f9aedaf547e960e12900fdf9b945006f0f6d934cd03dba9c2c25` |
  | `regressor_sha256` | `bc9fd0926c74955fc309ecd074aaee0ee7ac19ec257714c3d00e148f19f7a7ad` |
  | `preprocessing_sha256` | `fcbe45d0d4394b947361af81679646d61aa8207871cd4dbc8092f921aea68465` |
  | `calibration_sha256` | `2413790a77cbab993cafdcdb7463d421661752b5e4e7c758feb176fa12174d97` |

- **Served as.** `AGENTWATCH_MODEL_CANDIDATES_DIR` and `AGENTWATCH_MODEL_CALIBRATION_DIR` name the
  pair's folders and `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` is set, because the pair blocks
  promotion until its gates pass. The expected state is `ready_not_promoted`
  (`ready_promoted` if the pair does not block promotion). Before any agent runs, the tool loads
  the folders with the worker's own loader and refuses to start unless the served identity
  equals them. That loader checks the pair's features against the checkout's 18
  `step-features-v2` model inputs, so the session runs from a checkout that serves
  `step-features-v2`. The report records the pair under `pair` and the served status under
  `model_status`, whose identity the gate compares with the evaluated pair.

## Workload

- **Agent runs.** 18 real runs of the instrumented coding agent (`agentwatch_agent run`): the six
  tasks `fix-mean-empty`, `fix-window-count`, `fix-median-even`, `fix-config-precedence`,
  `fix-fahrenheit-offset` and `fix-slug-case`, in that order, for 3 rounds (round-robin), one run
  at a time. Each run's live steps are attributed by the worker as for any live run.
- **Backend.** vLLM v0.32.0 serving `Qwen/Qwen3-1.7B@70d244cc86cc` (BF16) through the Compose
  `vllm` profile (`make vllm-up`) on the RTX 5070 Laptop GPU, called with
  `--model-backend vllm --model Qwen/Qwen3-1.7B@70d244cc86cc`, the backend of the replay
  batches the pair is trained on; the model is passed explicitly, so `VLLM_MODEL` cannot change
  it. No DCGM or GPM sampling: the script unsets `AGENTWATCH_DCGM_URL` and
  `AGENTWATCH_GPM_FILE` for the agent and records the effective values in `session.txt`.
  Agent `--run-timeout` is 600 s (under the 769 s vLLM sample budget); the tool stops a run
  still going after 720 s. The concurrency policy is the fresh database's baseline (version 0,
  no limits).
- **Client.** The tool's poller plays the dashboard: it reads each registered run's
  `GET .../attributions` with the cursor every 2.0 s (the dashboard's `LIVE_POLL_INTERVAL_MS`)
  on a fixed schedule independent of step completion. The dashboard itself is not open.
- **Steps measured.** Every step whose terminal event (`completed`, `failed` or `cancelled`) the
  agent sends, the root `agent-run` and `verify-tests` steps included. Two per run are certain,
  the root and the first model call, so at least 36 steps; `verify-tests` runs only when the
  model gives a final answer. The six tasks had 8 to 11 steps per passing run on Ollama, so
  about 150 to 200 steps are expected. The gate's 30-step minimum (`MIN_LATENCY_STEPS` in
  `pipelines/model/src/agentwatch_model/evidence_gates.py`, being added on
  `feature/evaluate-promotion-gates`) makes a report with fewer steps inconclusive.
- **Worker and database.** One worker process (`uvicorn`, no reload) started by the script in
  WSL Ubuntu on `127.0.0.1:8091`, against a dedicated database `agentwatch_latency` in the
  Compose PostgreSQL on Windows, created empty for the measurement and kept afterwards as
  evidence. The client, worker, agent, model server and database run on the one laptop.

## Statistic and acceptance

- **Client latency** (the gated figure): on one `time.monotonic()` clock in the measurement
  process, from just before its recording proxy forwards the request carrying a step's first
  terminal event to the arrival of the first poll response holding that step's attribution. A
  delivery retry counts against the latency; the agent's own batching before the first request
  (its periodic flush) is not included. With a fixed-rate poller the figure includes a share of
  one poll interval that depends on when the step finished, at most one interval.
- **Closing counter reading.** Under `step-features-v2`, while a run is open the worker keeps a
  step pending until each CPU counter read on its clock has a reading at or after the step's
  finish (up to about one 250 ms sampling interval later), or until the run closes. Its row is
  then written by the next poll's read or by the pass after the close. That wait is part of the
  measured client and server-side latency, as it is for a dashboard user.
- **Server-side latency**, also reported: `committed_at - step_terminal_received_at`, both from
  the database clock, never compared with the client clock.
- **Acceptance.** The result is within the limit only if all of these hold for the session:
  the report's `status` is `completed`; the nearest-rank p95 of client latency over every
  measured step is at most 15.0 s; every step's attribution was visible within the 60 s visible
  timeout (`steps_never_visible.count` is 0); at least 30 steps were measured; the served model
  state was one ready state throughout (`model_states_seen` has exactly that state) and the
  serving key did not change. A step never visible makes the result inconclusive, never a pass.
  Server-side p50, p95 and maximum are reported whatever they show and decide nothing.
- **Gate input.** The session's `report.json`, with the SHA-256 in `report.json.sha256`, is the
  one report given to `make calibrate` as `LATENCY_REPORT` and `LATENCY_SHA256`, whatever its
  result.

## Session count and stop rule

- **One session** of the 18 declared runs. The count is fixed: the session never stops early
  on a good or bad number and is never repeated to obtain a better one.
- **Failures are kept.** These stop the session at once: an agent run that exits with a code
  other than 0 (task passed) or 1 (task failed or cancelled), registers no live run, or is
  still running after 720 s; an exit 0 or 1 for which the proxy did not see the API accept a
  close of the run (a run change to a terminal state) and acknowledge every terminal event
  `applied`, since an exit code alone does not prove delivery; a malformed attributions page;
  and SIGTERM or SIGHUP to the tool (the current agent is stopped). The session's report is
  then written with `status: "failed"`, the error and every step seen so far, and is kept and
  reported. A task the model fails (exit 1, delivery confirmed) is a real run and is measured,
  not dropped. A failed poll (network error or cut-off response) is retried at the next tick
  and counted in `failed_polls`; the affected steps keep their longer latency.
- **After a failed session.** A new session may follow only after a commit to this file names
  the failure, its cause and the change made. The failed report stays in the record beside the
  new one. A completed session is never repeated.
- **Refused before measuring.** A pre-flight refusal (pair folders unloadable, worker serving
  another pair or none, model server not answering, modified tracked files, a shared database)
  runs no agent and writes no report: nothing was measured.

## Host conditions

The laptop is idle apart from the measurement:

- On AC power, with the power mode unchanged from the pre-flight and sleep disabled.
- Running only the Windows display compositor (`dwm`), one idle editor (VS Code) and one idle
  terminal, besides the measurement itself: Docker Desktop with the `vllm`, `otel-collector` and
  `postgres` containers, WSL with the worker, the measurement tool and the agent.
- Closed: browsers, video, calls, games and launchers, Phone Link, Jupyter kernels, file sync
  (OneDrive) and any other CPU, disk or GPU work.

The script records a host check before the first agent run (`environment-before.txt`) and after
the last (`environment-after.txt`): WSL load and CPU pressure, the busiest WSL and Windows
processes, the processes with a window (names only), per-process GPU engine use, the GPU's
compute processes, power state and Windows CPU load. The operator starts the session only after
reading a fresh pre-flight host check that shows the conditions above. A session whose recorded
checks show other activity is kept and reported as a protocol deviation, not rerun.

## Recorded in each report

`report_version` (`attribution-latency-v1`), `status`, `synthetic_workload: false`, the workload
(tasks, rounds, run order, agent command, poll interval, timeouts), `pair` (folders and the six
identity values), `model_status` as served, `model_states_seen`, `feature_versions_seen`,
`limit_p95_seconds` and `limit_source` (naming `eval-contract-v5`), the machine, the git revision
(tracked files must be unmodified), UTC start and finish, each agent run (task, live run IDs,
exit code, timeout flag, wall time, log file), `steps`, `per_step` (run, step, task, terminal
state and acknowledgement, client and server-side latency, model outcome, feature version),
client and server-side count/p50/p95/max, poll spacing, never-visible steps, failed polls and
proxy counters. It changes no promotion state.

## Results

Added after the session. Above this section, only the contract note at the end of the first
paragraph and the wording of "Which pair" changed after the session; everything else is as
committed in `2b7879d`, the commit the session ran from (`git diff 2b7879d` on this file shows
each change).

- **One session**, 2026-12-04 23:28:04 to 23:29:35 UTC, under `eval-contract-v5`, from
  `2b7879d`, the commit that added the pair's identity above. Its report is `completed`: 18 agent
  runs (12 exited 0, 6 exited 1), 203 steps, nearest-rank p95 of client latency 1.768 s against
  the 15.0 s limit, no step never visible, `model_states_seen` only `ready_not_promoted`, serving
  key unchanged. Server-side p95 0.720 s. Report SHA-256
  `43b32e1a4b63ae7cbfdd3f02a7964eda652568b9ba2d04eac78bfc3de15b8e8d`.
- **Host conditions.** Both checks after the last run list the Windows Settings app open,
  which the checks before the first run do not. Under "Host conditions" above, that is a
  protocol deviation; the session is kept and not rerun. Under the strict rule (only evidence
  measured within its protocol with no deviation counts) it does not stand as promotion
  evidence, although the gate computes `pass` from the report, which has no deviation field.
  This declaration never repeats a completed session, so new latency evidence needs a new
  declaration.
- **Conditions added at review (2026-12-05).** The gate now also requires an empty
  `rows_without_terminal_sent` and `proxy.unparsed_bodies` of 0; this report has both.
- Redacted evidence, the timeline and every file's SHA-256:
  [`2026-12-04-real-pair/`](2026-12-04-real-pair/README.md).
