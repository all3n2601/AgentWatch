#!/usr/bin/env bash
# Real-pair attribution latency (declared in docs/attribution-latency/real-pair-declaration.md):
# start a worker that serves the given model pair, run the declared real agent runs through
# `agentwatch_worker.agent_run_latency`, and write its attribution-latency-v1 report beside a
# host check taken before and after. For WSL Ubuntu (or Linux) on the GPU laptop; the model
# server (vLLM or Ollama) and PostgreSQL must already be running. Nothing is overwritten, and a
# failed session keeps its report. Runbook: docs/attribution-serving.md.
#
# Usage:
#   AGENTWATCH_LATENCY_DATABASE_URL=postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch_latency \
#     deploy/diagnostics/real-pair-attribution-latency.sh CANDIDATES_DIR CALIBRATION_DIR BACKEND [preflight]
#
# BACKEND is vllm (VLLM_URL, default http://127.0.0.1:8000) or ollama (OLLAMA_URL, required).
# `preflight` starts the worker, checks that it serves the pair, writes pair-identity.json and a
# host check, and runs no agent. Evidence goes to .data/attribution-latency/real-pair-<mode>-<UTC>/.
# AGENTWATCH_LATENCY_CONTRACT names the evaluation contract the report's limit_source names, a
# repository-relative path (default pipelines/model/evaluation-contract.toml, the live one). The
# promotion gate counts the report only under that contract, so pass the file the pair was
# calibrated under, such as pipelines/model/evaluation-contract-v5.toml for a split-v5 pair.
set -u

usage() {
  echo "Usage: AGENTWATCH_LATENCY_DATABASE_URL=... $0 CANDIDATES_DIR CALIBRATION_DIR vllm|ollama [preflight]" >&2
  exit 2
}
[ $# -eq 3 ] || [ $# -eq 4 ] || usage
backend=$3
mode=${4:-measure}
case "$backend" in vllm | ollama) ;; *) echo "BACKEND must be vllm or ollama, got '$backend'" >&2; usage ;; esac
case "$mode" in measure | preflight) ;; *) echo "The fourth argument may only be 'preflight'" >&2; usage ;; esac
if [ ! -d "$1" ] || [ ! -d "$2" ]; then
  echo "CANDIDATES_DIR and CALIBRATION_DIR must be existing folders" >&2
  exit 2
fi
candidates=$(cd "$1" && pwd)
calibration=$(cd "$2" && pwd)

# A dedicated, local database keeps the measurement's runs out of everyone's development
# history: latency_database.py refuses a shared name, a non-loopback host and any URL parameter
# that could choose another database or server. After `uv sync` it also refuses a database that
# already holds runs.
# libpq also reads these from the environment, and they could point a connection at another
# server, database or service than the URL names; the checks and the worker use the URL alone.
unset PGHOST PGHOSTADDR PGPORT PGDATABASE PGSERVICE PGSERVICEFILE PGSYSCONFDIR PGOPTIONS PGTARGETSESSIONATTRS PGLOADBALANCEHOSTS
script_dir=$(cd "$(dirname "$0")" && pwd)
database_url="${AGENTWATCH_LATENCY_DATABASE_URL:-}"
if ! database_name=$(python3 "$script_dir/latency_database.py" url "$database_url"); then
  exit 2
fi

repo=$(cd "$(dirname "$0")/../.." && pwd)
cd "$repo" || exit 1
contract="${AGENTWATCH_LATENCY_CONTRACT:-pipelines/model/evaluation-contract.toml}"
if [ ! -f "$contract" ]; then
  echo "AGENTWATCH_LATENCY_CONTRACT must name an evaluation contract file, got '$contract'" >&2
  exit 2
fi

# Declared settings; changing any of them needs a new declaration commit first.
tasks=(fix-mean-empty fix-window-count fix-median-even fix-config-precedence fix-fahrenheit-offset fix-slug-case)
runs_per_task=3
poll_interval_seconds=2.0 # the dashboard's LIVE_POLL_INTERVAL_MS
visible_timeout_seconds=60
agent_run_timeout_seconds=600 # under the vLLM sample budget (769 s at 250 ms)
agent_timeout_seconds=720     # the agent's own limit plus time to close the run and clean up
worker_port=8091
worker_ready_timeout_seconds=120
api_url="http://127.0.0.1:$worker_port"

# The declared model, passed explicitly so VLLM_MODEL or AGENTWATCH_LLM_MODEL cannot change it.
if [ "$backend" = vllm ]; then
  model_name="Qwen/Qwen3-1.7B@70d244cc86cc"
  model_url="${VLLM_URL:-http://127.0.0.1:8000}"
  model_probe="$model_url/health"
else
  model_name="qwen3:1.7b"
  model_url="${OLLAMA_URL:-}"
  [ -n "$model_url" ] || { echo "Set OLLAMA_URL for the Ollama backend" >&2; exit 2; }
  model_probe="$model_url/api/tags"
fi
if ! curl -fsS --max-time 5 "$model_probe" >/dev/null 2>&1; then
  echo "The $backend server at $model_url is not answering ($model_probe); start it first." >&2
  exit 2
fi
if curl -fsS --max-time 2 "$api_url/readyz" >/dev/null 2>&1; then
  echo "Something already serves $api_url; stop it so this script starts the worker with the pair." >&2
  exit 2
fi

if ! revision=$(git rev-parse HEAD 2>/dev/null); then
  echo "Run from a git checkout, so the report records its code revision" >&2
  exit 2
fi
if [ "$mode" = measure ] && [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "Tracked files are modified; the declared session runs from a clean checkout" >&2
  exit 2
fi
on_wsl=$(grep -qi microsoft /proc/version 2>/dev/null && echo yes || echo no)
if [ "$on_wsl" = yes ] && [ -z "${UV_PROJECT_ENVIRONMENT:-}" ]; then
  # On a Windows checkout mounted in WSL, uv would otherwise replace the Windows .venv.
  export UV_PROJECT_ENVIRONMENT="$HOME/.venvs/agentwatch" UV_LINK_MODE=copy
fi
python_bin="${UV_PROJECT_ENVIRONMENT:-$repo/.venv}/bin/python"
smi=$(command -v nvidia-smi || true)
[ -z "$smi" ] && [ -x /usr/lib/wsl/lib/nvidia-smi ] && smi=/usr/lib/wsl/lib/nvidia-smi

mkdir -p "$repo/.data/attribution-latency"
out="$repo/.data/attribution-latency/real-pair-$mode-$(date -u +%Y%m%dT%H%M%SZ)"
# mkdir without -p fails if a session started in the same second already owns this folder.
if ! mkdir "$out" 2>/dev/null; then
  echo "Refusing to overwrite existing evidence: $out" >&2
  exit 2
fi

# Process names only, never window titles, which can name private documents.
windows_conditions='
$battery = Get-CimInstance Win32_Battery
$status = if ($battery) { $battery.BatteryStatus } else { "no battery" }
"windows_battery_status=$status (2 = on AC power, 1 = discharging)"
"windows_power_scheme=$(powercfg /getactivescheme)"
$readings = 1..3 | ForEach-Object {
  (Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor | Where-Object { $_.Name -eq "_Total" }).PercentProcessorTime
  Start-Sleep -Seconds 1
}
"windows_cpu_percent_3s_mean={0:N1}" -f ($readings | Measure-Object -Average).Average
"windows_processes_with_a_window:"
Get-Process | Where-Object { $_.MainWindowHandle -ne 0 } | Sort-Object ProcessName |
  ForEach-Object { "  {0} pid={1}" -f $_.ProcessName, $_.Id }
"windows_busiest_processes (percent of one core, now):"
Get-CimInstance Win32_PerfFormattedData_PerfProc_Process |
  Where-Object { $_.Name -ne "_Total" -and $_.Name -ne "Idle" -and $_.PercentProcessorTime -gt 0 } |
  Sort-Object PercentProcessorTime -Descending | Select-Object -First 15 |
  ForEach-Object { "  {0} pid={1} cpu={2}" -f $_.Name, $_.IDProcess, $_.PercentProcessorTime }
"windows_gpu_engine_use_by_process (nonzero percent):"
Get-CimInstance Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine |
  Where-Object { $_.UtilizationPercentage -gt 0 -and $_.Name -match "pid_(\d+)_.*engtype_(.+)$" } |
  ForEach-Object {
    $owner = Get-Process -Id $Matches[1] -ErrorAction SilentlyContinue
    $name = if ($owner) { $owner.ProcessName } else { "exited" }
    "  {0} pid={1} engine={2} percent={3}" -f $name, $Matches[1], $Matches[2], $_.UtilizationPercentage
  }'

host_check() {
  {
    echo "observed_utc=$(date -u +%FT%T.%NZ)"
    echo "wsl_loadavg=$(cut -d' ' -f1-3 /proc/loadavg)"
    echo "wsl_cpu_pressure=$(head -1 /proc/pressure/cpu 2>/dev/null || echo unavailable)"
    echo "wsl_busiest_processes:"
    ps -eo pid,pcpu,pmem,comm --sort=-pcpu | head -16
    if [ -n "$smi" ]; then
      echo "gpu:"
      "$smi" --query-gpu=name,pstate,utilization.gpu,memory.used,memory.total,power.draw --format=csv
      echo "gpu_compute_processes:"
      "$smi" --query-compute-apps=pid,process_name,used_memory --format=csv
    else
      echo "gpu=unavailable (no nvidia-smi)"
    fi
    if [ "$on_wsl" = yes ] && command -v powershell.exe >/dev/null; then
      timeout 90 powershell.exe -NoProfile -NonInteractive -Command "$windows_conditions" | tr -d '\r'
    else
      echo "windows_conditions=unavailable (not WSL)"
    fi
  } >"$1" 2>&1
}

{
  echo "mode=$mode"
  echo "started_utc=$(date -u +%FT%T.%NZ)"
  echo "code_revision=$revision"
  echo "backend=$backend"
  echo "model=$model_name"
  echo "model_url=$model_url"
  # The agent runs with these unset, so no DCGM or GPM resource is sampled (declared).
  echo "agent_dcgm_url=unset (AGENTWATCH_DCGM_URL was '${AGENTWATCH_DCGM_URL:-}')"
  echo "agent_gpm_file=unset (AGENTWATCH_GPM_FILE was '${AGENTWATCH_GPM_FILE:-}')"
  echo "agent_vllm_traces_file=${AGENTWATCH_VLLM_TRACES_FILE:-.data/otel/vllm-traces.jsonl (default)}"
  echo "candidates_dir=$candidates"
  echo "calibration_dir=$calibration"
  echo "evaluation_contract=$contract"
  echo "database=$database_name"
  echo "api_url=$api_url"
  echo "tasks=${tasks[*]}"
  echo "runs_per_task=$runs_per_task"
  echo "poll_interval_seconds=$poll_interval_seconds"
  echo "visible_timeout_seconds=$visible_timeout_seconds"
  echo "agent_run_timeout_seconds=$agent_run_timeout_seconds"
  echo "agent_timeout_seconds=$agent_timeout_seconds"
  echo "kernel=$(uname -r)"
} >"$out/session.txt"
if [ "$backend" = vllm ]; then
  curl -fsS --max-time 5 "$model_url/v1/models" >"$out/model-server.json" 2>&1
else
  curl -fsS --max-time 5 "$model_url/api/tags" >"$out/model-server.json" 2>&1
fi

# Sync once before anything is timed, so no step waits on an install.
if ! uv sync --frozen --all-packages >"$out/uv-sync.log" 2>&1; then
  echo "uv sync failed; see $out/uv-sync.log" >&2
  exit 2
fi
# The reason goes to the terminal only: a failing check could print host paths, which the
# evidence folder must not hold.
"$python_bin" "$script_dir/latency_database.py" empty "$database_url"
check_status=$?
if [ "$check_status" -ne 0 ]; then
  echo "refused=database check failed with exit status $check_status (reason on the terminal)" >>"$out/session.txt"
  exit 2
fi

worker_pid=
stop_worker() {
  if [ -n "$worker_pid" ] && kill -0 "$worker_pid" 2>/dev/null; then
    kill "$worker_pid"
    wait "$worker_pid" 2>/dev/null
  fi
  worker_pid=
}
trap stop_worker EXIT
AGENTWATCH_MODEL_CANDIDATES_DIR="$candidates" \
  AGENTWATCH_MODEL_CALIBRATION_DIR="$calibration" \
  AGENTWATCH_ALLOW_UNPROMOTED_MODEL=1 \
  DATABASE_URL="$database_url" \
  "$python_bin" -m uvicorn agentwatch_worker.app:app --host 127.0.0.1 --port "$worker_port" \
  >"$out/worker.log" 2>&1 &
worker_pid=$!
ready=no
for _ in $(seq "$worker_ready_timeout_seconds"); do
  if curl -fsS --max-time 2 "$api_url/readyz" >/dev/null 2>&1; then
    ready=yes
    break
  fi
  kill -0 "$worker_pid" 2>/dev/null || break
  sleep 1
done
if [ "$ready" != yes ]; then
  echo "The worker did not become ready; see $out/worker.log" >&2
  exit 2
fi
curl -fsS --max-time 5 "$api_url/v1/live/attribution/model" >"$out/model-status.json"

agent_command=("$python_bin" -m agentwatch_agent run --model-backend "$backend"
  --model "$model_name" --run-timeout "$agent_run_timeout_seconds" --output-dir "$out/agent-runs")
[ "$backend" = ollama ] && agent_command+=(--ollama-url "$model_url")
[ "$backend" = vllm ] && agent_command+=(--vllm-url "$model_url")
task_arguments=()
for task in "${tasks[@]}"; do task_arguments+=(--task "$task"); done
tool_arguments=(--base-url "$api_url" --candidates-dir "$candidates" --calibration-dir "$calibration"
  "${task_arguments[@]}" --runs-per-task "$runs_per_task"
  --poll-interval-seconds "$poll_interval_seconds" --visible-timeout-seconds "$visible_timeout_seconds"
  --agent-timeout-seconds "$agent_timeout_seconds" --output "$out/report.json"
  --agent-log-dir "$out/agent-logs" --contract "$contract")

# The tool runs in the background so that a stop signal reaching this script is passed on: the
# tool then stops the current agent and writes its failed report, and this script waits for it
# before taking the closing host check and stopping the worker. A background job of a
# non-interactive shell ignores SIGINT, so INT is passed on as TERM, which the tool handles.
tool_pid=
stop_signal=
late_signal=
forward_signal() {
  if [ -z "$tool_pid" ]; then
    stop_signal=${stop_signal:-$1} # passed on once the tool's process ID is known
  elif kill -0 "$tool_pid" 2>/dev/null; then
    stop_signal=${stop_signal:-$1}
    kill -s "$2" "$tool_pid" 2>/dev/null
  else
    late_signal=${late_signal:-$1} # the tool had already ended: nothing to pass on
  fi
}
wait_for_tool() {
  local code again
  while :; do
    wait "$tool_pid"
    code=$?
    [ "$code" -le 128 ] && return "$code"
    # Above 128: a trapped signal interrupted `wait`, or the tool ended on a signal.
    if kill -0 "$tool_pid" 2>/dev/null; then
      continue # still finishing its report
    fi
    # It exited, perhaps just after the interrupted wait. Bash keeps a reaped child's status, so
    # one more wait returns it; 127 means it was already returned, and `code` is that status.
    wait "$tool_pid"
    again=$?
    [ "$again" -ne 127 ] && code=$again
    return "$code"
  done
}

# The tool passes its environment to each agent; DCGM and GPM sampling stay off.
unset AGENTWATCH_DCGM_URL AGENTWATCH_GPM_FILE
host_check "$out/environment-before.txt"
trap 'forward_signal TERM TERM' TERM
trap 'forward_signal HUP HUP' HUP
trap 'forward_signal INT TERM' INT
if [ "$mode" = preflight ]; then
  "$python_bin" -m agentwatch_worker.agent_run_latency "${tool_arguments[@]}" --preflight-only \
    -- "${agent_command[@]}" >"$out/pair-identity.json" &
else
  "$python_bin" -m agentwatch_worker.agent_run_latency "${tool_arguments[@]}" -- "${agent_command[@]}" &
fi
tool_pid=$!
# A signal that arrived before the tool's process ID was known is passed on now.
if [ -n "$stop_signal" ]; then
  kill -s TERM "$tool_pid" 2>/dev/null
fi
wait_for_tool
status=$?
# The tool has ended. A stop signal now is recorded, not obeyed, so the closing host check (up to
# 90 s), the report's hash and the session's closing lines are still written.
trap 'late_signal=${late_signal:-TERM}' TERM
trap 'late_signal=${late_signal:-HUP}' HUP
trap 'late_signal=${late_signal:-INT}' INT
[ "$mode" = preflight ] && [ "$status" -eq 0 ] && cat "$out/pair-identity.json"
host_check "$out/environment-after.txt"
stop_worker
if [ -f "$out/report.json" ]; then
  (cd "$out" && sha256sum report.json >report.json.sha256)
fi
{
  echo "finished_utc=$(date -u +%FT%T.%NZ)"
  echo "tool_exit_status=$status"
  if [ -n "$stop_signal" ]; then echo "stop_signal=$stop_signal (passed on to the tool)"; fi
  if [ -n "$late_signal" ]; then echo "late_signal=$late_signal (after the tool ended; ignored)"; fi
} >>"$out/session.txt"
echo "Evidence: $out (exit status $status)"
exit "$status"
