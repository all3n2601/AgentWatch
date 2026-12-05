"""The A01 GPU probe checks its worker credential before sampling, with a stub `curl`."""

import os
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "deploy/diagnostics/gpu-sampled-llm-run.sh"
REJECTED_MESSAGE = "AGENTWATCH_API_KEY must be visible ASCII"
REFUSED_MESSAGE = "refused the probe"


@pytest.fixture
def probe(tmp_path):
    """Run the script with a `curl` that answers 200 to /readyz, `live` to the live route and
    `policy` to the policy route (both 401 unless given)."""
    stub_dir = tmp_path / "bin"
    stub_dir.mkdir()
    log = tmp_path / "curl.log"
    stub = stub_dir / "curl"
    stub.write_text(
        "#!/usr/bin/env bash\n"
        'echo "ARGS: $*" >> "$STUB_LOG"\n'
        'if [[ " $* " == *" -K "* ]]; then cat >> "$STUB_LOG"; fi\n'
        'for argument in "$@"; do [[ $argument == *readyz ]] && exit 0; done\n'
        'for argument in "$@"; do\n'
        '  if [[ $argument == *policies* ]]; then printf "${STUB_POLICY_STATUS:-401}"; exit 0; fi\n'
        "done\n"
        'printf "${STUB_LIVE_STATUS:-401}"\n'
    )
    stub.chmod(0o755)

    def run(key: str | None, live: int = 401, policy: int = 401) -> tuple[int, str, str]:
        environment = {
            "PATH": f"{stub_dir}:{os.environ['PATH']}",
            "HOME": str(tmp_path),
            "STUB_LOG": str(log),
            "OLLAMA_URL": "http://127.0.0.1:1",
            "AGENTWATCH_API_URL": "http://127.0.0.1:1",
            "STUB_LIVE_STATUS": str(live),
            "STUB_POLICY_STATUS": str(policy),
        }
        if key is not None:
            environment["AGENTWATCH_API_KEY"] = key
        finished = subprocess.run(
            ["bash", str(SCRIPT), "probe-test-not-written"],
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        return finished.returncode, finished.stderr, log.read_text() if log.exists() else ""

    return run


def test_a_well_formed_key_reaches_curl_through_stdin_not_argv(probe):
    code, stderr, log = probe("aw_live_abc-123.XYZ")
    assert code == 2
    assert REFUSED_MESSAGE in stderr and REJECTED_MESSAGE not in stderr
    assert 'header = "Authorization: Bearer aw_live_abc-123.XYZ"' in log
    assert not any("aw_live_abc" in line for line in log.splitlines() if line.startswith("ARGS"))


def test_a_key_the_policy_route_refuses_is_refused_before_the_run(probe):
    code, stderr, log = probe("aw_live_abc-123.XYZ", live=200, policy=403)
    assert code == 2
    assert "refused GET /v1/policies/concurrency/coding-agent (status 403)" in stderr
    assert "--no-policy" in stderr and "aw_live_abc" not in stderr
    assert log.count("Bearer aw_live_abc-123.XYZ") == 2  # the live route and the policy route


def test_an_unexpected_policy_status_is_refused_not_ignored(probe):
    code, stderr, _ = probe("aw_live_abc-123.XYZ", live=200, policy=500)
    assert code == 2
    assert "status 500; expected 200" in stderr


def test_no_key_sends_no_header(probe):
    code, stderr, log = probe(None)
    assert (code, REFUSED_MESSAGE in stderr) == (2, True)
    assert "Authorization" not in log


@pytest.mark.parametrize(
    "key",
    [
        "aw_live_abc\n",
        "aw_\nlive_abc",
        "\naw_live_abc",
        "aw_live_abc\r",
        "aw live abc",
        " aw_live_abc",
        "aw_live_abc\t",
        'aw_live_"abc',
        "aw_live_\\abc",
        "aw_live_ключ",
        "aw_live_\x01abc",
    ],
)
def test_a_key_that_could_break_the_curl_config_is_refused_before_curl_sees_it(probe, key):
    code, stderr, log = probe(key)
    assert code == 2
    assert REJECTED_MESSAGE in stderr
    assert "Authorization" not in log
    assert "-K" not in log
