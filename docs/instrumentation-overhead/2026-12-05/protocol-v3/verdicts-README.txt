instrumentation-overhead-acceptance-v3 verdicts (computed 2026-12-05 ~09:20Z with
feature/overhead-protocol-v3 @ d209b16, agentwatch_data.overhead_verdict, contract
pipelines/model/optimization-contract.toml, host label rtx5070-laptop-wsl2, seed default).

1 per-step (agent-overhead-v1), attempts 3+4: within_budget (-0.05%, +0.16%).
2 Ollama GPU, no DCGM/GPM (resource-sampling-overhead-v1), attempts 3+4: INCONCLUSIVE.
  attempt 3 +0.46% [-0.52%, +1.09%] within_budget; attempt 4 +1.79% [-0.60%, +5.35%], baseline CV 9.6%:
  the interval includes the 5% budget. Attempts 1-2 were infrastructure failures (CRLF script,
  nothing measured), so all four protocol slots are used: no further attempt under v3.
3 vLLM cfg-default + DCGM + GPM file (resource-sampling-overhead-v2), attempts 1+2:
  within_budget (+1.12% [0.73%, 1.74%], +1.10% [0.81%, 1.77%]).

Not accepted. Acceptance (an overhead-evidence declaration naming protocol v3) is Benoy's decision,
as is what to do about measurement 2.
