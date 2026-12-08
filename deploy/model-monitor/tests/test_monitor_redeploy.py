"""redeploy-after-retrain.sh: the wait for the Model pipeline run and the deploy dispatches that
follow it. A fake `gh` on PATH stands in for GitHub: no test touches a network or a real clock
(the bounds are shortened through the script's own environment overrides)."""

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "redeploy-after-retrain.sh"
DISPATCHED_AT = "2026-12-07T12:00:00Z"
LIST_COMMAND = (
    "run list --workflow model.yaml --event workflow_dispatch --branch main --limit 5"
    " --json databaseId,createdAt,status"
)
DEPLOY_COMMANDS = [
    "workflow run deploy-model.yaml --ref main -f lane=candidate -f automatic=true",
    "workflow run deploy-model.yaml --ref main -f lane=production -f automatic=true",
]

pytestmark = pytest.mark.skipif(shutil.which("jq") is None, reason="the script needs jq")

# A scripted `gh`: every call is logged; `run list` and `run view` print the next line of their
# script file (the last line repeats once the script is used up) and a line `ERROR` makes the call
# fail like a transient network error; `workflow run` fails for the lane named in FAKE_GH_FAIL_LANE.
FAKE_GH = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_GH_DIR/calls.log"
next_line() {
  local script="$FAKE_GH_DIR/$1.script" counter="$FAKE_GH_DIR/$1.count" n
  n=$(( $(cat "$counter" 2> /dev/null || echo 0) + 1 ))
  echo "$n" > "$counter"
  total=$(wc -l < "$script")
  if [ "$n" -gt "$total" ]; then n=$total; fi
  sed -n "${n}p" "$script"
}
case "$1 $2" in
  "run list" | "run view")
    line=$(next_line "$1-$2")
    if [ "$line" = "ERROR" ]; then echo "HTTP 502" >&2; exit 1; fi
    echo "$line"
    ;;
  "workflow run")
    if [ -n "${FAKE_GH_FAIL_LANE:-}" ] && [[ "$*" == *"lane=${FAKE_GH_FAIL_LANE} "* ]]; then exit 1; fi
    ;;
  *) echo "unexpected gh call: $*" >&2; exit 99 ;;
esac
"""


def listing(*runs: tuple[object, str]) -> str:
    return json.dumps(
        [
            {"databaseId": run_id, "createdAt": created, "status": "queued"}
            for run_id, created in runs
        ]
    )


def view(status: str, conclusion: str = "") -> str:
    return json.dumps({"status": status, "conclusion": conclusion})


class Sandbox:
    def __init__(self, root: Path) -> None:
        self.dir = root / "gh-state"
        self.dir.mkdir()
        bin_dir = root / "bin"
        bin_dir.mkdir()
        gh = bin_dir / "gh"
        gh.write_text(FAKE_GH, encoding="utf-8")
        gh.chmod(0o755)
        self.bin_dir = bin_dir
        self.github_output = root / "github-output"
        self.github_output.write_text("", encoding="utf-8")

    def script(self, name: str, *lines: str) -> None:
        (self.dir / f"{name}.script").write_text("\n".join(lines) + "\n", encoding="utf-8")

    def run(self, **overrides: str) -> subprocess.CompletedProcess[str]:
        env = {
            **os.environ,
            "PATH": f"{self.bin_dir}{os.pathsep}{os.environ['PATH']}",
            "FAKE_GH_DIR": str(self.dir),
            "GITHUB_OUTPUT": str(self.github_output),
            "DISPATCHED_AT": DISPATCHED_AT,
            "FIND_TIMEOUT_SECONDS": "5",
            "FIND_INTERVAL_SECONDS": "0.01",
            "POLL_TIMEOUT_SECONDS": "5",
            "POLL_INTERVAL_SECONDS": "0.01",
            **overrides,
        }
        return subprocess.run(
            ["bash", str(SCRIPT)], env=env, capture_output=True, text=True, timeout=60, check=False
        )

    def calls(self) -> list[str]:
        log = self.dir / "calls.log"
        return log.read_text(encoding="utf-8").splitlines() if log.exists() else []

    def deploy_calls(self) -> list[str]:
        return [call for call in self.calls() if call.startswith("workflow run")]

    def outputs(self) -> dict[str, str]:
        pairs = (line.split("=", 1) for line in self.github_output.read_text().splitlines())
        return {key: value for key, value in pairs}


@pytest.fixture
def sandbox(tmp_path: Path) -> Sandbox:
    return Sandbox(tmp_path)


def test_a_successful_pipeline_dispatches_both_deploys_candidate_first(sandbox: Sandbox) -> None:
    sandbox.script(
        "run-list", listing((900, "2026-12-07T11:00:00Z"), (111, "2026-12-07T12:00:03Z"))
    )
    sandbox.script("run-view", view("queued"), view("in_progress"), view("completed", "success"))
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    assert sandbox.deploy_calls() == DEPLOY_COMMANDS
    assert sandbox.calls()[0] == LIST_COMMAND
    assert "run view 111 --json status,conclusion" in sandbox.calls()
    assert sandbox.outputs() == {"pipeline_run_id": "111", "outcome": "success"}


@pytest.mark.parametrize("conclusion", ["failure", "cancelled", "timed_out", "skipped"])
def test_a_pipeline_that_did_not_succeed_dispatches_nothing(
    sandbox: Sandbox, conclusion: str
) -> None:
    sandbox.script("run-list", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script("run-view", view("in_progress"), view("completed", conclusion))
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    assert sandbox.deploy_calls() == []
    assert sandbox.outputs() == {"pipeline_run_id": "111", "outcome": conclusion}
    assert "no deploy is dispatched" in result.stdout


def test_no_pipeline_run_after_the_dispatch_warns_and_dispatches_nothing(
    sandbox: Sandbox,
) -> None:
    sandbox.script("run-list", listing((900, "2026-12-07T11:59:59Z")))
    result = sandbox.run(FIND_TIMEOUT_SECONDS="0")
    assert result.returncode == 0, result.stderr
    assert "::warning::" in result.stdout
    assert sandbox.deploy_calls() == []
    assert not any(call.startswith("run view") for call in sandbox.calls())
    assert sandbox.outputs() == {"outcome": "not_found"}


def test_an_empty_run_list_is_not_found_not_a_crash(sandbox: Sandbox) -> None:
    sandbox.script("run-list", "[]")
    result = sandbox.run(FIND_TIMEOUT_SECONDS="0")
    assert result.returncode == 0, result.stderr
    assert sandbox.outputs() == {"outcome": "not_found"}


def test_a_run_created_exactly_at_the_dispatch_time_counts(sandbox: Sandbox) -> None:
    sandbox.script("run-list", listing((111, DISPATCHED_AT)))
    sandbox.script("run-view", view("completed", "success"))
    assert sandbox.run().returncode == 0
    assert sandbox.outputs()["pipeline_run_id"] == "111"


def test_the_newest_run_after_the_dispatch_is_the_one_waited_for(sandbox: Sandbox) -> None:
    sandbox.script(
        "run-list",
        listing(
            (112, "2026-12-07T12:00:09Z"),
            (111, "2026-12-07T12:00:01Z"),
            (900, "2026-12-07T11:00:00Z"),
        ),
    )
    sandbox.script("run-view", view("completed", "success"))
    assert sandbox.run().returncode == 0
    assert "run view 112 --json status,conclusion" in sandbox.calls()
    assert not any("run view 111" in call for call in sandbox.calls())


def test_a_run_that_appears_after_a_few_listings_is_found(sandbox: Sandbox) -> None:
    sandbox.script("run-list", "[]", "ERROR", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script("run-view", view("completed", "success"))
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    assert sandbox.deploy_calls() == DEPLOY_COMMANDS
    assert sandbox.outputs()["outcome"] == "success"


@pytest.mark.parametrize("bad_id", ["1; echo pwned", "abc", "", "-5"])
def test_an_id_that_is_not_digits_is_never_used(sandbox: Sandbox, bad_id: str) -> None:
    sandbox.script("run-list", listing((bad_id, "2026-12-07T12:00:03Z")))
    result = sandbox.run(FIND_TIMEOUT_SECONDS="0")
    assert result.returncode == 0, result.stderr
    assert sandbox.outputs() == {"outcome": "not_found"}
    assert not any(call.startswith("run view") for call in sandbox.calls())


def test_a_transient_gh_error_while_waiting_is_retried(sandbox: Sandbox) -> None:
    sandbox.script("run-list", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script(
        "run-view", "ERROR", "not json", view("in_progress"), view("completed", "success")
    )
    result = sandbox.run()
    assert result.returncode == 0, result.stderr
    assert sandbox.deploy_calls() == DEPLOY_COMMANDS
    assert sandbox.outputs()["outcome"] == "success"
    assert sum(call.startswith("run view") for call in sandbox.calls()) == 4


def test_a_pipeline_that_never_finishes_times_out_and_dispatches_nothing(
    sandbox: Sandbox,
) -> None:
    sandbox.script("run-list", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script("run-view", view("in_progress"))
    result = sandbox.run(POLL_TIMEOUT_SECONDS="0")
    assert result.returncode == 1
    assert "::error::" in result.stdout
    assert "did not finish" in result.stdout
    assert sandbox.deploy_calls() == []
    assert sandbox.outputs() == {"pipeline_run_id": "111", "outcome": "poll_timeout"}


def test_a_gh_that_keeps_failing_while_waiting_times_out(sandbox: Sandbox) -> None:
    sandbox.script("run-list", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script("run-view", "ERROR")
    result = sandbox.run(POLL_TIMEOUT_SECONDS="0")
    assert result.returncode == 1
    assert sandbox.outputs()["outcome"] == "poll_timeout"
    assert sandbox.deploy_calls() == []


@pytest.mark.parametrize("lane", ["candidate", "production"])
def test_a_failed_deploy_dispatch_fails_the_step_but_still_tries_the_other_lane(
    sandbox: Sandbox, lane: str
) -> None:
    sandbox.script("run-list", listing((111, "2026-12-07T12:00:03Z")))
    sandbox.script("run-view", view("completed", "success"))
    result = sandbox.run(FAKE_GH_FAIL_LANE=lane)
    assert result.returncode == 1
    assert sandbox.deploy_calls() == DEPLOY_COMMANDS
    assert sandbox.outputs()["outcome"] == "deploy_dispatch_failed"


@pytest.mark.parametrize(
    "overrides",
    [
        {"DISPATCHED_AT": ""},
        {"DISPATCHED_AT": "2026-12-07 12:00:00"},
        {"DISPATCHED_AT": "2026-12-07T12:00:00Z; rm -rf /"},
        {"POLL_TIMEOUT_SECONDS": "soon"},
        {"POLL_INTERVAL_SECONDS": "-1"},
        {"FIND_INTERVAL_SECONDS": "1e3"},
    ],
)
def test_a_bad_setting_is_refused_before_any_gh_call(sandbox: Sandbox, overrides: dict) -> None:
    result = sandbox.run(**overrides)
    assert result.returncode == 2
    assert sandbox.calls() == []
    assert sandbox.outputs() == {}
