# Instrumentation overhead acceptance protocol, version 5

Status: declared 2026-12-05, before any measurement under it, on the local branch
`feature/model-server-cpu-stall`. Proposed by Benoy Joseph (benoyj20) with `step-features-v3` and accepted only through approval
of the pull request that adds it by the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb); no measurement under it
exists. Protocol version
`instrumentation-overhead-acceptance-v5`. Version 4 is
[`instrumentation-overhead-acceptance-v4`](instrumentation-overhead-protocol-v4.md). It is kept
unchanged, and so are its results.

## Why a fifth version

**The instrumentation changes.** `agent-runner-v6`
([ADR 0022](adr/0022-step-features-v3-model-server-cpu-stall.md)) reads the model server
container's cgroup `cpu.pressure` just before and just after every model call, through the
`model-server-cgroup-reader` Compose service, when a reader is configured. Each read takes about
1 ms. It is on the model call's path, and the reader runs on the same host as the model server.
The v4 verdicts measured the instrumentation without these reads, so they do not cover data
recorded with them. The repository rules require a new overhead measurement whenever
instrumentation changes. `step-features-v3` and `eval-contract-v7` depend on that data.

The measurement tools record the reads under new protocol names. `sampling-overhead
--model-server-cgroup-reader` brackets each sampled request with the two readings a run takes
around a model call. Both reads are inside the request's timed wall, so their time counts as
overhead. Unsampled requests take none. The output names `resource-sampling-overhead-v3` (v1's
probes plus the readings) or `resource-sampling-overhead-v4` (v2's probes plus the readings).

## Unchanged from version 4

Everything in v4 applies word for word, except the measurement table below and the
instrumentation each attempt must show. That covers:

- v4's line-ending check for the attempt script;
- its host conditions and v3's added host conditions;
- the rules v4 carries from v3 and v2: budget and decision rule, sampling coverage, identical
  settings, shared evidence and redaction, outputs, the gate rule (all three combined verdicts
  `within_budget`), attempts and their limits, and deviations;
- v4's rule that its verdicts are put forward for acceptance whatever they are, and that no
  further version re-measures a result without the owner's decision.

Thresholds must not be tuned after results are seen. The attempt count starts at zero under v5.
Attempts measured under v4 or earlier are never counted for v5.

## Measurements the gate requires

All on one host, the RTX 5070 Laptop with WSL2, host label `rtx5070-laptop-wsl2`, from a clean
clone of a commit that includes `agent-runner-v6`. For measurements 2 and 3, the cgroup reader
runs first (`make cgroup-reader-up`, on Windows), and the model server's container publishes the
port the command calls.

| # | Measurement | Command | Protocol |
| --- | --- | --- | --- |
| 1 | Per-step instrumentation | `python -m agentwatch_agent overhead`, in WSL Ubuntu, against an ingestion API run in WSL on a dedicated database | `agent-overhead-v1` |
| 2 | Sustained sampling and edge readings, GPU Ollama | `sampling-overhead --model-backend ollama --model qwen3:1.7b --model-server-cgroup-reader http://127.0.0.1:18090`, against the pinned GPU Ollama in `agentwatch-ollama-1`, **with no `--dcgm-url` and no `--gpm-file`**; `AGENTWATCH_DCGM_URL` and `AGENTWATCH_GPM_FILE` unset | `resource-sampling-overhead-v3` |
| 3 | Sustained sampling and edge readings, GPU vLLM | `sampling-overhead --model-backend vllm --model-server-cgroup-reader http://127.0.0.1:18090` with the pinned model, against vLLM in `agentwatch-vllm-1` at `cfg-default` (`max-num-seqs` 2, GPU memory 0.6), **with `--dcgm-url` and `--gpm-file`** | `resource-sampling-overhead-v4` |

Before the first attempt of a measurement, the operator checks that its output names the protocol
in the table. An attempt whose output names another protocol is not this measurement. It is
reported and never counted.

Every attempt must also show that it measured the `agent-runner-v6` instrumentation:

- **Measurement 1:** the output names runner version `agent-runner-v6` or later. The per-step
  workload has no model call, so it takes no edge reading. It is re-measured because every
  recorded run needs a per-step verdict for its runner.
- **Measurements 2 and 3:** the output names runner version `agent-runner-v6` or later and
  reports `sampling.final_rounds` greater than zero. Its `model_server_cpu.identity.status` is
  `resolved`, and `model_server_cpu.read_latency.reads` is twice the sampled requests (60 for
  30 repetitions). A failed read still counts as a read; its timing is still measured.
  `sampling-overhead` refuses to start when the container cannot be resolved, so no attempt
  measures the readings without reading.

An attempt that does not show this measured other instrumentation. It is reported and never
counted.

The order is measurement 1, then 2, then 3. Measurement 1 runs with no model server. Ollama and
vLLM never run together. The DCGM exporter runs only for measurement 3. The cgroup reader runs
for measurements 2 and 3, and nothing else reads it.

## Host conditions, in addition to v4's

- The `model-server-cgroup-reader` container is the pinned image the commit's Compose file
  names, started with `make cgroup-reader-up`.
- No recording, replay batch or other agent run uses the reader during an attempt.

## Limitations

These are v4's limitations. In addition:

- The edge reads add load on the model server's host: the reader's request handling and the
  kernel's PSI file. The sampled wall includes the reads but does not separate their effect on
  the model server's own timing.
- Measurement 1's per-step fixture has no model call, so the per-step verdict does not exercise
  the edge readings. Measurements 2 and 3 exercise them on one request shape.
- With 30 sampled requests per attempt, each attempt has 60 reads. A slow read under contention
  would be rare here, because the measurement runs with no injected contention.
