# Real-pair attribution latency for the step-features-v5 pair on split-v10: declared session

Proposed by Benoy Joseph (benoyj20) on 2026-12-06 (UTC), before the pair it measures was
evaluated on `split-v10` and before any session under it. Like every declaration, it counts only
once the repository owner, Allen (all3n2601), and the promotion-check owner, Rohit (r7bb),
approve the pull request that adds it. It fixes how the `attribution_latency` gate
(`eval-contract-v10`, `[overhead] max_attribution_latency_p95_seconds = 15.0`) is measured for the
`step-features-v5` pair evaluated on `split-v10`
([ADR 0026](../adr/0026-split-v10-fresh-test-tasks.md)).

The gate reads only a report whose `limit_source` names the evaluated contract, so the
[split-v9 session](2026-12-06-step-features-v5-pair/README.md) (`eval-contract-v9`) cannot count
for `eval-contract-v10`, even for a byte-identical pair. This file declares a new session; it is
the [step-features-v5 declaration](step-features-v5-pair-declaration.md) with only the
differences below.

## Model pair

- **Which pair.** The classifier and regressor trained by `make train-candidates` on `split-v10`
  under `eval-contract-v10` with `AGENTWATCH_MODEL_FEATURE_VERSION=step-features-v5`, and the
  calibration `make calibrate` fits for it on validation before this session (no overhead verdict
  or latency report given, so it blocks promotion). split-v10's train and validation rows are
  split-v9's, so the pair is expected, not assumed, to be byte-identical to the split-v9 pair;
  the table below records what was served.
- **Identity fixed before the session.** The script's `preflight` mode writes
  `pair-identity.json`; its six values are added to the table below in a commit before the
  measurement session starts, and that commit changes nothing else in this file. A session whose
  served identity differs is refused before any agent runs.

  | Field | Value |
  | --- | --- |
  | `training_version` | `training-v3+71c4dd58` |
  | `calibration_version` | `calibration-v1+08119e78` |
  | `classifier_sha256` | `3ce27601ec3be516f444aad1f508322cd75f52d048edceeda092a2453c652091` |
  | `regressor_sha256` | `1f5984dcba80af5d57f1862d3499124a7f385712cba31171f19077856268a31f` |
  | `preprocessing_sha256` | `c2e51accf1a526703a13e61e0e04bfab7ee13df7292017642a201e795eca8f31` |
  | `calibration_sha256` | `35600551379f4a60fc3d1ac93e591ce5b13eaed8992f4f9ac6d8b984e0331e6a` |

## Differences from the step-features-v5 declaration

- **Contract.** Measured under `eval-contract-v10`
  (`AGENTWATCH_LATENCY_CONTRACT=pipelines/model/evaluation-contract-v10.toml`); the report's
  `limit_source` names `eval-contract-v10`.
- **Workload.** The same 18 runs of the same six tasks (`fix-mean-empty`, `fix-window-count`,
  `fix-median-even`, `fix-config-precedence`, `fix-fahrenheit-offset`, `fix-slug-case`, 3 rounds).
  None of them is a `split-v10` test task, so the session serves no test task to the model.
- **Code.** A clean clone of `feature/cpu-contention-live-timings` at the commit that fills the
  identity table above, run from WSL's own disk, with `agent-runner-v8`.
- **Database.** A new dedicated database, `agentwatch_latency_v10`, created empty for the session
  and kept afterwards as evidence.

Everything else, including the acceptance rule, the single session, the stop rule, the open
access mode, the model server cgroup reader and the operator host check, is unchanged.

## After the session

- **Records.** The report's SHA-256 and UTC start and finish times, and a summary, are committed
  in a new folder beside this file, whatever the result.
- **Calibration.** The pair is calibrated again (`make calibrate`, the `split-v10` file,
  `eval-contract-v10`, `overhead-evidence-v12`) with that report as `LATENCY_REPORT` and
  `LATENCY_SHA256`, and the result is recorded whatever the gates show. No threshold changes.
- **No promotion by this file.** Registration follows `registry.toml`.
