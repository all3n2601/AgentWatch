# The split-v7 pair's calibrations, 2026-12-05

The record of #139 said the `split-v7` (`step-features-v3`) pair's final calibration passes all
11 gates, but the file was not committed. It was found on the operator's machine, in the
`v7-build` working copy's `.data/calibration-final/`, with identical copies in that copy's local
MLflow store (calibrate run `80a3c3c1aa46428f9efaec16184bebd0`, and the registry run
`19fbf990fcd14b11b52df8d13782ddd6`). Both calibrations of the pair are committed here.

**Status: the final calibration does not block promotion by its own record, but its latency gate
rests on a report that does not count.** Its `attribution_latency` gate passed on report
`c1f23133e2d1…`, from a session with no declaration of its own and no pair identity committed
before it ([session record](../../attribution-latency/2026-12-05-split-v7-pair/README.md)).
Under the [evaluation contract](../../evaluation-contract.md) that report is not counted, so the
gate's pass cannot be verified from counting evidence, and the pair is not eligible for
promotion on this file. The gate code cannot tell a declared session from an undeclared one.
Nothing here is accepted or promoted. `registration.json` records the pair as champion version 1
of a new local MLflow registry; that is a local stand-in, not a promotion, and no regression
comparison ran there (see the [regression comparison](../2026-12-05-regression-comparison/README.md)).

## Calibrations

| | Pre-latency | Final |
| --- | --- | --- |
| `calibration.json` SHA-256 | `4e3a81a5582447d2022e914bcf87272ede791ef75a201856d29502709295405b` | `4199519f7c62dd3220f7a5c1dbe36a11ee49abde16c4433219061c4c5a7a1d13` |
| `blocks_promotion` | `true` | `false` |
| `attribution_latency` | `not_evaluated` (no report given) | `pass` on report `c1f23133e2d1…` (not counted) |
| `instrumentation_overhead` | `not_evaluated` (no verdict given) | `pass` on `overhead-evidence-v10` |
| Other nine gates | `pass` | `pass` |
| Calibration (ECE) | 0.00137, limit 0.05 | 0.00137, limit 0.05 |
| Abstention rate | 0.00174, limit 0.2 | 0.00174, limit 0.2 |
| Calibrated predictions SHA-256 | `0a07f1f3a7d8…` | `0a07f1f3a7d8…` (identical) |

The two fit the same temperature (1.00998) and threshold (0.48175) on the same validation rows
and score identical test predictions. They differ only in the two evidence gates. The
pre-latency calibration is the one the latency session served.

## Provenance of the final calibration

- **When.** Written 2026-12-05 at 20:34:13Z, after the latency session (20:18:12Z to
  20:19:43Z).
- **Code.** `9b3a1d0`, clean, run as `agentwatch_model.calibrate` from a copy on WSL's own
  disk.
- **Inputs.**
  - Split `split-v7+8f30a508bba3.json`
    (`6f8668577881c71822ef7f05f38536c396e811ff93cf20f50d7ac9cd294f0381`), release
    `steps-v1.5+6e19097f890b`, contract `eval-contract-v7` (`90a68610`).
  - Candidates: report `402e6863e04814c51e07a53380876f1f9ff8da964fd079f1608f2c5b1c20afd4`
    (MLflow run `3dbeaf7cc77e4f3eab2ed6ed1d910913`); classifier `6b91c4b564b6…`, regressor
    `b7f63006e06b…`, `training-v3+71c4dd58`.
  - Overhead: `overhead-evidence-v10`, the three protocol v6 verdicts `4e45dae2e744…`,
    `e9e383952154…`, `5cb294f24399…`
    ([evidence](../../instrumentation-overhead/2026-12-05-protocol-v6/README.md)).
  - Latency: report `c1f23133e2d1f74308ed816ee9834dd5b26ed8c70caa7adfce92c456d86c67f3`, not
    counted.

## What makes the latency gate count

A new session for this pair, under its own declaration with the pair identity committed before
the session, then `make calibrate` again with that report. The declaration goes in its own pull
request and is reviewed before the session runs. Report `c1f23133e2d1…` stays in the record and
is not replaced by choice.

## Files

- `calibration.json`, `calibration-report.json`, `calibration-tracking.json`: the final
  calibration, byte for byte the originals.
- `pre-latency/calibration.json`, `pre-latency/calibration-report.json`: the pre-latency
  calibration, byte for byte the originals.
- `bias-report.json`: the bias check of the pair, as given to registration.
- `registration.json`: the local registry record, with one host path replaced (`redaction.json`).
- `withheld-files.sha256`: both calibrations' `predictions.jsonl` (20 MB each, identical) and
  the original latency report, whose redacted copy is in the session record.

The folder passes `python -m agentwatch_agent check-redaction`.
