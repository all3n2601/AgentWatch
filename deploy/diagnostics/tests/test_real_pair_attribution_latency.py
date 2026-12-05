"""Argument checks of real-pair-attribution-latency.sh, which must refuse before doing anything.

The script is copied into a temporary repository layout so it can only write evidence there,
and `curl`/`uv` are replaced by recorders. No worker, model server or agent is started.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "real-pair-attribution-latency.sh"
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
