# Instrumentation overhead under protocol v2, 2026-12-04

Measured under [`instrumentation-overhead-acceptance-v2`](../../instrumentation-overhead-protocol-v2.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`. The three verdict files in
this folder are the evidence that `overhead-evidence-v5` accepted for `eval-contract-v5`. Benoy
accepted them on 2026-12-04. That declaration is kept unchanged as
`pipelines/model/overhead-evidence-v5.toml`; the live `overhead-evidence.toml` is
`overhead-evidence-v7` (2026-12-05), for `eval-contract-v6`. It accepts none of them; it accepts
the [protocol v4 verdicts](../2026-12-05/README.md) instead.

## Settings

- **Code.** A clean clone of `local/integrate-passing-model` at `88faaa5`, on WSL's own disk,
  with Python 3.13.
- **Host.** WSL kernel `6.18.58.1-microsoft-standard-WSL2`, 16 CPUs, NVIDIA GeForce RTX 5070
  Laptop GPU, driver 617.42, on mains power, Balanced power scheme.
- **Per-step.** `python -m agentwatch_agent overhead` against the ingestion API run in WSL
  (`127.0.0.1:8092`) on a dedicated database, `agentwatch_overhead`. Task `fix-mean-empty`. No
  model server was running.
- **GPU Ollama.**
  - `sampling-overhead --model-backend ollama --model qwen3:1.7b`, against the Compose Ollama
    (`ollama/ollama@sha256:292ee794…`) with the GPU override on `127.0.0.1:11435`.
  - Model digest `8f68893c685c`.
  - No DCGM URL and no GPM file, so the run is `resource-sampling-overhead-v1`.
- **GPU vLLM.**
  - `sampling-overhead --model-backend vllm --model Qwen/Qwen3-1.7B@70d244cc86cc`, against
    `vllm/vllm-openai@sha256:6ee13335…` at `cfg-default` (`--gpu-memory-utilization=0.6`,
    `--max-num-seqs=2`, `--max-model-len=4096`).
  - DCGM (`dcgm-exporter` on `127.0.0.1:9400`) and GPM (`make gpm-exporter`) probes are on, so
    the run is `resource-sampling-overhead-v2`.
- Default chat options and the 0.25 s sampling interval. No contention injectors.

## Host checks

The operator's session ran a host check before every attempt and after the last attempt of each
measurement. Each check covered:

- UTC time and power state
- 10 s of CPU use and the busiest processes
- the windows open
- per-process GPU 3D-engine use

Every check passed:

- **Power.** On AC.
- **CPU use.** 6.7% to 12.3% of 16 CPUs.
- **Windows open.** Only VS Code, left idle.
- **GPU 3D use.** Only `dwm` and VS Code.
- **Processes.** No browser, game launcher, overlay, file-sync client or native Ollama app
  running.

Browsers, Teams, Excel and the Ollama tray app were closed before the first check. No attempt
is deviated.

## Attempts

| Measurement | Attempt | Start (UTC) | Protocol | Relative median change | Attempt file SHA-256 |
| --- | --- | --- | --- | --- | --- |
| 1. Per-step | 1 | 23:14:29 | `agent-overhead-v1` | +0.50% | `c05c52f99b62…` |
| | 2 | 23:15:02 | `agent-overhead-v1` | +0.19% | `9419f2aa6969…` |
| 3. GPU vLLM | 1 | 23:19:22 | `resource-sampling-overhead-v2` | +1.02% | `7086b3ea69d0…` |
| | 2 | 23:20:07 | `resource-sampling-overhead-v2` | +0.53% | `4ffd9cda5597…` |
| 2. GPU Ollama | 1 | 23:24:40 | `resource-sampling-overhead-v1` | −2.61% | `f3e49527d673…` |
| | 2 | 23:25:31 | `resource-sampling-overhead-v1` | −0.81% | `4198b1d91b51…` |

Each combined verdict is `within_budget`, with every attempt's 95% interval upper bound at most
0.05:

| File | Group | SHA-256 |
| --- | --- | --- |
| `per-step-overhead-verdict.json` | `agent-overhead-v1` | `9d23c12cf204…` |
| `ollama-v1-overhead-verdict.json` | `resource-sampling-overhead-v1` | `deaa9837836a…` |
| `vllm-overhead-verdict.json` | `resource-sampling-overhead-v2` | `41ea23ee5bb1…` |

## Ollama attempts that are not measurement 2

The operator first ran GPU Ollama with GPU device arguments, following the wording of
measurement 2.

- **Attempts and their protocol.** Two attempts used a DCGM URL and the GPM file (23:16:32 and
  23:17:23 UTC). Two more used the GPM file only (23:22:32 and 23:23:24 UTC). Either argument
  adds service probes, so all four ran under `resource-sampling-overhead-v2`, not measurement
  2's `resource-sampling-overhead-v1`. The protocol's wording ("with GPU device arguments") and
  the protocol it names for measurement 2 do not agree in the current code.
- **Results.** All four were `within_budget`: −0.84% and +0.53% with DCGM, +1.11% and +0.57%
  with GPM only. Verdicts `4a4195fc2200…` and `6814835d4be7…`.
- **Status.** They are reported here and were not counted when measurement 2 was put forward.
  None was replaced because of its result. Protocol v2's 2026-12-05 clarification (#128) says
  every launched attempt counts toward the limit, so by that rule measurement 2 had six
  attempts against a limit of four, and the promotion-check owner did not accept it.
- **Order.** As a result, measurement 2 ran after measurement 3, while the protocol lists it
  second. No host condition changed.
- **Decision.** Benoy accepted measurement 2 with this order recorded.

## Files

The attempt files, attempt notes and host checks are kept in the operator's
`.data/overhead-v2-20261204/` and are not committed. The attempt files were written with an
absolute `--output-dir`, so they hold host paths: share them only as a copy made with `redact`
that passes `check-redaction`. The three verdict files here contain no host path.
