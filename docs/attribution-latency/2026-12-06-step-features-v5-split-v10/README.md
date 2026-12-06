# Real-pair attribution latency, step-features-v5 pair on split-v10, 2026-12-06

The one session of the [split-v10 declaration](../step-features-v5-split-v10-declaration.md),
measuring the pair evaluated on `split-v10`
([evaluation](../../model-evaluation/2026-12-06-step-features-v5-split-v10/README.md)) under
`eval-contract-v10`.

**Result: within the limit.** The client p95 is 2.54 s over 203 steps against 15.0 s. No step
stayed unseen, and the served state was `ready_not_promoted` throughout.

## Order of events (UTC)

- 21:43: the declaration was written, before the evaluation started (22:31:57Z).
- 22:33: training finished. The declaration was committed (`2995f44`) after that, and before the
  preflight. Its content does not depend on any test result.
- 22:41:53–22:42:12: preflight from a clean clone at `2995f44`. It served the pair and wrote
  `pair-identity.json`.
- 22:42:14: the identity table was committed (`6bdceb1`). That commit changes only the table.
- 22:43:58–22:48:16: the measured session from a clean clone at `6bdceb1`.

A host check passed immediately before the preflight and before the session (first try each).
Ollama was stopped. vLLM, the OTel collector and the model server cgroup reader were started for
each phase and stopped after it.

## Report

| | Value |
| --- | --- |
| `report.json` SHA-256 | `cdd68e7b71d2d175e183102a05d9d1c6af3d0fbb960fb91e001c70b8cad5788b` |
| `report_version`, `status` | `attribution-latency-v1`, `completed` |
| `limit_source` | `pipelines/model/evaluation-contract-v10.toml (eval-contract-v10) [overhead] max_attribution_latency_p95_seconds` |
| `code_revision` | `6bdceb1681af0023418c7acc1ef46785ce986008`, not dirty (tracked files) |
| `synthetic_workload` | `false` |
| `feature_versions_seen` | `step-features-v5` |
| Served identity | the declared table, exactly |
| Steps | 203 (18 runs, 6 tasks × 3 rounds) |
| Client latency | p50 1.78 s, p95 2.54 s, max 2.58 s |
| Server side (database clock) | p50 0.66 s, p95 1.84 s, max 1.91 s |
| Poll spacing | p50 2.000 s, p95 2.000 s (128 intervals) |
| Never visible | 0 |

The session folders hold host paths and stay with the operator's evidence
(`.data/latency-v10-20261206/`), not committed.
