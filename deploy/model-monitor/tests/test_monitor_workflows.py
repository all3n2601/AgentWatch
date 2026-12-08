"""The retrain jobs of both monitor workflows must finish the chain themselves: a Model pipeline run
created with GITHUB_TOKEN never fires deploy-model.yaml's `workflow_run`. These checks read the
workflow files (no GitHub, no network) and fail if either job loses its wait-and-redeploy step, its
bounded wait or its place after the dispatch, or if `actions: write` spreads to another job."""

import re
from pathlib import Path

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[3]
WORKFLOWS = REPOSITORY / ".github" / "workflows"
SCRIPT = "deploy/model-monitor/redeploy-after-retrain.sh"
WAIT_MINUTES_AT_MOST = 50  # POLL_TIMEOUT_SECONDS default in the script is 3000 s
RETRAIN_WORKFLOWS = ["monitor-model.yaml", "monitor-decay.yaml"]


def load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def step_index(steps: list[dict], needle: str) -> int:
    for index, step in enumerate(steps):
        if needle in str(step.get("run", "")):
            return index
    raise AssertionError(f"no step runs {needle!r}")


@pytest.mark.parametrize("name", RETRAIN_WORKFLOWS)
def test_the_retrain_job_waits_for_the_pipeline_after_dispatching_it(name: str) -> None:
    job = load(name)["jobs"]["retrain"]
    steps = job["steps"]
    dispatch = step_index(steps, "gh workflow run model.yaml")
    redeploy = step_index(steps, SCRIPT)
    assert dispatch < redeploy
    assert steps[dispatch]["id"] == "dispatch"
    assert "steps.dispatch.outcome == 'success'" in steps[redeploy]["if"]
    env = steps[redeploy]["env"]
    assert env["DISPATCHED_AT"] == "${{ steps.dispatch.outputs.dispatched_at }}"
    assert "dispatched_at=" in steps[dispatch]["run"]
    assert steps[dispatch]["run"].index("dispatched_at=") < steps[dispatch]["run"].index(
        "gh workflow run"
    )


@pytest.mark.parametrize("name", RETRAIN_WORKFLOWS)
def test_the_retrain_job_outlasts_the_wait(name: str) -> None:
    assert load(name)["jobs"]["retrain"]["timeout-minutes"] >= WAIT_MINUTES_AT_MOST + 10


@pytest.mark.parametrize("name", RETRAIN_WORKFLOWS)
def test_only_the_retrain_job_can_dispatch(name: str) -> None:
    jobs = load(name)["jobs"]
    assert jobs["retrain"]["permissions"]["actions"] == "write"
    for job_name, job in jobs.items():
        if job_name != "retrain":
            assert job["permissions"].get("actions") != "write", job_name
    assert load(name)["permissions"].get("actions") != "write"


@pytest.mark.parametrize("name", RETRAIN_WORKFLOWS)
def test_the_end_of_chain_message_is_sent_for_the_matching_cause(name: str) -> None:
    steps = load(name)["jobs"]["retrain"]["steps"]
    message = steps[step_index(steps, "retrain.py redeploy-message")]
    names_decay = re.search(r"--cause decay\b", message["run"]) is not None
    assert names_decay == (name == "monitor-decay.yaml")
    assert "steps.redeploy.outputs.outcome != ''" in message["if"]


def test_the_deploy_workflow_has_an_automatic_input_that_defaults_to_off() -> None:
    inputs = load("deploy-model.yaml")[True]["workflow_dispatch"]["inputs"]
    assert inputs["automatic"]["type"] == "boolean"
    assert inputs["automatic"]["default"] is False


def test_the_deploy_workflow_refuses_automatic_with_manual_only_inputs_first() -> None:
    steps = load("deploy-model.yaml")["jobs"]["deploy-model"]["steps"]
    assert steps[0]["name"] == "Refuse conflicting inputs"
    refusal = steps[0]["run"]
    for name in ("VERSION", "UNPIN", "REBUILD"):
        assert f'"${name}"' in refusal
    assert "exit 1" in refusal
