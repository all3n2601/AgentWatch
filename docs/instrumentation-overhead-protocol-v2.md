# Instrumentation overhead acceptance protocol, version 2

Status: declared 2026-12-04, before any measurement under it. Decided by Benoy (repository
owner). Protocol version `instrumentation-overhead-acceptance-v2`. Version 1 is
[`instrumentation-overhead-acceptance-v1`](instrumentation-overhead-protocol.md), kept
unchanged with its results in [the A07 report](instrumentation-overhead-report.md).

## Why a second version

Under v1, the three `within_budget` verdicts each carry a protocol deviation:

- GPU vLLM sampling on 2026-11-20 had browsers open on the measured GPU.
- Its 2026-11-24 rerun used attempts beyond the attempt limit.
- The per-step series 2 on the M2 container started a new series after host conditions changed,
  beyond the attempt limit.

All other v1 verdicts are `inconclusive`. The evaluation contract's
`instrumentation_overhead` gate counts only verdicts measured within their protocol with no
deviation; that is the strict decision recorded in `pipelines/model/overhead-evidence.toml`. So
no v1 verdict can count, and v1's attempt limits are used up. Version 2 restarts the attempt
count, says exactly which host conditions an attempt needs, and names the measurements the gate
requires.

## Unchanged from version 1

These sections of [v1](instrumentation-overhead-protocol.md) apply word for word; their
thresholds must not be tuned after results are seen:

- **Budget:** 5% median wall-time increase, with the 95% interval's upper bound at most 5% for
  `within_budget`, and the 15% baseline coefficient of variation.
- **Decision rule:** paired bootstrap of the relative median increase, 10,000 resamples, recorded
  seed; per-attempt and combined verdicts; grouping by settings and host label.
- **Sampling coverage:** limits, `not_evaluated` below 10 measured gaps. The code still
  identifies these limits as `instrumentation-overhead-acceptance-v1` (`sampling_limits.py`)
  because they are the same.
- **Identical settings** recorded for each GPU attempt, **shared evidence and redaction**, and
  **outputs**.

The verdict is computed by `python -m agentwatch_data.overhead_verdict`, which records
`instrumentation-overhead-acceptance-v2` by default. With `--acceptance-protocol
instrumentation-overhead-acceptance-v1`, it re-judges v1 results under the same rule.

## Measurements the gate requires

All on one host, the RTX 5070 Laptop with WSL2, host label `rtx5070-laptop-wsl2`:

| # | Measurement | Command | Protocol |
| --- | --- | --- | --- |
| 1 | Per-step instrumentation | `python -m agentwatch_agent overhead`, in WSL Ubuntu | `agent-overhead-v1` |
| 2 | Sustained sampling, GPU Ollama | `sampling-overhead` with GPU device arguments, against the pinned GPU Ollama | `resource-sampling-overhead-v1` |
| 3 | Sustained sampling, GPU vLLM | `sampling-overhead` with the vLLM model arguments, against vLLM at its `cfg-default` settings (`max-num-seqs` 2, GPU memory 0.6) | `resource-sampling-overhead-v2` |

**Gate rule:** the `instrumentation_overhead` gate passes only when all three combined verdicts
are `within_budget`. It fails if any is `over_budget`. Otherwise it is inconclusive.

Measurement 1 ran in a 1-CPU M2 container under v1. Here it runs in WSL Ubuntu on the laptop
(16 CPUs). The two hosts are not combined.

## Attempts

As in v1:
- two planned attempts per measurement;
- at most four, the extra two only after infrastructure failures;
- every attempt is reported, and none is discarded or replaced because of its result.

The count starts at zero under v2.

The order is measurement 1, then 2, then 3. Ollama and vLLM never run together, because 8 GB of
GPU memory holds one model server. Contention injectors stay off.

## Host conditions for every attempt

Immediately before each attempt, the operator's session records a host check in the attempt
notes. It covers:
- UTC time and power state;
- total CPU use over 10 s and the busiest processes;
- windows open;
- per-process GPU 3D-engine use.

**Allowed while an attempt runs:**
- the Windows display compositor (`dwm`);
- the operator's editor (VS Code) and terminal, left idle;
- the measured stack itself: Docker Desktop with the AgentWatch PostgreSQL container, the model
  server under test, and WSL.

**Required:**
- the laptop on AC power;
- no other application using the GPU above 0.1%;
- no browser, game launcher, game overlay or file-sync client running;
- nothing else running in WSL.

If the check fails, the attempt is not started. Nothing has been measured, so no attempt is
used.

If a condition breaks during an attempt, the attempt finishes and is reported, marked
**deviated**, with what changed and when. Examples: a closed application restarts, or the
laptop leaves AC power. A deviated attempt uses one of the four slots. A combined verdict that
includes a deviated attempt is reported, but it cannot be accepted as overhead evidence for
promotion.

## Limitations

- One laptop GPU in WSL2. The results do not establish cloud, GKE or L4 behaviour.
- `agent-overhead-v1` measures per-step cost around a short fixture, not sustained sampling.
- The display compositor and an idle editor share the GPU in every attempt. That is declared
  here, not a deviation, and it is part of the measured conditions.
