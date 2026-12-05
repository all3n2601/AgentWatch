# Instrumentation overhead acceptance protocol, version 3

Status: declared 2026-12-05, before any measurement under it. Proposed by Benoy Joseph
(benoyj20) on 2026-12-05. Accepted only through approval of the pull request that adds it by
the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb); until both approve, it is a proposal. Protocol
version `instrumentation-overhead-acceptance-v3`. Version 2 is
[`instrumentation-overhead-acceptance-v2`](instrumentation-overhead-protocol-v2.md). It is kept
unchanged, with its 2026-12-04 results in
[`docs/instrumentation-overhead/2026-12-04/`](instrumentation-overhead/2026-12-04/README.md).

## Why a third version

1. **The instrumentation changes.** `feature/final-sample-at-run-close` takes one final resource
   sample when a run's sampler stops, after every step has reached its terminal event. Then
   every step has a reading at or after its finish, for the step-features-v2 counter brackets.
   The v2 verdicts measured the instrumentation before that change, so they do not cover data
   recorded with it. The repository rules require a new overhead measurement whenever sampling or
   instrumentation changes.
2. **v2's measurement 2 contradicted itself.** It said "with GPU device arguments" and named
   `resource-sampling-overhead-v1`. In the code, either GPU device argument (`--dcgm-url` or
   `--gpm-file`) adds service probes and makes the run `resource-sampling-overhead-v2`. On
   2026-12-04, four Ollama attempts followed the wording and were not the declared measurement.
   v3 states the arguments exactly.

## Unchanged from version 2

The following apply word for word, as v2 states them:

- budget and decision rule;
- sampling coverage;
- identical settings, shared evidence and redaction, and outputs;
- the gate rule (all three combined verdicts `within_budget`);
- attempts and their limits;
- host conditions;
- deviations.

Thresholds must not be tuned after results are seen.

The attempt count starts at zero under v3. Attempts measured under v2 are never counted for v3.

## Measurements the gate requires

All on one host, the RTX 5070 Laptop with WSL2, host label `rtx5070-laptop-wsl2`, from a clean
clone of a commit that includes the final sample at run close:

| # | Measurement | Command | Protocol |
| --- | --- | --- | --- |
| 1 | Per-step instrumentation | `python -m agentwatch_agent overhead`, in WSL Ubuntu, against an ingestion API run in WSL on a dedicated database | `agent-overhead-v1` |
| 2 | Sustained sampling, GPU Ollama | `sampling-overhead --model-backend ollama --model qwen3:1.7b`, against the pinned GPU Ollama, **with no `--dcgm-url` and no `--gpm-file`**; `AGENTWATCH_DCGM_URL` and `AGENTWATCH_GPM_FILE` unset | `resource-sampling-overhead-v1` |
| 3 | Sustained sampling, GPU vLLM | `sampling-overhead --model-backend vllm` with the pinned model, against vLLM at `cfg-default` (`max-num-seqs` 2, GPU memory 0.6), **with `--dcgm-url` and `--gpm-file`** | `resource-sampling-overhead-v2` |

Before the first attempt of a measurement, the operator checks that its output names the protocol
in the table. An attempt whose output names another protocol is not this measurement. It is
reported and never counted toward the verdict. Under the rule protocol v2 gained in its
2026-12-05 clarifications (#128), a launched attempt still uses one of the attempt limit's slots,
whatever it recorded.

Every attempt must also show that it measured the final sample:
- **Measurement 1:** the output names runner version `agent-runner-v5` or later.
- **Measurements 2 and 3:** the output reports `sampling.final_rounds` greater than zero. The
  `sampling-overhead` output records no runner version, so this field is the only sign.

An attempt that does not show the final sample measured the earlier instrumentation. It is
reported and never counted toward the verdict, and, as above, it still uses a slot.

The order is measurement 1, then 2, then 3. Measurement 1 runs with no model server. Ollama and
vLLM never run together. The DCGM exporter runs only for measurement 3.

## Host conditions, in addition to v2's

- The native Windows Ollama app is not running. It holds the GPU and the default Ollama port.
- No GPU workload other than the measured model server is running in Docker.

## Limitations

These are v2's limitations. In addition, the per-step measurement exercises one short fixture.
On that fixture the final sample adds at most one sampling round per run, which may fall below
the measurement's resolution.
