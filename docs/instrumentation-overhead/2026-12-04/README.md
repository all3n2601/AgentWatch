# Instrumentation overhead under protocol v2, 2026-12-04

Measured under [`instrumentation-overhead-acceptance-v2`](../../instrumentation-overhead-protocol-v2.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`.

## Status

- **On main, `overhead-evidence-v5` lists all three verdicts** for `eval-contract-v5`. It is kept
  unchanged as `pipelines/model/overhead-evidence-v5.toml`, so the 2026-12-04 calibration can be
  reproduced. Like every declaration version, it is a proposal by Benoy Joseph (benoyj20),
  accepted only through approval of the pull request that adds it by the repository owner and
  sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb)
  ([evaluation contract](../../evaluation-contract.md#instrumentation-overhead-evidence)).
- **The live declaration accepts none of them.** `overhead-evidence.toml` is for
  `eval-contract-v7`; `overhead-evidence-v7.toml`, for `eval-contract-v6`, lists the
  [protocol v4 verdicts](../2026-12-05/README.md) instead.
- **Measurements 2 and 3 do not meet protocol v2 as written** (below): measurement 2 ran out of
  order with attempts beyond the limit, and measurement 3's attempt 2 ran while a file-sync
  client was running. On PR #132 the promotion-check owner did not accept them, and #132
  withdrew them from its own declaration for `eval-contract-v5`. That correction did not reach
  main, where the numbers v6 and v7 now name declarations for `eval-contract-v6`. Whether
  `eval-contract-v5`'s declaration is corrected, and under which version, is open; until then
  the facts below stand beside the kept v5 file.
- **Measurement 1 was not accepted either.** In #132's last review (at `f1a9f92`) the
  promotion-check owner wrote that it could not be accepted on this evidence and asked that it be
  left unaccepted too (`accepted = []` in a new declaration version), with all three measured again
  under the next protocol version and a host check that compares every running process with
  the allowed list. The reasons: its host checks list only the ten busiest processes, so they
  cannot show that no file-sync client ran; `OneDrive.Sync.Service` (the same process ID
  throughout) appears in the checks minutes later (`vllm-2-before.txt`,
  `ollama-v1-2-before.txt`, `ollama-v1-2-after.txt`); and the checks show processes outside
  protocol v2's allowed list, such as Logitech's agents. #132's last commit still proposed
  measurement 1. So none of the three protocol v2 verdicts is accepted, though the kept v5 file
  lists all three.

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
  - The last two attempts had no DCGM URL and no GPM file, so they ran under
    `resource-sampling-overhead-v1`.
- **GPU vLLM.**
  - `sampling-overhead --model-backend vllm --model Qwen/Qwen3-1.7B@70d244cc86cc`, against
    `vllm/vllm-openai@sha256:6ee13335…` at `cfg-default` (`--gpu-memory-utilization=0.6`,
    `--max-num-seqs=2`, `--max-model-len=4096`; `host-checks/vllm-container.txt`).
  - DCGM (`dcgm-exporter` on `127.0.0.1:9400`) and GPM (`make gpm-exporter`) probes are on, so
    the run is `resource-sampling-overhead-v2`.
- Default chat options and the 0.25 s sampling interval. No contention injectors.

## Attempts, in the order they ran

Start times are UTC on 2026-12-04, from each attempt's notes (`attempts/`).

| Order | Measurement | Attempt | Start | Probes | Protocol | Relative median change | Attempt file SHA-256 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | 1. Per-step | 1 | 23:14:29 | | `agent-overhead-v1` | +0.50% | `c05c52f99b62…` |
| 2 | 1. Per-step | 2 | 23:15:02 | | `agent-overhead-v1` | +0.19% | `9419f2aa6969…` |
| 3 | GPU Ollama | 1 | 23:16:32 | DCGM, GPM | `resource-sampling-overhead-v2` | −0.84% | `fb9a291c9bc9…` |
| 4 | GPU Ollama | 2 | 23:17:23 | DCGM, GPM | `resource-sampling-overhead-v2` | +0.53% | `d6b5345f0a87…` |
| 5 | 3. GPU vLLM | 1 | 23:19:22 | DCGM, GPM | `resource-sampling-overhead-v2` | +1.02% | `7086b3ea69d0…` |
| 6 | 3. GPU vLLM | 2 | 23:20:07 | DCGM, GPM | `resource-sampling-overhead-v2` | +0.53% | `4ffd9cda5597…` |
| 7 | GPU Ollama | 3 | 23:22:32 | GPM | `resource-sampling-overhead-v2` | +1.11% | `ab63ee0c27fd…` |
| 8 | GPU Ollama | 4 | 23:23:24 | GPM | `resource-sampling-overhead-v2` | +0.57% | `9ae02fac19a8…` |
| 9 | GPU Ollama | 5 | 23:24:40 | none | `resource-sampling-overhead-v1` | −2.61% | `f3e49527d673…` |
| 10 | GPU Ollama | 6 | 23:25:31 | none | `resource-sampling-overhead-v1` | −0.81% | `4198b1d91b51…` |

The GPU Ollama attempts are numbered 1 to 6 as the protocol's wording counts them (measurement
2 is "`sampling-overhead` with GPU device arguments, against the pinned GPU Ollama"). Every
combined verdict is `within_budget`, with every attempt's 95% interval upper bound at most
0.05:

| File | Attempts | Group | SHA-256 | Status |
| --- | --- | --- | --- | --- |
| `per-step-overhead-verdict.json` | 1, 2 | `agent-overhead-v1` | `9d23c12cf204…` | Listed in v5; not accepted at review (measurement 1) |
| `vllm-overhead-verdict.json` | 5, 6 | `resource-sampling-overhead-v2` | `41ea23ee5bb1…` | Listed in v5; attempt 2 deviated (measurement 3) |
| `ollama-with-dcgm-overhead-verdict.json` | 3, 4 | `resource-sampling-overhead-v2` | `4a4195fc2200…` | Set aside, never counted |
| `ollama-with-gpm-overhead-verdict.json` | 7, 8 | `resource-sampling-overhead-v2` | `6814835d4be7…` | Set aside, never counted |
| `ollama-v1-overhead-verdict.json` | 9, 10 | `resource-sampling-overhead-v1` | `deaa9837836a…` | Listed in v5; out of order, beyond the attempt limit (measurement 2) |

The "Order" column counts all ten attempts; the GPU Ollama "Attempt" column counts that
measurement's six. All five verdict files are the originals, byte for byte; they hold no host
path. Each verdict records its attempt files' full SHA-256 in `source_sha256`, and
`withheld-files.sha256` lists them too.

## Measurement 2 against protocol v2

Protocol v2 allows two planned attempts per measurement and at most four, the extra two only
after infrastructure failures, and its order is measurement 1, then 2, then 3.

- **Attempts.** By the protocol's wording, measurement 2 had six attempts. The first four were
  given a DCGM URL or the GPM file, which adds service probes and makes the run
  `resource-sampling-overhead-v2` rather than measurement 2's `resource-sampling-overhead-v1`;
  the protocol's wording and the protocol it names for measurement 2 do not agree in the
  current code. Those four were set aside after they had run, and the last two were counted.
  None was an infrastructure failure, so attempts 5 and 6 are beyond the limit.
- **Order.** The two counted attempts ran last, after measurement 3.
- **The verdict records neither.** `ollama-v1-overhead-verdict.json` shows `deviated: false`.

The strict rule counts only a verdict measured within its protocol with no deviation, and
protocol v1's verdicts were disqualified for attempts beyond the limit. The same applies here,
so under that rule measurement 2 cannot count. No protocol correction is declared and nothing
was measured again. A new measurement 2 needs a new protocol version declared first (naming
`resource-sampling-overhead-v1`, the allowed order and how these attempts count), then a fresh
measurement under it.

## Measurement 3 against protocol v2

Protocol v2 requires, for every attempt, that no browser, game launcher, game overlay or
file-sync client runs, and that an attempt whose host check fails is not started.

- The operator's check before vLLM attempt 2 (`host-checks/vllm-2-before.txt`, 23:19:44 UTC)
  lists `OneDrive.Sync.Service` among the busiest Windows processes, yet recorded `RESULT:
  PASS`. A file-sync client was running, so attempt 2 is deviated.
- `vllm-overhead-verdict.json` shows `deviated: false`, because the deviation was not given
  when the verdict was computed.

Under the strict rule a combined verdict that includes a deviated attempt is not accepted, so
measurement 3 cannot count. `journalctl` is also the busiest WSL process in the notes before
that attempt (`attempts/vllm/attempt-2/notes.txt`, 70.7% by `ps`'s lifetime average); it is
recorded here and was not needed for the decision.

## Measurement 1's records

Measurement 1's records were checked in the same way: the host checks before attempts 1 and 2
and after attempt 2 (`per-step-*.txt`) and the attempt notes (`attempts/per-step/`).

- **Windows.** No browser, file-sync client, game launcher or overlay appears among the busiest
  processes. The busiest are PowerShell (the check itself), VS Code, Logitech's options agent
  and plugin service, `claude`, `nvcontainer`, `ipf_helper`, `explorer` and
  `com.docker.backend`.
- **Windows open.** VS Code and the Windows input host.
- **GPU 3D use.** Only `dwm` and VS Code.
- **WSL.** Only system services (`systemd`, `systemd-journal`, `networkd-dispatcher`,
  `systemd-udevd`, `unattended-upgrades`, `snapd`) and `bash`.

No deviation is recorded for measurement 1, but these records cannot show that protocol v2's
conditions held. Each check lists only the ten busiest processes, so it shows what was busy,
not everything that was running; `OneDrive.Sync.Service` appears among the busiest a few
minutes later (below); and Logitech's agents are outside the protocol's allowed list. On
#132 the promotion-check owner did not accept measurement 1 for these reasons (Status, above).

## Host checks

The operator's session ran a host check before every attempt and after the last attempt of
each measurement (`host-checks/`). Each check covered:

- UTC time and power state
- 10 s of CPU use and the busiest processes
- the windows open (titles removed in these copies; process names kept)
- per-process GPU 3D-engine use

Every check recorded `RESULT: PASS`:

- **Power.** On AC.
- **CPU use.** 6.6% to 12.9% of 16 CPUs.
- **Windows open.** VS Code and the Windows input host.
- **GPU 3D use.** Only `dwm` and VS Code, apart from `explorer` at 0.02% before vLLM
  attempt 2.

`OneDrive.Sync.Service` is among the busiest Windows processes in the checks before vLLM
attempt 2 (`vllm-2-before.txt`) and around the last GPU Ollama attempt
(`ollama-v1-2-before.txt`, `ollama-v1-2-after.txt`); it makes measurement 3 deviated (above),
and measurement 2 does not meet protocol v2 for other reasons as well.

Browsers, Teams, Excel and the Ollama tray app were closed before the first check. No attempt
was marked deviated when its verdict was computed.

## Files

- The five verdict files above, unchanged.
- `host-checks/` and `attempts/` (each attempt's notes, command output and, for per-step, the
  API log): redacted copies of the operator's `.data/overhead-v2-20261204/` files. Host paths
  are replaced with `<path>` and window titles removed, by `trace-redaction-v2`
  (`agentwatch_agent.redaction`) plus the rules listed in `text-redaction.json`, which records
  each file's source and committed SHA-256. The folder passes `check-redaction`.
- `withheld-files.sha256`: the SHA-256 of each attempt's measurement files
  (`sampling-overhead.json` or `overhead.json`, and its journal), which stay with the operator
  because they hold host paths.
