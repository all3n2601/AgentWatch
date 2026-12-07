"""Checks of real-pair-attribution-latency.sh: its refusals before doing anything, and how it
passes a stop signal on to the measurement tool.

The script is copied into a temporary repository layout so it can only write evidence there.
For the refusals, `curl`/`uv` are replaced by recorders. For the stop signal, the worker, the
tool and every outside command are small shell fakes. No real worker, model server or agent is
started.
"""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "real-pair-attribution-latency.sh"
DATABASE_CHECK = SCRIPT.parent / "latency_database.py"
BASH = shutil.which("bash")
TIMEOUT_SECONDS = 30
DATABASE = "postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch_latency"

pytestmark = pytest.mark.skipif(BASH is None, reason="bash is required to run the script")


def run_script(
    tmp_path: Path,
    *arguments: str,
    database: str | None = DATABASE,
    contract: str | None = None,
) -> tuple[subprocess.CompletedProcess, Path, Path]:
    repo = tmp_path / "repo"
    script = repo / "deploy" / "diagnostics" / SCRIPT.name
    script.parent.mkdir(parents=True)
    shutil.copy(SCRIPT, script)
    live_contract = repo / "pipelines" / "model" / "evaluation-contract.toml"
    live_contract.parent.mkdir(parents=True)
    live_contract.write_text('version = "eval-contract-v0"\n')
    shutil.copy(DATABASE_CHECK, script.parent / DATABASE_CHECK.name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    calls = tmp_path / "calls.log"
    for tool in ("curl", "uv"):
        recorder = bin_dir / tool
        recorder.write_text(f'#!/bin/sh\necho "{tool} $*" >> "{calls}"\nexit 1\n')
        recorder.chmod(0o755)
    environment = {
        key: value
        for key, value in os.environ.items()
        if key
        not in {"AGENTWATCH_LATENCY_DATABASE_URL", "AGENTWATCH_LATENCY_CONTRACT", "OLLAMA_URL"}
    } | {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    if database is not None:
        environment["AGENTWATCH_LATENCY_DATABASE_URL"] = database
    if contract is not None:
        environment["AGENTWATCH_LATENCY_CONTRACT"] = contract
    completed = subprocess.run(
        [BASH, str(script), *arguments],
        capture_output=True,
        text=True,
        env=environment,
        timeout=TIMEOUT_SECONDS,
        check=False,
    )
    return completed, repo, calls


def pair(tmp_path: Path) -> tuple[str, str]:
    candidates, calibration = tmp_path / "candidates", tmp_path / "calibration"
    candidates.mkdir()
    calibration.mkdir()
    return str(candidates), str(calibration)


@pytest.mark.parametrize(
    ("arguments", "message"),
    [
        ((), "Usage"),
        (("vllm", "preflight", "extra"), "Usage"),
        (("tensorrt",), "BACKEND must be vllm or ollama"),
        (("vllm", "measure-twice"), "may only be 'preflight'"),
    ],
)
def test_bad_arguments_exit_2_before_any_request(
    tmp_path: Path, arguments: tuple[str, ...], message: str
) -> None:
    candidates, calibration = pair(tmp_path)
    full = (candidates, calibration, *arguments) if arguments else ()

    completed, repo, calls = run_script(tmp_path, *full)

    assert completed.returncode == 2
    assert message in completed.stderr
    assert not calls.exists()
    assert not (repo / ".data").exists()


@pytest.mark.parametrize(
    ("database", "message"),
    [
        (None, "dedicated PostgreSQL database"),
        ("sqlite:///latency.db", "dedicated PostgreSQL database"),
        ("postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch", "not 'agentwatch'"),
        (
            "postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch_test?sslmode=disable",
            "not 'agentwatch_test'",
        ),
        # No path: libpq would fall back to a default database.
        ("postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432", "name one database"),
        ("postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/", "name one database"),
        # A parameter that libpq lets override the path's name.
        (
            (
                "postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch_latency"
                "?dbname=agentwatch"
            ),
            "without a dbname parameter",
        ),
        # Percent-encoded names are checked decoded, and case does not hide them.
        (
            "postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch%5Ftest",
            "not 'agentwatch_test'",
        ),
        ("postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/AgentWatch", "not 'AgentWatch'"),
        # Only a server on this machine, named once in the URL.
        (
            "postgresql://agentwatch:agentwatch_dev@db.example.com:5432/agentwatch_latency",
            "not 'db.example.com'",
        ),
        ("postgresql://agentwatch:agentwatch_dev@10.0.0.5/agentwatch_latency", "not '10.0.0.5'"),
        ("postgresql:///agentwatch_latency", "one loopback host"),
        ("postgresql://u:p@127.0.0.1,db.example.com/agentwatch_latency", "one loopback host"),
        # urlsplit ends the URL at "#"; libpq reads the parameters after it.
        (
            "postgresql://agentwatch:agentwatch_dev@127.0.0.1:5432/agentwatch_latency#?host=10.0.0.5",
            "must not contain '#'",
        ),
        (
            "postgresql://u:p@127.0.0.1/agentwatch_latency?host=db.example.com",
            "without a host parameter",
        ),
        (
            "postgresql://u:p@127.0.0.1/agentwatch_latency?hostaddr=10.0.0.5",
            "without a hostaddr parameter",
        ),
    ],
)
def test_the_measurement_never_uses_a_shared_database(
    tmp_path: Path, database: str | None, message: str
) -> None:
    candidates, calibration = pair(tmp_path)

    completed, repo, calls = run_script(
        tmp_path, candidates, calibration, "vllm", database=database
    )

    assert completed.returncode == 2
    assert message in completed.stderr
    assert not calls.exists()
    assert not (repo / ".data").exists()


def test_missing_pair_folders_and_an_unanswering_model_server_are_refused(tmp_path: Path) -> None:
    completed, repo, _ = run_script(tmp_path, str(tmp_path / "no"), str(tmp_path / "no"), "vllm")
    assert completed.returncode == 2
    assert "existing folders" in completed.stderr

    candidates, calibration = pair(tmp_path)
    completed, repo, calls = run_script(tmp_path / "second", candidates, calibration, "ollama")
    assert completed.returncode == 2
    assert "Set OLLAMA_URL" in completed.stderr

    completed, repo, calls = run_script(tmp_path / "third", candidates, calibration, "vllm")
    assert completed.returncode == 2
    assert "is not answering" in completed.stderr
    assert calls.read_text().startswith("curl ")
    assert "uv " not in calls.read_text()
    assert not (repo / ".data").exists()


def test_a_missing_evaluation_contract_is_refused_before_any_request(tmp_path: Path) -> None:
    candidates, calibration = pair(tmp_path)

    completed, repo, calls = run_script(
        tmp_path, candidates, calibration, "vllm", contract="pipelines/model/missing.toml"
    )

    assert completed.returncode == 2
    assert "AGENTWATCH_LATENCY_CONTRACT must name an evaluation contract file" in completed.stderr
    assert not calls.exists()
    assert not (repo / ".data").exists()


# --- A stop signal during the session ------------------------------------------------------

FAKE_CURL = """#!/bin/sh
for argument; do url=$argument; done
case "$url" in
  */health | */v1/models) echo '{}' ;;
  */readyz) [ -f "$STATE/worker-up" ] || exit 7 ;;
  */v1/live/attribution/model) echo '{"state": "ready_not_promoted"}' ;;
  *) exit 1 ;;
esac
"""
# The worker environment's Python: the database check passes, uvicorn waits until stopped, and
# the tool waits for a stop signal, then writes a failed report and exits 1 as the real one does.
FAKE_PYTHON = """#!/bin/sh
case "$*" in
  *"latency_database.py empty"*)
    env | grep '^PG' >"$STATE/database-check-env"
    exit 0 ;;
  "-m uvicorn"*)
    trap 'rm -f "$STATE/worker-up"; exit 0' TERM
    touch "$STATE/worker-up"
    while :; do sleep 0.05; done ;;
  "-m agentwatch_worker.agent_run_latency"*)
    report=
    previous=
    for argument; do
      [ "$previous" = --output ] && report=$argument
      previous=$argument
    done
    trap 'echo TERM >"$STATE/tool-signal"; echo "{\\"status\\": \\"failed\\"}" >"$report"; exit 1' TERM
    trap 'echo HUP >"$STATE/tool-signal"; echo "{\\"status\\": \\"failed\\"}" >"$report"; exit 1' HUP
    touch "$STATE/tool-started"
    while :; do sleep 0.05; done ;;
esac
exit 3
"""
# When a test asks (`hold-closing-check`), the first GPU reading after the tool has had its signal
# waits until the test releases it, so the test can signal the script during the closing check.
FAKE_NVIDIA_SMI = """#!/bin/sh
if [ -f "$STATE/hold-closing-check" ] && [ -f "$STATE/tool-signal" ] \
  && [ ! -f "$STATE/closing-check" ]; then
  touch "$STATE/closing-check"
  for _ in $(seq 400); do
    [ -f "$STATE/closing-release" ] && break
    sleep 0.05
  done
fi
echo fake
"""
WAIT_SECONDS = 20.0
POLL_SECONDS = 0.05


def fake_session(
    tmp_path: Path, extra_environment: dict[str, str] | None = None
) -> tuple[list[str], dict[str, str], Path, Path]:
    """A clean git checkout holding the script, fakes for every outside command, and the
    command and environment that start a measurement session against them."""
    repo = tmp_path / "repo"
    script = repo / "deploy" / "diagnostics" / SCRIPT.name
    script.parent.mkdir(parents=True)
    shutil.copy(SCRIPT, script)
    shutil.copy(DATABASE_CHECK, script.parent / DATABASE_CHECK.name)
    # The script refuses to start without the evaluation contract its report names.
    live_contract = repo / "pipelines" / "model" / "evaluation-contract.toml"
    live_contract.parent.mkdir(parents=True)
    live_contract.write_text('version = "eval-contract-v0"\n')
    git = ["git", "-c", "user.name=fixture", "-c", "user.email=fixture@example.invalid"]
    subprocess.run([*git, "init", "-q", str(repo)], check=True, timeout=TIMEOUT_SECONDS)
    subprocess.run([*git, "-C", str(repo), "add", "."], check=True, timeout=TIMEOUT_SECONDS)
    subprocess.run(
        [*git, "-C", str(repo), "commit", "-qm", "fixture"], check=True, timeout=TIMEOUT_SECONDS
    )
    state, bin_dir, venv_bin = tmp_path / "state", tmp_path / "bin", tmp_path / "venv" / "bin"
    for folder in (state, bin_dir, venv_bin):
        folder.mkdir(parents=True)
    fakes = {
        bin_dir / "curl": FAKE_CURL,
        bin_dir / "uv": "#!/bin/sh\nexit 0\n",
        bin_dir / "nvidia-smi": FAKE_NVIDIA_SMI,
        bin_dir / "powershell.exe": "#!/bin/sh\necho windows_conditions=fake\n",
        venv_bin / "python": FAKE_PYTHON,
    }
    for path, text in fakes.items():
        path.write_text(text)
        path.chmod(0o755)
    candidates, calibration = pair(tmp_path)
    environment = (
        {
            key: value
            for key, value in os.environ.items()
            if key not in {"AGENTWATCH_LATENCY_DATABASE_URL", "OLLAMA_URL", "VLLM_URL"}
            # A developer's own libpq settings (PGUSER, PGPASSWORD) are not the fixture's.
            and not key.startswith("PG")
        }
        | {
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "AGENTWATCH_LATENCY_DATABASE_URL": DATABASE,
            "UV_PROJECT_ENVIRONMENT": str(tmp_path / "venv"),
            "STATE": str(state),
        }
        | (extra_environment or {})
    )
    return [BASH, str(script), candidates, calibration, "vllm"], environment, repo, state


def wait_for(path: Path) -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while not path.exists():
        assert time.monotonic() < deadline, f"{path.name} never appeared"
        time.sleep(POLL_SECONDS)


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
@pytest.mark.parametrize(
    ("sent", "received"),
    [(signal.SIGTERM, "TERM"), (signal.SIGHUP, "HUP"), (signal.SIGINT, "TERM")],
)
def test_a_stop_signal_is_passed_on_to_the_tool_and_the_session_is_closed(
    tmp_path: Path, sent: signal.Signals, received: str
) -> None:
    command, environment, repo, state = fake_session(tmp_path)
    session = subprocess.Popen(
        command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        wait_for(state / "tool-started")
        session.send_signal(sent)
        _, stderr = session.communicate(timeout=WAIT_SECONDS)
    finally:
        if session.poll() is None:
            session.kill()
            session.communicate()

    # The tool got the signal (INT as TERM), wrote its failed report, and its exit status is the
    # session's; the script waited for it, took the closing host check and stopped the worker.
    assert session.returncode == 1, stderr
    assert (state / "tool-signal").read_text().strip() == received
    assert not (state / "worker-up").exists()
    [out] = (repo / ".data" / "attribution-latency").iterdir()
    assert (out / "report.json").read_text().strip() == '{"status": "failed"}'
    assert (out / "report.json.sha256").exists()
    assert (out / "environment-after.txt").exists()
    session_lines = (out / "session.txt").read_text().splitlines()
    assert "tool_exit_status=1" in session_lines
    stopped_by = {signal.SIGTERM: "TERM", signal.SIGHUP: "HUP", signal.SIGINT: "INT"}[sent]
    assert f"stop_signal={stopped_by} (passed on to the tool)" in session_lines


@pytest.mark.skipif(not hasattr(signal, "SIGHUP"), reason="POSIX signals")
def test_a_stop_signal_after_the_tool_ended_still_closes_the_session(tmp_path: Path) -> None:
    command, environment, repo, state = fake_session(tmp_path)
    (state / "hold-closing-check").touch()
    session = subprocess.Popen(
        command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        wait_for(state / "tool-started")
        session.send_signal(signal.SIGTERM)
        # The tool has ended and the closing host check is running: a second stop arrives.
        wait_for(state / "closing-check")
        session.send_signal(signal.SIGTERM)
        (state / "closing-release").touch()
        _, stderr = session.communicate(timeout=WAIT_SECONDS)
    finally:
        if session.poll() is None:
            session.kill()
            session.communicate()

    assert session.returncode == 1, stderr
    assert not (state / "worker-up").exists()
    [out] = (repo / ".data" / "attribution-latency").iterdir()
    assert (out / "report.json.sha256").exists()
    session_lines = (out / "session.txt").read_text().splitlines()
    assert "tool_exit_status=1" in session_lines
    assert "stop_signal=TERM (passed on to the tool)" in session_lines
    assert "late_signal=TERM (after the tool ended; ignored)" in session_lines


def test_libpq_connection_variables_are_unset_before_the_database_is_checked(
    tmp_path: Path,
) -> None:
    redirecting = {
        "PGHOST": "db.example.com",
        "PGHOSTADDR": "10.0.0.5",
        "PGPORT": "6543",
        "PGDATABASE": "agentwatch",
        "PGSERVICE": "shared",
        "PGSERVICEFILE": str(tmp_path / "pg_service.conf"),
        "PGSYSCONFDIR": str(tmp_path),
        "PGOPTIONS": "-csearch_path=elsewhere",
    }
    command, environment, _, state = fake_session(tmp_path, redirecting)
    session = subprocess.Popen(
        command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
    )
    try:
        wait_for(state / "tool-started")
        session.send_signal(signal.SIGTERM)
        session.communicate(timeout=WAIT_SECONDS)
    finally:
        if session.poll() is None:
            session.kill()
            session.communicate()

    assert (state / "database-check-env").read_text() == ""
