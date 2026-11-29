# Instrumentation overhead report (A07)

Status: A07 report, 2026-11-29. Task A07, owner Akshayaa, partner reviewer Benoy. Judged under
[protocol `instrumentation-overhead-acceptance-v1`](instrumentation-overhead-protocol.md), with
`overhead-verdict-v1` (`agentwatch_data.overhead_verdict`) against `opt-contract-v2`, accepted
(`0981612d`): a 5% median wall-time budget, a 15% baseline coefficient of variation (CV), and
the protocol's sampling coverage limits. Thresholds were declared on 2026-11-16, before any
measurement, and were not changed.

## Summary

| Measurement | Host | Verdict | Coverage |
| --- | --- | --- | --- |
| Sustained sampling, GPU vLLM (`resource-sampling-overhead-v2`) | RTX 5070 Laptop, WSL2, clean (2026-11-24) | `within_budget` | `met` (2026-11-20) |
| Sustained sampling, GPU Ollama (`resource-sampling-overhead-v1`) | RTX 5070 Laptop, WSL2, browsers open | `inconclusive` | `met` |
| Per-step instrumentation (`agent-overhead-v1`) | Apple M2, 1-CPU container, quiet (series 2) | `within_budget` | `not_evaluated`, as the protocol expects |
| | same container, under memory pressure (series 1) | `inconclusive` | `not_evaluated` |
| Sustained sampling, CPU Ollama (`resource-sampling-overhead-v1`) | Apple M2, 1-CPU container, quiet (series 2) | `inconclusive` | `met` |
| | same container, under memory pressure (series 1) | `inconclusive` | `not_met` |

- Two measurements are `within_budget`: sustained sampling with vLLM on the GPU laptop, and
  per-step instrumentation in the CPU container on a quiet host (−0.02% and +0.31%, both
  intervals below +2.7%).
- No measurement is `over_budget`. Every `inconclusive` verdict comes from baseline variability
  or an interval that reaches the 5% budget, not from a measured increase above it.
- Sustained CPU sampling on the quiet host measured +2.38% and +5.35%. The second attempt's
  interval, −0.01% to +9.18%, includes the budget, so this is the closest any measurement came
  to it. It is `inconclusive`, not `over_budget`, and should be measured again on a quieter or
  native Linux host before CPU experiments rely on it.
- The CPU container was measured twice. Series 1 ran under heavy memory pressure (swapping, a
  browser and other applications open, on battery), and its results could not decide anything.
  Series 2 repeated it with the same protocol and settings on a quiet host. Both series are
  reported; series 1 was not discarded.

A negative relative increase is reported as measured; it does not mean that instrumentation
speeds anything up.

## Sustained sampling on the GPU laptop (Benoy)

Host: RTX 5070 Laptop GPU under WSL2. Model `qwen3:1.7b` (Ollama) and `Qwen/Qwen3-1.7B`
pinned to revision `70d244cc86cc` (vLLM v0.32.0), 0.25 s sampling interval, 30 pairs per attempt.
The full settings notes travelled with the shared evidence; the figures below are from the
records in the [project checklist](project-checklist.md).

**2026-11-20**, host label `benoy-rtx5070-wsl2`, re-judged on 2026-11-23 from the same files
under `opt-contract-v2` as `rtx5070-laptop-wsl2`, with every figure unchanged. Browsers stayed
open on the measured GPU, which the contract's deviation rule (#109) later excluded from
promotion.

| Measurement | Attempt | Status | `r` [95% interval] | Attempt verdict |
| --- | --- | --- | --- | --- |
| GPU vLLM, `-v2` (DCGM and GPM probes) | 1 | completed | +2.63% [+1.42%, +3.52%] | `within_budget` |
| | 2 | completed | +0.68% [−0.95%, +3.58%] | `within_budget` |
| GPU Ollama, `-v1` | 1 | completed | +1.40% [−0.29%, +2.84%] | `within_budget` |
| | 2 | completed | −0.72%, baseline CV 0.716 | `inconclusive` |

- Combined: GPU vLLM `within_budget`; GPU Ollama `inconclusive`. Ollama attempt 2's
  variability came from two unsampled requests of 1.2 to 1.4 s; the cause was not identified.
- Replies were identical in both conditions (43 tokens with Ollama, 22 with vLLM), so reply
  length does not affect the wall-time comparison.
- Coverage `met` in all four attempts: 30 to 60 measured gaps, interval median 0.2502 to
  0.2503 s, maximum at most 0.2519 s, no missed or late rounds. Every gap comes from requests
  of 0.28 to 0.37 s. With `--gpm-file`, each sampler's first GPM window is a baseline, so GPM was
  measured in 27 to 28 of 60 samples; DCGM profiling fields were unavailable throughout (WSL2).

**2026-11-24, clean re-measurement of GPU vLLM** (main `f5f4fdd`, label `rtx5070-laptop-wsl2`),
with browsers and other applications closed. Only the Windows display processes and the
operator's VS Code held GPU contexts, the same list before and after the attempts. Same
settings as before.

| Attempt | Status | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- |
| 1 | completed | +1.13% [−0.50%, +3.17%] | 0.026 | `within_budget` |
| 2 | completed | +0.80% [+0.63%, +1.15%] | 0.016 | `within_budget` |

Combined: `within_budget`, re-judged on 2026-11-25 under the accepted contract (`0981612d`)
with every figure unchanged. The checklist records the SHA-256 of every attempt and verdict
file. GPU Ollama was not re-measured with browsers closed, so its verdict stays the
2026-11-20 one.

## CPU container (Akshayaa)

Recorded settings, the same for both series:

- Repository commit `d84e0b6` (main), run from a clean export of that commit.
- Apple M2 laptop, 8 GB memory. Docker Desktop, Linux VM kernel `7.0.14-linuxkit`, 8 virtual
  CPUs, 3.8 GiB.
- Runner: `ghcr.io/astral-sh/uv:python3.13-bookworm` (`sha256:47965cdc…`), Python 3.13.11,
  in its own container with `--cpus 1` (`cpu.max 100000 100000`), cgroup v2 and host PSI
  readable. Five CPU metrics; the GPU probes record `unsupported` (no NVML), which the
  attempts keep as unsupported, not zero.
- `overhead`: live API (the ingestion worker) and a throwaway PostgreSQL 17 on a private
  Docker network, so no contributor's history was touched. Ollama was not running.
- `sampling-overhead`: Ollama 0.35.1 (`ollama/ollama@sha256:292ee794…`, the Compose image)
  with `OLLAMA_NUM_PARALLEL=1` and `OLLAMA_MAX_LOADED_MODELS=1` and a 3 GB memory limit, model
  `qwen3:1.7b` (`8f68893c685c`, Q4_K_M), CPU only. Default chat options: temperature 0, `num_ctx`
  4096, `num_predict` 512. Request `a1ad58805f70…`. The API and its database were stopped.
- No contention injectors.

Host conditions, recorded before and after every attempt:

| Series | Host label | Power | Other applications | Swap in use |
| --- | --- | --- | --- | --- |
| 1 | `m2-docker-cpu1` | battery | a browser, a messaging app, the operator's editor | 3.6 to 6.4 GB |
| 2 | `m2-docker-cpu1-series2` | mains | Finder and the operator's editor only | 1.9 to 2.1 GB |

Series 2 is a clean re-measurement, as the GPU vLLM measurement was re-measured with browsers
closed on 2026-11-24. The protocol allowed no further attempts in series 1 (each measurement
had two completed attempts), so series 2 is reported under its own host label and is not
combined with series 1.

### Per-step instrumentation (`agent-overhead-v1`)

| Series | Attempt | Time (UTC) | Median, uninstrumented → instrumented | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- | --- | --- |
| 2 | 1 | 17:10:15–17:10:23 | 0.0880 → 0.0880 s | −0.02% [−0.85%, +0.55%] | 0.058 | `within_budget` |
| 2 | 2 | 17:10:23–17:10:30 | 0.0876 → 0.0879 s | +0.31% [−0.09%, +2.62%] | 0.057 | `within_budget` |
| 1 | 1 | 05:53:18–05:53:30 | 0.1028 → 0.1022 s | −0.55% [−11.36%, +12.63%] | 0.350 | `inconclusive` (CV) |
| 1 | 2 | 05:53:34–05:53:41 | 0.0899 → 0.1019 s | +13.34% [−3.07%, +15.21%] | 0.080 | `inconclusive` (interval includes 5%) |

- Combined: series 2 `within_budget`; series 1 `inconclusive`. Every attempt completed with 30
  pairs, and none was rerun.
- Runner CPU per repetition rose by 1.5 to 1.6 ms in series 2 (0.7 → 2.2 and 0.4 → 2.0 ms) and
  by 1.6 to 3.9 ms in series 1. The added CPU is real but small next to the ~88 ms workload;
  A04 measured +4.2 to +5.3 ms.
- p90 wall time, series 2: 0.092 → 0.091 s and 0.091 → 0.092 s.
- Live delivery was complete in every attempt (240 records each, none refused).
- Coverage `not_evaluated` (0 measured gaps): each instrumented repetition starts its own
  sampler, which reads once, and the ~0.09 s workload ends before a second round. The protocol
  expects this; it is a property of the workload, not missing evidence.

### Sustained sampling, CPU Ollama (`resource-sampling-overhead-v1`)

| Series | Attempt | Time (UTC) | Status | Median, unsampled → sampled | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 2 | 1 | 17:10:36–17:20:09 | completed | 8.25 → 8.45 s | +2.38% [−4.64%, +12.24%] | 0.187 | `inconclusive` (CV) |
| 2 | 2 | 17:20:10–17:29:31 | completed | 8.43 → 8.88 s | +5.35% [−0.01%, +9.18%] | 0.133 | `inconclusive` (interval includes 5%) |
| 1 | 1 | 05:53:57–06:19:05 | completed | 13.70 → 12.98 s | −5.27% [−31.93%, +20.34%] | 0.934 | `inconclusive` (CV) |
| 1 | 2 | 06:19:13–07:09:58 | failed: `TimeoutError` after 29 of 60 measured requests | n/a | n/a | n/a | `not_evaluated` |
| 1 | 3 | 16:36:53–16:51:35 | completed | 8.78 → 9.31 s | +6.02% [−29.13%, +43.83%] | 0.476 | `inconclusive` (CV) |

- Combined: `inconclusive` in both series. Series 2 had two completed attempts and none was
  rerun. In series 1, attempt 2 failed when a model request timed out on the overloaded host;
  that is treated as an infrastructure failure, so attempt 3 was made, as the protocol allows
  (at most four attempts). Attempt 2's file is kept as `not_evaluated` with its error.
- Series 2 attempt 1 missed the CV limit narrowly (0.187 against 0.15). Attempt 2 passed it, but
  its interval runs from −0.01% to +9.18%: the measured increase is near the budget and not
  resolved either way.
- Request times for the same request: 7.1 to 13.2 s in series 2, against 7.8 to 94 s in series
  1. Ollama's own duration accounts for all but at most 23 ms of each request in series 2, so
  the time is model inference on the host, not runner overhead.
- Replies were identical in every request of every attempt (22 tokens, one reply digest), so
  reply length does not explain the differences.
- Coverage, series 2: `met` in both attempts. 1,060 and 1,061 measured gaps, interval median
  0.250 s, largest gap 0.286 and 0.309 s (limit 0.5 s), no missed or late rounds.
- Coverage, series 1: `not_met` in every attempt. The interval median met its limit (0.250 s)
  and no round was missed, but the largest gap was 1.66 s, 9.79 s and 1.06 s, with 2 to 50 late
  rounds: a single sampling round took that long (`round_wall_max_seconds`), so the sampler
  thread itself was stalled, not merely late.
- Sampler thread CPU per round: 2.1 and 2.0 ms in series 2, against 3.8 to 14.9 ms in series 1
  (the GPU laptop's A04 figure was 2.8 to 3.6 ms).

## Data-quality notes (for Akshay)

- **Memory pressure distorts both timing and sampling.** In series 1 the CPU host was swapping
  heavily (8 GB of memory, 4 GB given to the Docker VM, other applications open, on battery).
  Request times for one identical request varied by an order of magnitude (7.8 to 94 s), and
  sampling rounds stalled for up to 9.8 s. On the same host with applications closed and on
  mains power (series 2), request times stayed within 7.1 to 13.2 s and the largest sampling
  gap was 0.31 s. Runs recorded under memory pressure should not be pooled with quiet ones.
- **Stalls are flagged by `interval_max`, not by missed rounds.** Series 1 counted no missed
  round although the sampler stalled for seconds; only the `interval_max` coverage check flagged
  it. Consumers of coverage should read the failed checks, not the missed-round count alone.
- **Unavailable signals.** GPU probes on a host without NVML record `unsupported` in every
  round, kept distinct from zero. DCGM profiling fields were unavailable throughout on WSL2,
  and GPM's first window per sampler is a baseline (27 to 28 of 60 samples measured).
- **Short steps.** `agent-overhead-v1`'s workload is shorter than one sampling interval, so its
  coverage is `not_evaluated` by design; sustained coverage comes from `sampling-overhead` and
  full runs.
- **Failed attempts are kept.** Series 1 sampling attempt 2 timed out after 29 of 60 measured
  requests; its file is kept as `not_evaluated` with its error.

## For O01 and O06 (for Rohit)

- The instrumentation overhead gate (`max_median_instrumentation_overhead`, 5%) has one passing
  verdict for sustained sampling: GPU vLLM on the RTX 5070 laptop, `within_budget` under the
  accepted contract (`0981612d`). The O06 evaluation already used it.
- Per-step instrumentation is `within_budget` in the quiet CPU container. It covers the sampler,
  live delivery and one step's lifecycle around a ~0.09 s test suite, not sustained sampling,
  so it does not stand in for a sampling verdict.
- GPU Ollama and CPU Ollama sampling are `inconclusive`: they neither pass nor fail the gate.
  An experiment on Ollama, or on a CPU host, has no passing sampling verdict, so it cannot pass
  the instrumentation gate until a new measurement on a quiet host is `within_budget`. CPU
  sampling measured +2.4% and +5.4%, so a CPU measurement may need more repetitions or a
  quieter, native Linux host to resolve.
- No result here covers cloud hardware, an L4, a native Linux host, or live delivery under
  sustained sampling.

## Evidence

The attempt files, verdict reports and settings notes are not in the repository. Benoy's GPU
evidence and its SHA-256 values are recorded in the [project checklist](project-checklist.md).
The CPU evidence, both series, is prepared for sharing as a `redact` copy, zipped with
`zip -r -X`, that `check-redaction` (#113) reported `clean` (27 files, 0 findings) and that was
reviewed by hand; SHA-256:

- `a07-cpu-evidence-20261129.zip`: `30c166e90d02fa635d05b2a122debb0f55ebb5eae98939bae4e7d6341b5fedbd`
- `attempt-notes.json` (the recorded settings and conditions): `d7eee5eabf3a24e903a98247978bf2c86d55eb40e9e768de641977dc38db919b`
- Series 2:
  - `attempts-series2/overhead-attempt-1/…-cfaea5/overhead.json`: `46af8beeb9a4ef3fc21490d98c69fb41e1efa3ec2b0d1c8378ae351f8284ec7e`
  - `attempts-series2/overhead-attempt-2/…-05b0eb/overhead.json`: `1d5ea97f80de1fa612e22b14f04cc7c62719f50ada7bd186698efadbfbaab9ca`
  - `attempts-series2/sampling-attempt-1/…-a183f8/sampling-overhead.json`: `0ca40d565a7bc8bcef8b1918339097a698db83256011e0762b3310abab3d2668`
  - `attempts-series2/sampling-attempt-2/…-18d73e/sampling-overhead.json`: `4cfa29cd1b2fc4ae619aaf6179fc905312ff4105a366894a8babb47c4bc168cb`
  - `verdicts-series2/overhead/overhead-verdict.json`: `da41a00ab09a6506699d82071c717009bae28578f91421f6ab63402f3a4b6151`
  - `verdicts-series2/sampling/overhead-verdict.json`: `e9785f8515e76389e88d1251ad722b5a8225d4a353bce327f8eb4c0b7e8af8e5`
- Series 1:
  - `attempts-series1/overhead-attempt-1/…-c398a9/overhead.json`: `1be21d32ae0e3a9fa8d11dd0879cc21aefc5384de0b53fc78b0167b19c1aadf1`
  - `attempts-series1/overhead-attempt-2/…-aee880/overhead.json`: `f015c5acc6a22dd4e3e69a085e7aed95852c9d4069f8f555267b6b08b49f5020`
  - `attempts-series1/sampling-attempt-1/…-1cae89/sampling-overhead.json`: `21900b3ca9f4dc8e97466ad95df3f0819cc784d15afa67d267f647020a6f9396`
  - `attempts-series1/sampling-attempt-2/…-38a8b1/sampling-overhead.json`: `43e02125591681a3be11c4498c318f027f2fe47b1cc7c5fa699616f791f7a922`
  - `attempts-series1/sampling-attempt-3/…-d8b6d5/sampling-overhead.json`: `809adc63e0b5a9313db19d22611547807fe79b494a28325910effc74174397e8`
  - `verdicts-series1/overhead/overhead-verdict.json`: `db2a62a85473e0abc32b8f74c4f0767b80a8b668de6b99f6dc0809b54b89fd89`
  - `verdicts-series1/sampling/overhead-verdict.json`: `fa5151a6037a7e65e92b9523f073ce51c33b146fb525294334c72e32df42e926`

`redact` made no replacements, so each attempt file is byte-for-byte the measured one (its hash
matches the verdict's `source_sha256`). The host-condition notes taken during the attempts
(process lists, power and swap figures) hold local paths, so they are summarised in
`attempt-notes.json` and not shared.

## Limitations

- One laptop GPU and one CPU container on a laptop. A container under Docker Desktop is not a
  native Linux host, a GKE node or an L4, and host PSI there covers the Docker VM.
- The CPU container's two series differ in host conditions, not settings; they are reported
  separately and not combined. Series 2 is the clean result; series 1 shows the same host
  under memory pressure.
- GPU Ollama was measured only with browsers open on the GPU.
- `agent-overhead-v1` measures per-step instrumentation on a ~0.09 s workload, not sustained
  sampling. In `sampling-overhead`, each sampled request starts its own sampler, which reads
  immediately, so sampling is front-loaded compared with a long run.
- Live delivery under sustained sampling is not measured by either command.
