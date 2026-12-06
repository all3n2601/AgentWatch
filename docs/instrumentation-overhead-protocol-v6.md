# Instrumentation overhead acceptance protocol, version 6

Status: declared 2026-12-05, before any measurement under it. Proposed by Benoy Joseph
(benoyj20) on 2026-12-05, after protocol v5's measurement 1 ended inconclusive with no attempt
left. It restarts the attempt count after that result, so it is a new declared measurement that
the repository owner and sole CODEOWNER, Allen (all3n2601), and by the promotion-check owner, Rohit (r7bb), must accept in writing on the pull request that adds it;
until both do, it is a proposal. Protocol version `instrumentation-overhead-acceptance-v6`. Version 5 is
[`instrumentation-overhead-acceptance-v5`](instrumentation-overhead-protocol-v5.md). It is kept
unchanged, and so are its results.

## Why a sixth version

Protocol v5 was measured on 2026-12-05 (19:35 to 19:46 UTC) from a clean clone at `a3b554d`
(`agent-runner-v6`), with a passing host check before every attempt and no deviated attempt:

| # | Measurement | v5 verdict |
| --- | --- | --- |
| 1 | `agent-overhead-v1` | `inconclusive` |
| 2 | `resource-sampling-overhead-v3` | `within_budget` (+0.21% and -0.87%) |
| 3 | `resource-sampling-overhead-v4` | `within_budget` (+1.62% and +1.42%) |

- **Measurement 1 was inconclusive.** Its first attempt measured +0.27%, but its uninstrumented
  baseline's coefficient of variation was 0.168, above the 0.15 limit, so that attempt was
  inconclusive. Its second attempt was `within_budget` (+0.31%). The combined verdict is
  inconclusive.
- **v5 has no attempt left for it.** Both planned attempts ran. The extra two are allowed only
  after infrastructure failures, and a noisy baseline is not one.
- **The gate needs one acceptance protocol.** The promotion gate's overhead declaration names a
  single acceptance protocol for every accepted verdict. A v6 verdict for measurement 1 cannot be
  combined with v5 verdicts for measurements 2 and 3. So v6 re-measures all three.

v6's three combined verdicts are the ones put forward for acceptance, whatever they are. A v6
verdict that is `inconclusive` or `over_budget` is reported as it is. No further protocol version
may be declared to re-measure a v6 result without the owner's decision. The v5 verdicts are kept
and reported; they are not discarded because v6 exists.

## Unchanged from version 5

Everything in v5 applies word for word, including the measurements, commands, protocols, order,
host conditions, the instrumentation each attempt must show (`agent-runner-v6`, and for
measurements 2 and 3 a `resolved` model server identity and 60 reads), the budget, decision rule
and thresholds, and the attempt limits. The attempt count starts at zero under v6. Attempts
measured under v5 or earlier are never counted for v6.

Thresholds must not be tuned after results are seen.

## Limitations

These are v5's limitations. In addition, v6 follows an inconclusive result on the same host and
code. A within-budget v6 verdict for measurement 1 does not erase v5's inconclusive one: both are
reported, and the per-step baseline's variability on this host is part of the evidence.
