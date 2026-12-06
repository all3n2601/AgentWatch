# Real-pair attribution latency for the step-features-v5 pair: declared session

Proposed by Benoy Joseph (benoyj20) on 2026-12-06 (UTC), before the pair it measures was
evaluated on its test split and before any session under it. Like every declaration, it counts
only once the repository owner, Allen (all3n2601), and the promotion-check owner, Rohit (r7bb),
approve the pull request that adds it. It fixes how the `attribution_latency` gate
(`eval-contract-v9`, `[overhead] max_attribution_latency_p95_seconds = 15.0`) is measured for the
first `step-features-v5` pair (57 inputs, [ADR 0025](../adr/0025-step-features-v5-live-step-timings.md)).
The [evaluation contract](../evaluation-contract.md) says a later pair needs its own declaration,
with its identity committed before the session and the report's SHA-256 and UTC times recorded,
before its report counts. The [first declaration](real-pair-declaration.md) covers only the first
pair.

## What this session can and cannot achieve

- A counted report from this session settles the `attribution_latency` gate for the pair
  identity below only.
- `split-v9` keeps `split-v7`'s test task groups, so a result on it is development evidence
  ([evaluation contract](../evaluation-contract.md), `eval-contract-v9`), and
  `make register-model` keeps a model out of `champion` when its report's `evidence` is not
  `held_out`. A counted session does not change that.

## Model pair

- **Which pair.** The classifier and regressor trained by `make train-candidates` on
  `split-v9+08abb3e976ce` (release `steps-v1.7+66d9c40a59b0`) under `eval-contract-v9` with
  `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`, and the calibration `make calibrate` fits
  for it on validation before this session (no overhead verdict or latency report given, so it
  blocks promotion). The pair does not exist when this is declared.
- **Identity fixed before the session.** The script's `preflight` mode starts the worker with the
  pair folders, checks that the worker serves them and writes `pair-identity.json`. Its six
  values are added to the table below in a commit before the measurement session starts; that
  commit changes nothing else in this file. A session whose served identity differs is refused
  before any agent runs.

  | Field | Value |
  | --- | --- |
  | `training_version` | `training-v3+71c4dd58` |
  | `calibration_version` | `calibration-v1+08119e78` |
  | `classifier_sha256` | `3ce27601ec3be516f444aad1f508322cd75f52d048edceeda092a2453c652091` |
  | `regressor_sha256` | `1f5984dcba80af5d57f1862d3499124a7f385712cba31171f19077856268a31f` |
  | `preprocessing_sha256` | `6fc5edf3f252bf775a882ee50bee12b224e5083c4ad681fab1cff2d624d2cf7e` |
  | `calibration_sha256` | `74c48c9d1fc5394f33615292c2e651d24421c31d3b3d343ee13b6d0401a67544` |

- **Served as.** `AGENTWATCH_MODEL_CANDIDATES_DIR` and `AGENTWATCH_MODEL_CALIBRATION_DIR` name the
  pair's folders and `AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1` is set, because the served calibration
  blocks promotion. The expected served state is `ready_not_promoted`. The worker checks the pair
  against the checkout's 57 `step-features-v5` inputs and writes `step-features-v5` rows for it;
  the report's `feature_versions_seen` must show `step-features-v5`.

## Whether the latency tool measures step-features-v5 rows

ADR 0025 records that the synthetic `attribution-latency-v1` harness
(`agentwatch_worker.attribution_latency`) cannot measure a 57-input pair: a live v5 row waits for
a GPU and host PSI reading at or after its finish + 0.25 s, and that harness sends readings only
inside each step and polls each step before starting the next, so no step becomes visible before
its run closes (`test_attribution_latency_v1_cannot_measure_a_57_input_pair`).

This session uses the real-agent-run tool (`agentwatch_worker.agent_run_latency`, run by
`deploy/diagnostics/real-pair-attribution-latency.sh`), which runs the agent itself. The runner's
resource sampler runs for the whole run at 0.25 s and, when stopped, takes a final round after
every step has ended (`agentwatch_agent.runner`), so a step's context reading arrives within
about one sampling interval plus the delivery flush, or at the latest with the run's close. The
tool's preflight loads a 57-input pair with the worker's own loader
(`test_the_preflight_takes_an_18_20_or_57_input_pair_and_refuses_a_14_input_one`). No change to
the tool is needed. The wait is part of the measured client latency, as it is for a dashboard
user, and a step still not visible 60 s after its terminal event makes the result inconclusive,
never a pass.

## What is the same as the first declaration

The workload, the client and server-side statistics, the acceptance rule, the single session,
the stop rule, the handling of a failed or refused session, the host conditions and the fields
recorded in each report are those of the [first declaration](real-pair-declaration.md), word for
word, with only the differences below. In short:

- 18 agent runs, one at a time: the six tasks `fix-mean-empty`, `fix-window-count`,
  `fix-median-even`, `fix-config-precedence`, `fix-fahrenheit-offset` and `fix-slug-case` in
  that order, for 3 rounds.
- vLLM v0.32.0 serving `Qwen/Qwen3-1.7B@70d244cc86cc` (BF16) on the RTX 5070 Laptop GPU, with
  no DCGM or GPM sampling.
- A 2.0 s poller playing the dashboard.
- Within the limit only if `status` is `completed`, the nearest-rank client p95 over every
  measured step is at most 15.0 s, no step is never visible, at least 30 steps were measured,
  and the served state was one ready state throughout with no serving-key change.
- One session, never stopped early and never repeated to obtain a better number.

## Differences

- **Pair and contract.** The pair above, measured under `eval-contract-v9`
  (`AGENTWATCH_LATENCY_CONTRACT=pipelines/model/evaluation-contract-v9.toml`). The report's
  `limit_source` names `eval-contract-v9`.
- **Code.** A clean clone of `feature/cpu-contention-live-timings` at the commit that adds the
  identity table above, run from WSL's own disk, with `agent-runner-v8`. The commit is recorded
  in the report (`code_revision`).
- **Database.** A new dedicated database, `agentwatch_latency_v9`, created empty for the session
  and kept afterwards as evidence. The worker listens on `127.0.0.1:8091`, as before.
- **Model server CPU reading.** The `model-server-cgroup-reader` Compose service runs
  (`make cgroup-reader-up`) and the agent reads it
  (`AGENTWATCH_MODEL_SERVER_CGROUP_READER_URL=http://127.0.0.1:18090`), as the pair's training
  rows were recorded. The script does not record this variable, so the operator's notes record
  it.
- **Access.** The script's worker runs with `AGENTWATCH_AUTH_MODE=open`, exported by the
  operator and inherited by the worker, as [attribution serving](../attribution-serving.md)
  requires when no `AGENTWATCH_API_KEY` is set: the worker binds `127.0.0.1` only and holds no
  enterprise data. The first preflight, at 14:51Z on 2026-12-06, ran without it and was refused
  (the model status read returned `401`) before any agent ran: nothing was measured, and this
  line was added before the next preflight.
- **Operator host check.** Besides the script's `environment-before.txt` and
  `environment-after.txt`, the operator runs a host check immediately before the session (power,
  10 s of CPU use, busiest processes, windows open, browsers, launchers, overlays and file-sync
  clients, per-process GPU 3D use) and starts only on a pass, retrying every 2 minutes. Ollama is
  stopped before vLLM starts; the two never run together.

## After the session

- **Records.** The report's SHA-256 and UTC start and finish times, and a summary, are committed
  in a new folder beside this file, whatever the result. The report and session folders hold host
  paths, so they are kept with the operator's evidence and shared only as a redacted copy.
- **Calibration.** The pair is calibrated again (`make calibrate`, `split-v9+08abb3e976ce`,
  `eval-contract-v9`, `overhead-evidence-v11`) with that report as `LATENCY_REPORT` and
  `LATENCY_SHA256`, and the result is recorded whatever the gates show. No threshold changes.
- **No promotion by this file.** Registration follows `registry.toml`; this declaration promotes
  nothing.
