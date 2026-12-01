# Instrumentation overhead report (A07)

Status: A07 report, 2026-11-29. Task A07, owner Akshayaa, partner reviewer Benoy. Judged under
[protocol `instrumentation-overhead-acceptance-v1`](instrumentation-overhead-protocol.md), with
`overhead-verdict-v1` (`agentwatch_data.overhead_verdict`): a 5% median wall-time budget, a 15%
baseline coefficient of variation (CV), and the protocol's sampling coverage limits. Thresholds
were declared on 2026-11-16, before any measurement, and were not changed.

The contract each verdict was judged under:

| Results | Contract |
| --- | --- |
| GPU, 2026-11-20 (vLLM and Ollama, browsers open) | `opt-contract-v1`, re-judged on 2026-11-23 under the proposed `opt-contract-v2` (`8e9bba65`) |
| GPU vLLM, browsers closed, 2026-11-24 | proposed `opt-contract-v2` (`8e9bba65`), re-judged on 2026-11-25 under the accepted `opt-contract-v2` (`0981612d`) |
| CPU container, both series, 2026-11-29 | accepted `opt-contract-v2` (`0981612d`) |

The budget and CV limit are the same in all three, so no verdict depends on which one applied.
The protocol notes that results judged before acceptance need no restatement.

## Summary

| Measurement | Host and conditions | Verdict | Coverage |
| --- | --- | --- | --- |
| Sustained sampling, GPU vLLM (`resource-sampling-overhead-v2`) | RTX 5070 Laptop, WSL2; 2026-11-20, browsers open (within the attempt limit) | `within_budget` | `met` |
| | same laptop; 2026-11-24 rerun, browsers closed (display processes and VS Code on the GPU; attempts 3 and 4, a deviation) | `within_budget` | not reported for these attempts |
| Sustained sampling, GPU Ollama (`resource-sampling-overhead-v1`) | RTX 5070 Laptop, WSL2; 2026-11-20, browsers open | `inconclusive` | `met` |
| Per-step instrumentation (`agent-overhead-v1`) | Apple M2, 1-CPU container; series 1 (battery, more applications open) | `inconclusive` | `not_evaluated`, as the protocol expects |
| | same container; series 2 (mains, applications closed) | `within_budget` | `not_evaluated` |
| Sustained sampling, CPU Ollama (`resource-sampling-overhead-v1`) | Apple M2, 1-CPU container; series 1 (battery, more applications open, high swap) | `inconclusive` | `not_met` |
| | same container; series 2 (mains, applications closed) | `inconclusive` | `met` |

- Three verdicts are `within_budget`, and each rests on attempts that deviate from the protocol
  (see [Protocol deviations](#protocol-deviations)):
  - GPU vLLM sampling, 2026-11-20 (within the attempt limit; browsers open on the GPU): +2.63%
    and +0.68%, intervals up to +3.58%.
  - GPU vLLM sampling, 2026-11-24 rerun (attempts 3 and 4; display processes and VS Code on the
    GPU): +1.13% and +0.80%, intervals up to +3.17%.
  - Per-step instrumentation in the CPU container, series 2: −0.02% and +0.31%, intervals up
    to +2.62%.
- No interval lies wholly above 5%, so nothing is `over_budget`. Point estimates above 5% did
  occur and were not resolved: +13.34% (series 1 per-step, attempt 2), +6.02% (series 1
  sampling, attempt 3) and +5.35% (series 2 sampling, attempt 2). Their verdicts are
  `inconclusive`. They do not show the overhead to be under budget.
- CPU sampling is `inconclusive` in both series (+2.38% and +5.35% in series 2) and should be
  measured again, on a quieter or native Linux host and under a protocol that allows it, before
  CPU experiments rely on it.

A negative relative increase is reported as measured; it does not mean that instrumentation
speeds anything up.

## Protocol deviations

The protocol allows at most four attempts per measurement and host (two planned, plus at most
two after infrastructure failures), and nothing else may run on the measured GPU or in the
measured container during an attempt. Every measurement here deviates in at least one way:

- **GPU, 2026-11-20 (vLLM and Ollama):** display applications and browsers held contexts on the
  measured GPU in all four attempts. The GPU Ollama verdict rests only on these attempts.
- **GPU vLLM, 2026-11-24:** two more attempts on the same host and label
  (`rtx5070-laptop-wsl2`), after the 2026-11-20 attempts, measured with browsers closed. They
  did not follow infrastructure failures, so GPU vLLM has four attempts on this host. Windows
  display processes and the operator's VS Code still held GPU contexts. The contract's
  deviation rule (#109) admits a verdict whose only deviation is those processes, but these
  attempts also go past the attempt limit, a second deviation, so the rule does not admit them.
- **CPU container, series 2:** two more attempts of each measurement on the same laptop and
  container, under a new host label (`m2-docker-cpu1-series2`), after series 1 was
  `inconclusive`. CPU sampling therefore has five attempts on this host (series 1: three, one of
  them failed on a timeout; series 2: two) and per-step instrumentation four (two and two).
  Series 2's attempts did not follow infrastructure failures. A separate host label keeps the
  verdict tool from combining the series; it does not make series 2 a separate host.

Why the extra attempts were made: in both cases the earlier attempts ran in host conditions that
disturbed the measurement: other applications on the measured GPU, which the protocol forbids,
and on the CPU host battery power, more applications open and 3.6 to 6.3 GiB of swap in use
where recorded, which the protocol does not address. The repeat changed only those conditions,
with the same commit, images, model and settings. The protocol defines no rule for a new series
after host conditions change. The earlier attempts are therefore the results that follow the
protocol's attempt limit; the later ones are reported in full beside them, and neither replaces
the other. A future protocol version should say when a change in host conditions allows a new
series.

## Sustained sampling on the GPU laptop (Benoy)

Host: RTX 5070 Laptop GPU under WSL2. Model `qwen3:1.7b` (Ollama) and `Qwen/Qwen3-1.7B`
pinned to revision `70d244cc86cc` (vLLM v0.32.0), 0.25 s sampling interval, 30 pairs per attempt.
The full settings notes travelled with the shared evidence; the figures below are from the
records in the [project checklist](project-checklist.md).

**2026-11-20**, host label `benoy-rtx5070-wsl2`, re-judged on 2026-11-23 from the same files
under `opt-contract-v2` as `rtx5070-laptop-wsl2`, with every figure unchanged. Display
applications and browsers held contexts on the measured GPU (a protocol deviation); the
contract's deviation rule (#109) later excluded these attempts from promotion.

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

**2026-11-24, GPU vLLM re-measured with browsers closed** (main `f5f4fdd`, label
`rtx5070-laptop-wsl2`; attempts 3 and 4 on this host, a protocol deviation). Only the Windows
display processes and the operator's VS Code held GPU contexts, the same list before and after
the attempts. Same settings as before.

| Attempt | Status | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- |
| 3 | completed | +1.13% [−0.50%, +3.17%] | 0.026 | `within_budget` |
| 4 | completed | +0.80% [+0.63%, +1.15%] | 0.016 | `within_budget` |

Combined: `within_budget`, re-judged on 2026-11-25 under the accepted contract (`0981612d`)
with every figure unchanged. The checklist records the SHA-256 of every attempt and verdict
file. GPU Ollama was not re-measured with browsers closed, so its verdict stays the
2026-11-20 one.

Coverage for the 2026-11-24 attempts is not reported here: this report uses the figures
recorded in the checklist, which do not include it, and the attempt files (whose
`sampling_coverage` holds it) were not checked for this report. The `met` coverage above comes
from the 2026-11-20 attempts.

## CPU container (Akshayaa)

Recorded settings, the same for both series:

- Repository commit `d84e0b6` (main), run from a clean export of that commit.
- Apple M2 laptop, 8 GiB memory. Docker Desktop, Linux VM kernel `7.0.14-linuxkit`, 8 virtual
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

Host conditions. Power and the most active processes were recorded before and after every
attempt (series 1 sampling attempt 2 has no after note: it failed). Swap was recorded before and
after every series 2 attempt, but in series 1 only during sampling attempt 2 and before and
after sampling attempt 3; the per-step attempts and sampling attempt 1 of series 1 have no swap
reading.

| Series | Host label | Power | Other applications | Swap in use, where recorded |
| --- | --- | --- | --- | --- |
| 1 | `m2-docker-cpu1` | battery | a browser, a messaging app, the operator's editor | 3.6 to 6.3 GiB |
| 2 | `m2-docker-cpu1-series2` | mains | Finder and the operator's editor only | 1.9 to 2.1 GiB |

Series 2 is a protocol deviation (see [Protocol deviations](#protocol-deviations)). It is
reported under its own host label and is not combined with series 1.

### Per-step instrumentation (`agent-overhead-v1`)

| Series | Attempt | Start–end (UTC) | Median, uninstrumented → instrumented | p90 | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | 2026-11-29 05:53:18–05:53:30 | 0.1028 → 0.1022 s | 0.140 → 0.107 s | −0.55% [−11.36%, +12.63%] | 0.350 | `inconclusive` (CV) |
| 1 | 2 | 2026-11-29 05:53:34–05:53:41 | 0.0899 → 0.1019 s | 0.105 → 0.105 s | +13.34% [−3.07%, +15.21%] | 0.080 | `inconclusive` (interval includes 5%) |
| 2 | 1 | 2026-11-29 17:10:15–17:10:23 | 0.0880 → 0.0880 s | 0.092 → 0.091 s | −0.02% [−0.85%, +0.55%] | 0.058 | `within_budget` |
| 2 | 2 | 2026-11-29 17:10:23–17:10:30 | 0.0876 → 0.0879 s | 0.091 → 0.092 s | +0.31% [−0.09%, +2.62%] | 0.057 | `within_budget` |

- Combined: series 1 `inconclusive`; series 2 (a protocol deviation) `within_budget`. Every
  attempt completed with 30 pairs.
- Runner CPU per repetition: 1.62 → 3.20 and 0.73 → 4.62 ms in series 1, 0.71 → 2.22 and
  0.45 → 1.96 ms in series 2 (about +1.5 ms in both series 2 attempts). The added CPU is small
  next to the ~88 ms workload; A04 measured +4.2 to +5.3 ms.
- Live delivery was complete in every attempt (240 records each, none refused).
- Coverage `not_evaluated` (0 measured gaps): each instrumented repetition starts its own
  sampler, which reads once, and the ~0.09 s workload ends before a second round. The protocol
  expects this; it is a property of the workload, not missing evidence.

### Sustained sampling, CPU Ollama (`resource-sampling-overhead-v1`)

| Series | Attempt | Start–end (UTC) | Status | Median, unsampled → sampled | p90 | `r` [95% interval] | Baseline CV | Attempt verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1 | 2026-11-29 05:53:57–06:19:05 | completed | 13.70 → 12.98 s | 45.26 → 33.75 s | −5.27% [−31.93%, +20.34%] | 0.934 | `inconclusive` (CV) |
| 1 | 2 | 2026-11-29 06:19:13–07:09:58 | failed: `TimeoutError` after 29 of 60 measured requests | n/a | 151.4 → 175.2 s | n/a | n/a | `not_evaluated` |
| 1 | 3 | 2026-11-29 16:36:53–16:51:35 | completed | 8.78 → 9.31 s | 16.99 → 17.64 s | +6.02% [−29.13%, +43.83%] | 0.476 | `inconclusive` (CV) |
| 2 | 1 | 2026-11-29 17:10:36–17:20:09 | completed | 8.25 → 8.45 s | 11.39 → 11.91 s | +2.38% [−4.64%, +12.24%] | 0.187 | `inconclusive` (CV) |
| 2 | 2 | 2026-11-29 17:20:10–17:29:31 | completed | 8.43 → 8.88 s | 9.54 → 9.88 s | +5.35% [−0.01%, +9.18%] | 0.133 | `inconclusive` (interval includes 5%) |

- Combined: `inconclusive` in both series. In series 1, attempt 2 failed when a model request
  timed out; that is treated as an infrastructure failure, so attempt 3 was made, within the
  protocol's four attempts. Attempt 2's file is kept as `not_evaluated` with its error, and its
  p90 comes from the requests it measured.
- Series 2 attempt 1 missed the CV limit narrowly (0.187 against 0.15). Attempt 2 passed it, but
  its interval runs from −0.01% to +9.18%: the measured increase is near the budget and not
  resolved either way.
- Request times for the same request: 7.1 to 13.2 s in series 2, against 5.8 to 94 s in series
  1's completed attempts (up to 243 s in the failed one). Ollama's own duration accounts for all
  but at most 23 ms of each request in series 2, so the time is model inference on the host,
  not runner overhead.
- Replies were identical in every request of every attempt (22 tokens, one reply digest), so
  reply length does not explain the differences.
- Coverage, series 2: `met` in both attempts. 1,060 and 1,061 measured gaps, interval median
  0.250 s, largest gap 0.286 and 0.309 s (limit 0.5 s), no missed or late rounds.
- Coverage, series 1: `not_met` in every attempt. The interval median met its limit (0.250 s)
  and no round was missed, but the largest gaps were 1.66, 9.79 and 1.06 s, with 2 to 50 late
  rounds, and single sampling rounds took up to 1.66, 9.79 and 1.05 s
  (`round_wall_max_seconds`): the sampler thread itself was stalled, not merely late.
- Sampler thread CPU per round: 2.1 and 2.0 ms in series 2, against 3.8 to 14.9 ms in series 1
  (the GPU laptop's A04 figure was 2.8 to 3.6 ms).

## Data-quality notes (for Akshay)

- **Host conditions and timing.** Series 1 ran on battery with more applications open, and the
  laptop had 3.6 to 6.3 GiB of swap in use where recorded (of 8 GiB of memory, with 3.8 GiB given
  to the Docker VM). Request times for one identical request then ranged from 5.8 to 94 s in its
  completed attempts, and single sampling rounds took up to 9.8 s. Series 2, on mains power
  with applications closed and 1.9 to 2.1 GiB of swap, stayed within 7.1 to 13.2 s, with a
  largest sampling gap of 0.31 s. The series differ in several host conditions (power, open
  applications, swap and time of day), so the cause is not isolated; memory pressure is the
  likeliest, but this comparison does not establish it. Runs recorded in conditions like
  series 1 should not be pooled with quieter ones.
- **Stalls are flagged by `interval_max`, not by missed rounds.** Series 1 counted no missed
  round although single rounds took seconds; only the `interval_max` coverage check flagged it.
  Consumers of coverage should read the failed checks, not the missed-round count alone.
- **Unavailable signals.** GPU probes on a host without NVML record `unsupported` in every
  round, kept distinct from zero. DCGM profiling fields were unavailable throughout on WSL2,
  and GPM's first window per sampler is a baseline (27 to 28 of 60 samples measured).
- **Short steps.** `agent-overhead-v1`'s workload is shorter than one sampling interval, so its
  coverage is `not_evaluated` by design; sustained coverage comes from `sampling-overhead` and
  full runs.
- **Failed attempts are kept.** Series 1 sampling attempt 2 timed out after 29 of 60 measured
  requests; its file is kept as `not_evaluated` with its error.

## For O01 and O06 (for Rohit)

- Sustained sampling has `within_budget` verdicts only for GPU vLLM on the RTX 5070 laptop, in
  two sets, and neither can support a promotion under the contract's deviation rule (#109). The
  2026-11-20 attempts are within the protocol's attempt limit, but browsers were open on the
  GPU. The 2026-11-24 rerun (attempts 3 and 4, `within_budget` under the accepted contract
  `0981612d`) has, besides the display processes and the operator's editor on the GPU, a second
  deviation: attempts beyond the first two on that host. The rule admits only a verdict whose
  sole deviation is those processes.
- Per-step instrumentation is `within_budget` in the CPU container only in series 2, which also
  goes past the protocol's attempt limit; series 1 is `inconclusive`. Treat it as supporting
  evidence, not as a protocol result. It covers the sampler, live delivery and one step's
  lifecycle around a ~0.09 s test suite, not sustained sampling, so it does not stand in for a
  sampling verdict either way.
- GPU Ollama and CPU Ollama sampling are `inconclusive`: they neither pass nor fail the gate.
  An experiment on Ollama, or on a CPU host, has no passing sampling verdict, so it cannot pass
  the instrumentation gate until a new measurement on a quiet host is `within_budget`. CPU
  sampling point estimates reached +6.02% (series 1) and +5.35% (series 2), so a CPU
  measurement may need more repetitions or a quieter, native Linux host to resolve.
- No result here covers cloud hardware, an L4, a native Linux host, or live delivery under
  sustained sampling.

## Evidence

The attempt files, verdict reports and settings notes are not in the repository. Benoy's GPU
evidence and its SHA-256 values are recorded in the [project checklist](project-checklist.md).
The CPU evidence, both series, is prepared for sharing as a `redact` copy (`trace-redaction-v2`),
zipped with `zip -r -X`, that `check-redaction` reported `clean` (27 files, 0 findings) and that
was reviewed by hand. `trace-redaction-v2` and `check-redaction` are added by #113, which is open
and not merged; both `redact` and `check-redaction` were run from that branch at `e31f1eb`.
SHA-256:

- `a07-cpu-evidence-20261129.zip`: `639c2508f1b0372de598d1594d2bb42a4845c6c36e3935dd2ea988d905f10760`
- `attempt-notes.json` (the recorded settings and conditions): `a1975ab7cd8b8d2509a93d8022b899ae95c1d106a6112841028ba1cb0f7a6ebe`
- Series 1:
  - `attempts-series1/overhead-attempt-1/…-c398a9/overhead.json`: `1be21d32ae0e3a9fa8d11dd0879cc21aefc5384de0b53fc78b0167b19c1aadf1`
  - `attempts-series1/overhead-attempt-2/…-aee880/overhead.json`: `f015c5acc6a22dd4e3e69a085e7aed95852c9d4069f8f555267b6b08b49f5020`
  - `attempts-series1/sampling-attempt-1/…-1cae89/sampling-overhead.json`: `21900b3ca9f4dc8e97466ad95df3f0819cc784d15afa67d267f647020a6f9396`
  - `attempts-series1/sampling-attempt-2/…-38a8b1/sampling-overhead.json`: `43e02125591681a3be11c4498c318f027f2fe47b1cc7c5fa699616f791f7a922`
  - `attempts-series1/sampling-attempt-3/…-d8b6d5/sampling-overhead.json`: `809adc63e0b5a9313db19d22611547807fe79b494a28325910effc74174397e8`
  - `verdicts-series1/overhead/overhead-verdict.json`: `db2a62a85473e0abc32b8f74c4f0767b80a8b668de6b99f6dc0809b54b89fd89`
  - `verdicts-series1/sampling/overhead-verdict.json`: `fa5151a6037a7e65e92b9523f073ce51c33b146fb525294334c72e32df42e926`
- Series 2:
  - `attempts-series2/overhead-attempt-1/…-cfaea5/overhead.json`: `46af8beeb9a4ef3fc21490d98c69fb41e1efa3ec2b0d1c8378ae351f8284ec7e`
  - `attempts-series2/overhead-attempt-2/…-05b0eb/overhead.json`: `1d5ea97f80de1fa612e22b14f04cc7c62719f50ada7bd186698efadbfbaab9ca`
  - `attempts-series2/sampling-attempt-1/…-a183f8/sampling-overhead.json`: `0ca40d565a7bc8bcef8b1918339097a698db83256011e0762b3310abab3d2668`
  - `attempts-series2/sampling-attempt-2/…-18d73e/sampling-overhead.json`: `4cfa29cd1b2fc4ae619aaf6179fc905312ff4105a366894a8babb47c4bc168cb`
  - `verdicts-series2/overhead/overhead-verdict.json`: `da41a00ab09a6506699d82071c717009bae28578f91421f6ab63402f3a4b6151`
  - `verdicts-series2/sampling/overhead-verdict.json`: `e9785f8515e76389e88d1251ad722b5a8225d4a353bce327f8eb4c0b7e8af8e5`

`redact` made no replacements, so each attempt file is byte-for-byte the measured one (its hash
matches the verdict's `source_sha256`). The host-condition notes taken during the attempts
(process lists, power and swap figures) hold local paths, so they are summarised in
`attempt-notes.json` and not shared.

## Limitations

- One laptop GPU and one CPU container on a laptop. A container under Docker Desktop is not a
  native Linux host, a GKE node or an L4, and host PSI there covers the Docker VM.
- Every measurement deviates from the protocol (see [Protocol deviations](#protocol-deviations)):
  other processes on the measured GPU, and attempts beyond the limit on the same host after a
  change in host conditions. The earlier attempts are the ones within the attempt limit; the
  later ones are reported beside them, not combined.
- Coverage for the 2026-11-24 GPU vLLM attempts is not reported, although the protocol asks for
  coverage per measurement and host.
- GPU Ollama was measured only with browsers open on the GPU.
- Swap was not recorded for every series 1 attempt, and the two CPU series differ in several
  host conditions at once, so the cause of series 1's variability is not isolated.
- `agent-overhead-v1` measures per-step instrumentation on a ~0.09 s workload, not sustained
  sampling. In `sampling-overhead`, each sampled request starts its own sampler, which reads
  immediately, so sampling is front-loaded compared with a long run.
- Live delivery under sustained sampling is not measured by either command.
