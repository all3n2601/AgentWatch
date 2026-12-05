#!/usr/bin/env bash
# A01 access probe: run the instrumented agent runner (services/agent) while nvidia-smi samples
# the GPU at a 250 ms target interval. This is a diagnostic for measurement access, not the
# AgentWatch GPU sampler (planned under A04); its GPU samples are not ingested or
# step-correlated. The runner reports its own steps to the live API, which must be running in
# AGENTWATCH_AUTH_MODE=open, or the runner must have AGENTWATCH_API_KEY set (the worker's
# AGENTWATCH_SERVICE_TOKEN value or an enterprise SDK key); the probe checks the live and
# concurrency-policy routes (the runner reads the policy before it starts) before sampling
# starts.
#
# Usage: OLLAMA_URL=http://127.0.0.1:11435 deploy/diagnostics/gpu-sampled-llm-run.sh [NAME]
# Optional: AGENTWATCH_API_URL (default http://127.0.0.1:8090), AGENT_TASK (default
# fix-mean-empty). Evidence is written to .data/NAME (default a01-gpu-probe) and never
# overwrites a prior run.
set -u
repo=$(cd "$(dirname "$0")/../.." && pwd)
out="$repo/.data/${1:-a01-gpu-probe}"
interval_ms=250
# The runner bounds itself at 900 s; the extra time lets it close the run and clean up.
agent_timeout_s=960
api_url="${AGENTWATCH_API_URL:-http://127.0.0.1:8090}"
task="${AGENT_TASK:-fix-mean-empty}"
fields=timestamp,index,name,pstate,utilization.gpu,utilization.memory,memory.used,memory.total,power.draw,temperature.gpu,clocks.sm,clocks_event_reasons.active

: "${OLLAMA_URL:?Set OLLAMA_URL to the Docker Ollama endpoint, e.g. http://127.0.0.1:11435}"
if ! curl -fsS --max-time 5 "$api_url/readyz" >/dev/null; then
  echo "The live API at $api_url is not ready (GET /readyz failed); start the worker API and PostgreSQL first." >&2
  exit 2
fi
# The agent runner presents AGENTWATCH_API_KEY when set, so a worker that requires a credential
# would fail it mid-run if the key were missing or wrong. Probe an authenticated route the same
# way first. The key goes to curl through a stdin config, not argv, so `ps` never shows it.
if [ -n "${AGENTWATCH_API_KEY:-}" ]; then
  # Visible ASCII without quote or backslash, so the value cannot alter the curl config line.
  # A glob over the value itself (command substitution would strip a trailing newline unseen),
  # in the C locale so a non-ASCII character cannot fall inside the range.
  key_problem=$(
    LC_ALL=C
    case $AGENTWATCH_API_KEY in
      (*[!\!-~]* | *\"* | *\\*) echo rejected ;;
    esac
  )
  if [ -n "$key_problem" ]; then
    echo "AGENTWATCH_API_KEY must be visible ASCII without spaces, quotes or backslashes; check it for a trailing newline." >&2
    exit 2
  fi
fi
# The HTTP status of GET <path> with the same credential the agent runner will present.
probe_status() {
  if [ -n "${AGENTWATCH_API_KEY:-}" ]; then
    printf 'header = "Authorization: Bearer %s"\n' "$AGENTWATCH_API_KEY" |
      curl -sS -K - -o /dev/null -w '%{http_code}' --max-time 5 "$api_url$1"
  else
    curl -sS -o /dev/null -w '%{http_code}' --max-time 5 "$api_url$1"
  fi
}
live_status=$(probe_status "/v1/live/runs?limit=1")
if [ "$live_status" = 401 ] || [ "$live_status" = 403 ]; then
  echo "The live API at $api_url refused the probe (status $live_status on GET /v1/live/runs). Export AGENTWATCH_API_KEY (the worker's AGENTWATCH_SERVICE_TOKEN value) so the agent runner can send it, or start the worker with AGENTWATCH_AUTH_MODE=open, only on a single-operator private network with no enterprise data (see docs/gpu-measurement-access.md)." >&2
  exit 2
elif [ "$live_status" != 200 ]; then
  echo "The live API at $api_url answered GET /v1/live/runs with status $live_status; expected 200." >&2
  exit 2
fi
# The agent runner reads the active concurrency policy before it starts and exits 4 when it
# cannot, so check that route with the same credential before any sampling begins.
policy_path=/v1/policies/concurrency/coding-agent
policy_status=$(probe_status "$policy_path")
if [ "$policy_status" = 401 ] || [ "$policy_status" = 403 ]; then
  echo "The live API at $api_url refused GET $policy_path (status $policy_status). The agent runner reads the concurrency policy before it starts, so export the worker's AGENTWATCH_SERVICE_TOKEN value or an enterprise SDK key as AGENTWATCH_API_KEY, or run the agent with --no-policy." >&2
  exit 2
elif [ "$policy_status" != 200 ]; then
  echo "The live API at $api_url answered GET $policy_path with status $policy_status; expected 200." >&2
  exit 2
fi
if [ -e "$out" ]; then
  echo "Refusing to overwrite existing evidence: $out" >&2
  exit 2
fi
# On a Windows checkout mounted in WSL, uv would otherwise replace the Windows .venv.
if grep -qi microsoft /proc/version 2>/dev/null && [ -z "${UV_PROJECT_ENVIRONMENT:-}" ]; then
  export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/agentwatch" UV_LINK_MODE=copy
fi
smi=$(command -v nvidia-smi || true)
[ -z "$smi" ] && [ -x /usr/lib/wsl/lib/nvidia-smi ] && smi=/usr/lib/wsl/lib/nvidia-smi

mkdir -p "$out"
cd "$repo" || exit 1
{
  echo "probe_started_utc=$(date -u +%FT%T.%NZ)"
  echo "nvidia_smi_timestamp_utc_offset=$(date +%z) (nvidia-smi timestamps are local time without an offset)"
  echo "sampling_target_interval_ms=$interval_ms"
  echo "ollama_url=$OLLAMA_URL"
  echo "api_url=$api_url"
  echo "agent_task=$task"
  echo "kernel=$(uname -r)"
  echo "nvidia_smi=${smi:-unavailable}"
} > "$out/probe-meta.txt"

sampler_pid=
if [ -n "$smi" ]; then
  "$smi" --query-gpu="$fields" --format=csv -lms "$interval_ms" \
    > "$out/gpu-samples.csv" 2> "$out/gpu-sampler.err" &
  sampler_pid=$!
fi
cleanup() { [ -n "$sampler_pid" ] && kill "$sampler_pid" 2>/dev/null && wait "$sampler_pid" 2>/dev/null; }
trap cleanup EXIT

# Idle GPU readings before the first request and after the loop bracket the run.
sleep 3
timeout "$agent_timeout_s" uv run --package agentwatch-agent \
  python -m agentwatch_agent run --task "$task" --ollama-url "$OLLAMA_URL" \
  --api-url "$api_url" --output-dir "$out/agent-runs"
agent_status=$?
sleep 3

# A sampler that exited early leaves a gap at the end of gpu-samples.csv; say so explicitly.
if [ -z "$sampler_pid" ]; then
  sampler_state="not started (nvidia-smi unavailable)"
elif kill -0 "$sampler_pid" 2>/dev/null; then
  sampler_state="running at end of run"
else
  wait "$sampler_pid"
  sampler_state="exited early with status $? (see gpu-sampler.err)"
  sampler_pid=
fi
{
  echo "probe_finished_utc=$(date -u +%FT%T.%NZ)"
  echo "nvidia_smi_timestamp_utc_offset_end=$(date +%z)"
  echo "gpu_sampler=$sampler_state"
  echo "agent_run_exit_status=$agent_status"
} >> "$out/probe-meta.txt"
exit "$agent_status"
