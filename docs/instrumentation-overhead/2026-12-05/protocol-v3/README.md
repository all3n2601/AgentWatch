# Instrumentation overhead under protocol v3, 2026-12-05

Redacted copies of the operator's `.data/overhead-v3-20261205/` files: the three verdicts,
every attempt's notes and logs, and every host check. Measured under
[`instrumentation-overhead-acceptance-v3`](../../../instrumentation-overhead-protocol-v3.md)
on the RTX 5070 Laptop (WSL2), host label `rtx5070-laptop-wsl2`, from `7b676d2` (clean). Why
protocol v4 followed is in the [parent README](../README.md#why-protocol-v4).

**Status: not accepted, and not discarded.** No overhead-evidence declaration lists these
verdicts. Protocol v4 asks readers to weigh v3's results together with v4's; these files make
that possible.

## Verdicts

Computed on 2026-12-05 around 09:20Z with `agentwatch_data.overhead_verdict` from
`feature/overhead-protocol-v3` at `d209b16`.

| Measurement | Group | Attempts | Verdict | Original SHA-256 |
| --- | --- | --- | --- | --- |
| 1. Per-step | `agent-overhead-v1` | 3 and 4 | `within_budget` (−0.05%, +0.16%) | `e9bb6bf211d436b58a33a930962b5894fcb4f6c27a54ffc6b4bc95597620bd94` |
| 2. GPU Ollama | `resource-sampling-overhead-v1` | 3 and 4 | `inconclusive` | `145faf3f168da97b5f9b53f90c5556d786c64c0f547473e6fedc18079e440905` |
| 3. GPU vLLM | `resource-sampling-overhead-v2` | 1 and 2 | `within_budget` (+1.12%, +1.10%) | `ddbdeaaee2224ab844f2ec0d9b18e719e140262e9873c4314bb4ca6be96b673b` |

Measurement 2's attempt 3 measured +0.46% (95% interval −0.52% to +1.09%) and attempt 4 +1.79%
(−0.60% to +5.35%, baseline CV 9.6%). The second interval includes the 5% budget.

## Attempts

| Measurement | Attempt | Start (UTC) | End (UTC) |
| --- | --- | --- | --- |
| Per-step | 1, 2 | 04:01 to 04:04, not run | |
| GPU Ollama | 1, 2 | 04:01 to 04:04, not run | |
| Per-step | 3 | 04:07:28 | 04:07:33 |
| Per-step | 4 | 04:25:00 | 04:25:04 |
| GPU Ollama | 3 | 04:25:29 | 04:25:51 |
| GPU Ollama | 4 | 04:26:12 | 04:26:35 |
| GPU vLLM | 1 | 09:15:41 | 09:15:59 |
| GPU vLLM | 2 | 09:16:21 | 09:16:39 |

All v3 attempts started after the `d209b16` amendment (02:54Z). Per-step and Ollama attempts 1
and 2 never measured anything: the attempt script had Windows line endings, so bash stopped at
its first lines and wrote no output (`attempts-1-2-not-run.txt`). They used two of each
measurement's four slots. Twelve of the 14 host checks end `RESULT: PASS`; the other two
(`ollama-v1-2-1.txt`, `per-step-2-1.txt`, before attempts that never ran) have no `RESULT`
line. Like v2's, a check lists the ten busiest processes and the open windows, so a process
outside the top ten, such as an idle file-sync client, would not appear. The Windows Settings app
(`SystemSettings`) is among the open windows in the checks before per-step attempt 3 and both
vLLM attempts, and not in those before per-step attempt 4 or Ollama attempts 3 and 4.

## Files

- `per-step-overhead-verdict.json`, `ollama-v1-overhead-verdict.json`,
  `vllm-overhead-verdict.json`: copied through `python -m agentwatch_agent redact`
  (`trace-redaction-v2`, `redaction.json`). They held nothing to replace, so they are byte for
  byte the originals.
- `verdicts-README.txt`, `attempts-1-2-not-run.txt`, `host-checks/`, `attempts/`: redacted text
  copies. `text-redaction.json` records each file's original and committed SHA-256 and what was
  replaced. The rules are #132's: window titles replaced, process names kept, host paths
  containing a space replaced whole, byte-order marks removed and line endings LF.
  `verdicts-README.txt` is the operator's note as written; its "Benoy's decision" predates the
  ownership wording now in the protocol documents.
- `withheld-files.sha256`: each attempt's measurement files (`overhead.json` or
  `sampling-overhead.json`, and its journal), kept back because they hold host paths.

The folder passes `python -m agentwatch_agent check-redaction`.
