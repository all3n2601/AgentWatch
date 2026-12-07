"""Runner behaviour against the in-memory live server and a scripted model (test doubles)."""

import json
import threading
import time
from pathlib import Path
from urllib.error import URLError

import pytest
from agent_test_doubles import SOLVE_MEAN, FakeGpu, ScriptedModel, chat_response
from agentwatch_agent import runner as runner_module
from agentwatch_agent.config import RunLimits
from agentwatch_agent.delivery import COMPLETION_REFUSED, RetryPolicy, replay_journal
from agentwatch_agent.errors import RunNotStarted
from agentwatch_agent.runner import NO_TOOL_CALL_OR_ANSWER, AgentRunner, is_agent_decision_failure
from agentwatch_agent.workspace import Workspace
from agentwatch_sdk.evidence_timings import (
    model_call_timing,
    project_test_run_timing,
    retrieval_timing,
)

NO_SLEEP = RetryPolicy(attempts=2, initial_backoff_seconds=0, max_backoff_seconds=0)


def make_runner(task, server, model, tmp_path, **overrides):
    settings = {
        "task": task,
        "model": model,
        "transport": server,
        "output_dir": tmp_path / "run",
        # 900 s / 0.06 s x 5 CPU metrics = 75,000 records, inside the 80,000 sample budget.
        "sampling_interval_seconds": 0.06,
        "cancel_poll_seconds": 0.05,
        "flush_interval_seconds": 0.05,
        "retry": NO_SLEEP,
        "proc": tmp_path / "no-procfs",
    } | overrides
    return AgentRunner(**settings)


def evidence(outcome):
    return json.loads(Path(outcome.evidence_path).read_text())


def step_states(server):
    return {step_id: event.state for step_id, event in server.only_run().steps.items()}


def test_successful_task_produces_one_correlated_run(mean_task, server, tmp_path):
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert (outcome.state, outcome.task_passed, outcome.delivery_complete) == (
        "completed",
        True,
        True,
    )
    assert run.state == "completed"
    assert step_states(server) == {
        "agent-run": "completed",
        **{f"model-call-{i}": "completed" for i in range(1, 6)},
        "tool-1-search_docs": "completed",
        "tool-2-read_file": "completed",
        "tool-3-apply_patch": "completed",
        "tool-4-run_tests": "completed",
        "verify-tests": "completed",
    }
    events = list(run.steps.values())
    assert len({e.trace_id for e in events}) == 1
    assert {e.parent_step_id for e in events if e.step_id != "agent-run"} == {"agent-run"}
    types = {e.step_id: e.step_type for e in events}
    assert types["tool-1-search_docs"] == "retrieval"
    assert types["model-call-1"] == "model_call"
    resources = {r.resource_id: r.resource_class for r in run.registration.resources}
    assert resources[run.steps["model-call-1"].resource_id] == "inference"
    assert resources[run.steps["tool-1-search_docs"].resource_id] == "retrieval"
    assert resources[run.steps["verify-tests"].resource_id] == "cpu_sandbox"
    assert run.steps["verify-tests"].cpu_scope == "process_and_children"
    assert run.steps["model-call-1"].cpu_seconds is None

    saved = evidence(outcome)
    assert saved["configuration_digest"] == run.registration.configuration_digest
    assert saved["task"]["task_id"] == run.registration.task_id == "fix-mean-empty-r1"
    assert saved["cleanup"]["workspace_removed"] is True
    assert saved["verification"]["outcome"] == "passed"
    span_by_step = {e.step_id: e.span_id for e in events}
    for call in saved["model_calls"]:
        assert call["span_id"] == span_by_step[call["step_id"]]
        assert call["metrics"]["eval_count"] == 7
    samples = [r for r in run.records.values() if r["record_type"] == "resource_sample"]
    assert samples and all(s["availability"] == "unsupported" for s in samples)
    assert saved["resource_sampling"]["rounds_read"] * 5 == len(samples)


def test_runner_registers_its_sampling_interval(mean_task, server, tmp_path):
    outcome = make_runner(
        mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path, sampling_interval_seconds=0.07
    ).run()
    # Telemetry coverage is judged against this declaration, never against a guessed constant.
    assert server.only_run().registration.sampling_interval_seconds == 0.07
    # A resend replays the journaled registration, so it must carry the same declaration.
    (journaled,) = [e for e in journal_entries(outcome) if e["kind"] == "registration"]
    assert journaled["payload"]["sampling_interval_seconds"] == 0.07


def test_runner_registers_the_models_name_as_the_run_label(mean_task, server, tmp_path):
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert server.only_run().registration.model == "scripted-test-double"
    (journaled,) = [e for e in journal_entries(outcome) if e["kind"] == "registration"]
    assert journaled["payload"]["model"] == "scripted-test-double"


def test_model_receives_tool_results_and_allowlisted_definitions(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN)
    make_runner(mean_task, server, model, tmp_path).run()
    last = model.payloads[-1]["messages"]
    tool_results = [json.loads(m["content"]) for m in last if m["role"] == "tool"]
    assert tool_results[0]["results"][0]["section"] == "Mean of an empty input"
    assert tool_results[3]["outcome"] == "passed"
    assert {t["function"]["name"] for t in model.payloads[0]["tools"]} == {
        "search_docs",
        "read_file",
        "apply_patch",
        "run_tests",
    }
    assert model.payloads[0]["options"]["temperature"] == 0


def test_wrong_patch_fails_the_run_through_independent_verification(mean_task, server, tmp_path):
    script = [
        chat_response(tool_calls=[("apply_patch", {"patch_id": "return-zero-for-empty"})]),
        chat_response("Applied the patch; tests pass."),  # The model's claim is not trusted.
    ]
    outcome = make_runner(mean_task, server, ScriptedModel(script), tmp_path).run()
    assert (outcome.state, outcome.task_passed) == ("failed", False)
    assert server.only_run().reason == (
        "Agent finished, but the runner's verification tests did not pass"
    )
    # The root step carries the run's outcome rather than reporting success.
    root = server.only_run().steps["agent-run"]
    assert (root.state, root.reason) == ("failed", server.only_run().reason)
    assert step_states(server)["verify-tests"] == "completed"
    assert evidence(outcome)["verification"]["outcome"] == "failed"


def test_rejected_call_is_never_executed_and_the_model_can_correct(mean_task, server, tmp_path):
    script = [
        chat_response(tool_calls=[("run_shell", {"command": "rm -rf /"})]),
        *SOLVE_MEAN,
    ]
    outcome = make_runner(mean_task, server, ScriptedModel(script), tmp_path).run()
    rejected = server.only_run().steps["tool-1-rejected"]
    assert (rejected.state, rejected.sequence, rejected.started_tick_ns) == ("failed", 1, None)
    assert rejected.reason.startswith("Rejected tool call: Unknown tool")
    assert outcome.state == "completed"
    record = evidence(outcome)["tool_calls"][0]
    assert (record["status"], record["requested_name"]) == ("rejected", "run_shell")


def test_failed_tool_is_returned_to_the_model_and_recorded(mean_task, server, tmp_path):
    script = [
        chat_response(tool_calls=[("apply_patch", {"patch_id": "return-none-for-empty"})]),
        chat_response(tool_calls=[("apply_patch", {"patch_id": "return-zero-for-empty"})]),
        chat_response("Done."),
    ]
    outcome = make_runner(mean_task, server, ScriptedModel(script), tmp_path).run()
    assert step_states(server)["tool-2-apply_patch"] == "failed"
    assert outcome.state == "completed"  # The first patch was right; verification decides.


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (URLError("connection refused"), "Model request failed (URLError)"),
        (RuntimeError("Invalid Ollama response"), "Model request failed (RuntimeError)"),
        ({"message": "not an object"}, "Model server returned a malformed chat response"),
        (chat_response(""), "Model replied with neither a tool call nor an answer"),
    ],
)
def test_model_failures_fail_the_run_with_a_shared_reason(
    mean_task, server, tmp_path, response, reason
):
    outcome = make_runner(mean_task, server, ScriptedModel([response]), tmp_path).run()
    run = server.only_run()
    assert (outcome.state, run.state, run.reason) == ("failed", "failed", reason)
    # Only the empty reply is the agent's own decision; the others are server failures.
    assert is_agent_decision_failure(outcome.reason) is (reason == NO_TOOL_CALL_OR_ANSWER)
    assert all(state in {"completed", "failed"} for state in step_states(server).values())
    assert evidence(outcome)["cleanup"]["workspace_removed"] is True


def test_model_call_limit_is_enforced(mean_task, server, tmp_path):
    script = [chat_response(tool_calls=[("read_file", {"path": "stats.py"})])] * 3
    runner = make_runner(
        mean_task, server, ScriptedModel(script), tmp_path, limits=RunLimits(max_model_calls=3)
    )
    outcome = runner.run()
    assert outcome.state == "failed"
    assert server.only_run().reason == "Model-call limit (3) reached without an answer"
    assert is_agent_decision_failure(outcome.reason)


def test_tool_call_limit_is_enforced(mean_task, server, tmp_path):
    calls = [("read_file", {"path": "stats.py"})] * 3
    runner = make_runner(
        mean_task,
        server,
        ScriptedModel([chat_response(tool_calls=calls)]),
        tmp_path,
        limits=RunLimits(max_tool_calls=2),
    )
    outcome = runner.run()
    assert outcome.state == "failed"
    assert server.only_run().reason == "Tool-call limit (2) reached"
    assert is_agent_decision_failure(outcome.reason)


def run_until_blocked(runner, model, action, delivered_step=None, server=None):
    """Run while a helper performs `action` once the model is blocked on its request
    (and, if given, once `delivered_step` has reached the server)."""

    def helper():
        assert model.blocked.wait(10), "model request never started"
        if delivered_step is not None:
            assert server.wait_for_step(delivered_step), f"{delivered_step} never arrived"
        action()

    thread = threading.Thread(target=helper)
    thread.start()
    try:
        return runner.run()
    finally:
        model.block.set()
        thread.join()


def test_remote_cancellation_stops_work_and_records_cleanup(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=2)
    runner = make_runner(mean_task, server, model, tmp_path)
    outcome = run_until_blocked(
        runner,
        model,
        lambda: server.cancel(next(iter(server.runs)), "Stopped by reviewer"),
        delivered_step="model-call-2",
        server=server,
    )
    run = server.only_run()
    assert (outcome.state, run.state, run.reason) == (
        "cancelled",
        "cancelled",
        "Stopped by reviewer",
    )
    states = step_states(server)
    assert states["model-call-2"] == "cancelled" and states["agent-run"] == "cancelled"
    assert run.steps["model-call-2"].sequence == 2
    saved = evidence(outcome)
    assert saved["cancellation"]["source"] == "live_api"
    assert saved["cancellation"]["cleanup_confirmed_by_service"] is None
    assert saved["cleanup"] == saved["cleanup"] | {
        "workspace_removed": True,
        "abandoned_model_request": True,
    }
    assert outcome.delivery_complete


def test_local_signal_cancels_the_run_itself(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=1)
    runner = make_runner(mean_task, server, model, tmp_path)
    outcome = run_until_blocked(
        runner,
        model,
        lambda: runner.request_cancel("signal", "Cancelled by operator signal SIGINT"),
    )
    run = server.only_run()
    assert (run.state, run.reason) == ("cancelled", "Cancelled by operator signal SIGINT")
    assert set(step_states(server).values()) == {"cancelled"}
    assert outcome.state == "cancelled"


def test_run_time_limit_abandons_a_slow_model(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=1)
    runner = make_runner(
        mean_task, server, model, tmp_path, limits=RunLimits(run_timeout_seconds=0.3)
    )
    try:
        outcome = runner.run()
    finally:
        model.block.set()
    assert outcome.state == "failed"
    # One wording for the run limit wherever it is hit (reasons feed dataset labels).
    assert server.only_run().reason == "Run exceeded its 0.3 s time limit"
    # The run stopped waiting for the request: the wait so far is not the request's wall time.
    call = evidence(outcome)["model_calls"][0]
    assert call["abandoned_request"] is True and call["request_wall_seconds"] > 0
    timing = server.only_run().steps["model-call-1"].model_call_timing
    assert timing == model_call_timing(call)
    assert timing.client_wall_seconds is None and timing.time_to_last_chunk_seconds is None
    assert timing.request_tick_ns is not None


def test_api_outage_keeps_a_replayable_journal(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=3)
    runner = make_runner(mean_task, server, model, tmp_path)

    def outage():
        server.down = True
        model.block.set()

    outcome = run_until_blocked(runner, model, outage)
    assert outcome.task_passed
    assert (outcome.state, outcome.delivery_complete) == ("completed_locally_undelivered", False)
    assert server.only_run().state == "running"
    saved = evidence(outcome)
    assert saved["delivery"]["pending"] > 0
    server.down = False
    report = replay_journal(outcome.journal_path, server, NO_SLEEP)
    run = server.only_run()
    assert report.run_id == outcome.run_id
    assert run.state == "completed"
    assert set(step_states(server).values()) == {"completed"}


def test_unreachable_api_at_registration_runs_nothing(mean_task, server, tmp_path):
    server.down = True
    model = ScriptedModel(SOLVE_MEAN)
    with pytest.raises(RunNotStarted, match="URLError"):
        make_runner(mean_task, server, model, tmp_path).run()
    saved = json.loads((tmp_path / "run/agent-evidence.json").read_text())
    assert saved["status"] == "not_started"
    assert saved["cleanup"]["workspace_removed"] is True
    assert model.payloads == []


# Review regressions (PR #27) --------------------------------------------------------------


def journal_entries(outcome):
    return [json.loads(line) for line in outcome.journal_path.read_text().splitlines()]


def test_failed_run_defers_closure_while_its_records_are_undelivered(mean_task, server, tmp_path):
    server.unavailable_calls = {"ingest"}
    model = ScriptedModel([URLError("model server down")])
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    run = server.only_run()
    # Closing now would make the service refuse the steps it has not seen yet.
    assert run.state == "running"
    assert (outcome.state, outcome.delivery_complete) == ("failed_locally_undelivered", False)
    deferred = [
        e for e in journal_entries(outcome) if e["kind"] == "run_change" and e.get("deferred")
    ]
    assert [e["payload"]["state"] for e in deferred] == ["failed"]
    server.unavailable_calls = set()
    report = replay_journal(outcome.journal_path, server, NO_SLEEP)
    assert (report.complete, run.state) == (True, "failed")
    assert step_states(server) == {"agent-run": "failed", "model-call-1": "failed"}


def test_cleanup_failure_still_closes_the_run_and_is_reported(
    mean_task, server, tmp_path, monkeypatch
):
    original = Workspace.remove

    def remove_then_fail(self):
        original(self)
        raise OSError("disk busy")

    monkeypatch.setattr(Workspace, "remove", remove_then_fail)
    with pytest.raises(OSError, match="disk busy"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert server.only_run().state == "completed"
    saved = json.loads((tmp_path / "run/agent-evidence.json").read_text())
    assert saved["cleanup"]["workspace_removed"] is False
    assert saved["cleanup_errors"] == ["OSError: disk busy"]


def test_agent_error_is_kept_when_cleanup_also_fails(mean_task, server, tmp_path, monkeypatch):
    original = Workspace.remove

    def remove_then_fail(self):
        original(self)
        raise OSError("disk busy")

    monkeypatch.setattr(Workspace, "remove", remove_then_fail)
    model = ScriptedModel([KeyError("unexpected runner bug")])
    with pytest.raises(KeyError):
        make_runner(mean_task, server, model, tmp_path).run()
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", "Runner error (KeyError)")


def test_setup_failure_after_registration_closes_the_run(mean_task, server, tmp_path, monkeypatch):
    def broken_sampler(*_args, **_kwargs):
        raise RuntimeError("cgroup discovery failed")

    monkeypatch.setattr(runner_module, "ResourceSampler", broken_sampler)
    with pytest.raises(RuntimeError, match="cgroup discovery failed"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", "Runner error (RuntimeError)")
    # The root step is submitted only when the run starts, so none exists yet.
    assert step_states(server) == {}
    saved = json.loads((tmp_path / "run/agent-evidence.json").read_text())
    assert saved["cleanup"]["workspace_removed"] is True
    assert saved["resource_sampling"] is None
    assert not [t for t in threading.enumerate() if t.name == "live-flusher" and t.is_alive()]


def test_workspace_failure_runs_nothing_and_registers_no_run(
    mean_task, server, tmp_path, monkeypatch
):
    def no_space(_task):
        raise OSError("no space left on device")

    monkeypatch.setattr(Workspace, "create", staticmethod(no_space))
    with pytest.raises(RunNotStarted, match="no space left"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert server.runs == {}
    assert json.loads((tmp_path / "run/agent-evidence.json").read_text())["status"] == "not_started"


def test_invalid_sample_budget_is_refused_before_anything_is_created(mean_task, server, tmp_path):
    with pytest.raises(ValueError, match="sample budget"):
        make_runner(
            mean_task,
            server,
            ScriptedModel(SOLVE_MEAN),
            tmp_path,
            limits=RunLimits(run_timeout_seconds=20_000),
            sampling_interval_seconds=0.25,
        )
    assert server.runs == {}
    assert not (tmp_path / "run").exists()


def blocked_placement_model():
    model = ScriptedModel(SOLVE_MEAN)
    model.placement_block = threading.Event()
    return model


def test_cancellation_is_not_delayed_by_a_placement_reading(mean_task, server, tmp_path):
    model = blocked_placement_model()
    runner = make_runner(mean_task, server, model, tmp_path)

    def cancel_during_reading():
        assert model.placement_started.wait(10)
        runner.request_cancel("signal", "Cancelled by operator signal SIGINT")

    helper = threading.Thread(target=cancel_during_reading)
    helper.start()
    started = time.monotonic()
    try:
        outcome = runner.run()
    finally:
        model.placement_block.set()
        helper.join()
    assert outcome.state == "cancelled"
    assert time.monotonic() - started < 5, "placement read held the runner after cancellation"
    placement = evidence(outcome)["model_calls"][0]["model_placement"]
    assert placement["status"] == "unavailable"
    assert placement["reason"].startswith("Not read: Cancelled")


def test_run_deadline_is_not_delayed_by_a_placement_reading(mean_task, server, tmp_path):
    model = blocked_placement_model()
    runner = make_runner(
        mean_task, server, model, tmp_path, limits=RunLimits(run_timeout_seconds=0.5)
    )
    started = time.monotonic()
    try:
        outcome = runner.run()
    finally:
        model.placement_block.set()
    assert time.monotonic() - started < 5
    assert outcome.state == "failed"
    assert server.only_run().reason == "Run exceeded its 0.5 s time limit"
    assert evidence(outcome)["model_calls"][0]["model_placement"]["status"] == "unavailable"


def test_failed_model_request_still_records_placement(mean_task, server, tmp_path):
    outcome = make_runner(mean_task, server, ScriptedModel([URLError("refused")]), tmp_path).run()
    placement = evidence(outcome)["model_calls"][0]["model_placement"]
    assert placement == {
        "source": "test double",
        "status": "unavailable",
        "reason": "not a model server",
    }


# Second review round (PR #27, 2dd827c) ----------------------------------------------------


def test_failed_request_time_excludes_the_placement_read(mean_task, server, tmp_path):
    model = ScriptedModel([URLError("refused")])
    model.placement_delay_seconds = 0.5
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    call = evidence(outcome)["model_calls"][0]
    assert call["model_placement"]["status"] == "unavailable"  # the read did happen
    assert call["request_wall_seconds"] < 0.4, "placement read was timed as the model request"


def test_overflowed_records_defer_the_closure(mean_task, server, tmp_path, monkeypatch):
    original = runner_module.LiveDelivery

    def small_queue(*args, **kwargs):
        return original(*args, **kwargs, max_pending=3)

    monkeypatch.setattr(runner_module, "LiveDelivery", small_queue)
    server.unavailable_calls = {"ingest"}
    model = ScriptedModel([URLError("model server down")])
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    assert server.only_run().state == "running", "closure sent before overflowed records"
    assert (outcome.state, outcome.resend_needed) == ("failed_locally_undelivered", True)
    assert evidence(outcome)["delivery"]["not_queued_overflow"] > 0
    server.unavailable_calls = set()
    report = replay_journal(outcome.journal_path, server, NO_SLEEP)
    assert (report.complete, server.only_run().state) == (True, "failed")


def test_dashboard_cancellation_with_pending_records_settles_on_resend(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=2)
    runner = make_runner(mean_task, server, model, tmp_path)

    def cancel_during_outage():
        server.unavailable_calls = {"ingest"}
        server.cancel(next(iter(server.runs)), "Stopped by reviewer")

    outcome = run_until_blocked(
        runner, model, cancel_during_outage, delivered_step="model-call-1", server=server
    )
    assert (outcome.state, outcome.resend_needed) == ("cancelled", True)
    kinds = [entry["kind"] for entry in journal_entries(outcome)]
    assert "remote_closure" in kinds
    server.unavailable_calls = set()
    report = replay_journal(outcome.journal_path, server, NO_SLEEP)
    assert (report.outcome, report.expected_state, report.final_state) == (
        "settled",
        "cancelled",
        "cancelled",
    )


def test_api_outage_when_starting_is_a_recoverable_failure(mean_task, server, tmp_path):
    server.unavailable_calls = {"change_state"}
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert server.only_run().state == "queued"
    assert (outcome.state, outcome.resend_needed) == ("failed_locally_undelivered", True)
    assert outcome.reason == "Live API unavailable when starting the run"
    server.unavailable_calls = set()
    report = replay_journal(outcome.journal_path, server, NO_SLEEP)
    assert (report.complete, server.only_run().state) == (True, "failed")


def test_verification_timeout_is_not_reported_as_failed_tests(mean_task, server, tmp_path):
    runner = make_runner(
        mean_task,
        server,
        ScriptedModel(SOLVE_MEAN),
        tmp_path,
        limits=RunLimits(test_timeout_seconds=0.001),
    )
    outcome = runner.run()
    run = server.only_run()
    expected = "Runner verification could not complete: The test suite exceeded its 0.001 s timeout"
    assert (outcome.state, run.reason) == ("failed", expected)
    assert run.steps["agent-run"].reason == expected
    assert run.steps["verify-tests"].state == "failed"
    verification = evidence(outcome)["verification"]
    assert verification["outcome"] == "timed_out"
    # The timed-out run's measured wall time still reaches the failed step's event.
    timing = run.steps["verify-tests"].test_run_timing
    assert timing == project_test_run_timing(verification)
    assert timing.subprocess_wall_seconds is not None


def test_local_setup_failure_is_not_blamed_on_the_live_api(
    mean_task, server, tmp_path, monkeypatch
):
    monkeypatch.setattr(Workspace, "create", staticmethod(lambda _task: 1 / 0))
    with pytest.raises(RunNotStarted) as error:
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert error.value.stage == "setup"
    server.down = True
    monkeypatch.undo()
    with pytest.raises(RunNotStarted) as error:
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path / "second").run()
    assert error.value.stage == "registration"


# Third review round (pre-merge audit) -----------------------------------------------------


def test_steps_end_before_background_shutdown_and_cleanup(mean_task, server, tmp_path, monkeypatch):
    original = runner_module.PeriodicFlusher
    stopped_at = {}

    class SlowStopFlusher(original):
        def __exit__(self, *exc):
            stopped_at["tick"] = runner.clock.tick()
            threading.Event().wait(0.3)  # e.g. a flush still retrying against a slow API
            return super().__exit__(*exc)

    monkeypatch.setattr(runner_module, "PeriodicFlusher", SlowStopFlusher)
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=2)
    runner = make_runner(mean_task, server, model, tmp_path)
    run_until_blocked(
        runner,
        model,
        lambda: runner.request_cancel("signal", "Cancelled by operator signal SIGINT"),
    )
    for step_id in ("model-call-2", "agent-run"):
        event = server.only_run().steps[step_id]
        assert event.finished_tick_ns <= stopped_at["tick"], f"{step_id} timed the shutdown"


def test_background_error_during_verification_fails_the_run(
    mean_task, server, tmp_path, monkeypatch
):
    original_verify = AgentRunner._verify

    def verify_then_sampler_dies(self, context):
        passed = original_verify(self, context)
        self._background[1].error = RuntimeError("sampler died")
        return passed

    monkeypatch.setattr(AgentRunner, "_verify", verify_then_sampler_dies)
    with pytest.raises(RuntimeError, match="sampler died"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", "Runner error (RuntimeError)")
    assert run.steps["agent-run"].state == "failed"
    saved = json.loads((tmp_path / "run/agent-evidence.json").read_text())
    assert saved["status"] == "failed"
    assert any("sampler died" in entry for entry in saved["background_errors"])


def test_a_tool_cut_short_by_the_run_limit_carries_the_run_limit_reason(
    mean_task, server, tmp_path, monkeypatch
):
    from agentwatch_agent import tools as tools_module
    from agentwatch_sandbox.project_tests import ProjectTestResult

    def slow_tests(_root, *, timeout_seconds, cancel):
        threading.Event().wait(timeout_seconds)
        return ProjectTestResult("timed_out", None, None, "", timeout_seconds, 0.0)

    monkeypatch.setattr(tools_module, "run_project_tests", slow_tests)
    model = ScriptedModel([chat_response(tool_calls=[("run_tests", {})])])
    outcome = make_runner(
        mean_task, server, model, tmp_path, limits=RunLimits(run_timeout_seconds=1)
    ).run()
    run = server.only_run()
    expected = "Run exceeded its 1 s time limit"
    assert (outcome.state, run.reason) == ("failed", expected)
    assert run.steps["tool-1-run_tests"].reason == expected
    # The cut-short test run's wall time is evidence too, on the event and in the record.
    tool = evidence(outcome)["tool_calls"][0]
    timing = run.steps["tool-1-run_tests"].test_run_timing
    assert timing == project_test_run_timing(tool["evidence"])
    assert timing.subprocess_wall_seconds == tool["evidence"]["timeout_seconds"] > 0


def test_failed_workspace_copy_leaves_no_temporary_directory(
    mean_task, server, tmp_path, monkeypatch
):
    import shutil
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    (tmp_path / "tmp").mkdir()

    def broken_copy(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(shutil, "copytree", broken_copy)
    with pytest.raises(RunNotStarted, match="disk full"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path / "out").run()
    assert list((tmp_path / "tmp").iterdir()) == []


def test_unwritable_output_directory_is_a_setup_failure(mean_task, server, tmp_path):
    blocker = tmp_path / "not-a-directory"
    blocker.write_text("")
    with pytest.raises(RunNotStarted) as error:
        make_runner(
            mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path, output_dir=blocker / "run"
        ).run()
    assert error.value.stage == "setup"
    assert server.runs == {}


def test_a_run_failed_remotely_fails_its_steps_too(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=2)
    runner = make_runner(mean_task, server, model, tmp_path)

    def fail_remotely():
        run = next(iter(server.runs.values()))
        with server.lock:
            server._close(run, "failed", "Failed by an operator")

    outcome = run_until_blocked(
        runner, model, fail_remotely, delivered_step="model-call-2", server=server
    )
    assert outcome.state == "failed"
    assert {step_states(server)[s] for s in ("model-call-2", "agent-run")} == {"failed"}


def test_refused_completion_after_full_delivery_closes_the_run_as_failed(
    mean_task, server, tmp_path
):
    server.refuse_completion = True
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", COMPLETION_REFUSED)
    assert (outcome.completion_refused, outcome.resend_needed) == (True, False)


# Final review (round-three changes) -------------------------------------------------------


def test_background_error_during_shutdown_fails_the_run(mean_task, server, tmp_path, monkeypatch):
    original = runner_module.ResourceSampler

    class FailsOnStop(original):
        def __exit__(self, *exc):
            result = super().__exit__(*exc)
            self.error = RuntimeError("last sample failed")
            return result

    monkeypatch.setattr(runner_module, "ResourceSampler", FailsOnStop)
    with pytest.raises(RuntimeError, match="last sample failed"):
        make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", "Runner error (RuntimeError)")
    saved = json.loads((tmp_path / "run/agent-evidence.json").read_text())
    assert (saved["status"], saved["task_passed"]) == ("failed", True)


def test_adopted_remote_closure_reports_the_remote_reason(mean_task, server, tmp_path, monkeypatch):
    # The dashboard cancels after verification, while the run is about to complete locally
    # with no reason of its own; the adopted closure must carry the dashboard's reason.
    original_verify = AgentRunner._verify

    def verify_then_dashboard_cancels(self, context):
        passed = original_verify(self, context)
        server.cancel(next(iter(server.runs)), "Stopped by reviewer")
        self.cancellation.cancel("live_api", "Stopped by reviewer", "cancelled")
        return passed

    monkeypatch.setattr(AgentRunner, "_verify", verify_then_dashboard_cancels)
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    assert (outcome.state, outcome.reason) == ("cancelled", "Stopped by reviewer")
    assert evidence(outcome)["reason"] == "Stopped by reviewer"


# A04 resource sampling --------------------------------------------------------------------

# Short enough that the helper's 0.05 s sampling fits the live sample budget with the GPU.
GPU_TEST_LIMITS = RunLimits(run_timeout_seconds=60)


def test_gpu_is_registered_and_sampled_with_the_run(mean_task, server, tmp_path):
    device = FakeGpu(utilization=(64, 20))
    outcome = make_runner(
        mean_task,
        server,
        ScriptedModel(SOLVE_MEAN),
        tmp_path,
        open_gpu=lambda: device,
        limits=GPU_TEST_LIMITS,
    ).run()
    run = server.only_run()
    gpu = [r for r in run.registration.resources if r.service_id == "nvidia-nvml"]
    assert [(r.resource_class, r.resource_id.startswith("gpu-")) for r in gpu] == [
        ("inference", True)
    ]
    samples = [r for r in run.records.values() if r["record_type"] == "resource_sample"]
    gpu_samples = [s for s in samples if s["resource_id"] == gpu[0].resource_id]
    assert gpu_samples and {s["clock_id"] for s in samples} == {outcome_clock(outcome)}
    utilization = [s for s in gpu_samples if s["metric"] == "gpu.nvml.utilization.gpu.v1"]
    assert {(s["availability"], s["value"]) for s in utilization} == {("measured", 64.0)}
    saved = evidence(outcome)
    sampling = saved["resource_sampling"]
    assert sampling["rounds_read"] * 10 == len(samples)
    assert sampling["resources"][1]["device"]["name"] == "Test GPU"
    assert saved["configuration"]["sampled_metrics"][5:] == [
        "gpu.nvml.utilization.gpu.v1",
        "gpu.nvml.utilization.memory.v1",
        "gpu.nvml.memory.used_bytes.v1",
        "gpu.nvml.power.usage_watts.v1",
        "gpu.nvml.clock.sm_mhz.v1",
    ]
    # The device is released once sampling has stopped.
    assert device.closed == 1


def outcome_clock(outcome):
    return evidence(outcome)["clock_id"]


def completed_run(mean_task, server, tmp_path):
    return make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()


def failed_run(mean_task, server, tmp_path):
    model = ScriptedModel([URLError("connection refused")])
    return make_runner(mean_task, server, model, tmp_path).run()


def cancelled_run(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN, block=threading.Event(), block_on=2)
    runner = make_runner(mean_task, server, model, tmp_path)
    return run_until_blocked(
        runner, model, lambda: runner.request_cancel("signal", "Cancelled by operator signal")
    )


@pytest.mark.parametrize(
    ("run", "state"),
    [(completed_run, "completed"), (failed_run, "failed"), (cancelled_run, "cancelled")],
)
def test_every_step_has_a_sample_at_or_after_its_finish(mean_task, server, tmp_path, run, state):
    outcome = run(mean_task, server, tmp_path)
    assert outcome.state == state
    finished = max(
        event.finished_tick_ns
        for event in server.only_run().steps.values()
        if event.finished_tick_ns is not None
    )
    entries = journal_entries(outcome)
    sample_lines = [
        index
        for index, entry in enumerate(entries)
        if entry["kind"] == "record" and entry["payload"]["record_type"] == "resource_sample"
    ]
    samples = [entries[index]["payload"] for index in sample_lines]
    assert max(sample["tick_ns"] for sample in samples) >= finished
    sampling = evidence(outcome)["resource_sampling"]
    final = sampling["final_round"]
    assert final["status"] == "taken"
    # The final round is read after every step's terminal event, on the run's own clock.
    assert min(tick["tick_ns"] for tick in final["ticks"]) >= finished
    assert {tick["clock_id"] for tick in final["ticks"]} == {outcome_clock(outcome)}
    assert {sample["availability"] for sample in samples} == {"unsupported"}
    assert len(samples) == 5 * sampling["rounds_read"]
    # ...and journaled before the run's close is recorded.
    (closure,) = [
        index
        for index, entry in enumerate(entries)
        if entry["kind"] == "run_change" and entry["payload"]["state"] == state
    ]
    assert max(sample_lines) < closure


def test_runs_without_a_gpu_opener_register_no_gpu(mean_task, server, tmp_path):
    outcome = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path).run()
    run = server.only_run()
    assert "nvidia-nvml" not in {r.service_id for r in run.registration.resources}
    saved = evidence(outcome)
    assert saved["configuration"]["sampled_metrics"] == [
        "cpu.psi.some.avg10.v1",
        "cpu.cgroup.throttled_usec.v1",
        "cpu.psi.some.total_usec.v1",
        "cpu.cgroup.usage_usec.v1",
        "cpu.cgroup.psi.some.total_usec.v1",
    ]
    index = saved["retrieval_index"]
    assert (index["method"], index["passages"] > 0, index["build_wall_seconds"] >= 0) == (
        "bm25-markdown-sections-v1",
        True,
        True,
    )


def test_gpu_sampling_changes_the_configuration_digest(mean_task, server, tmp_path):
    model = ScriptedModel(SOLVE_MEAN)
    settings = {"limits": GPU_TEST_LIMITS}
    with_gpu = make_runner(mean_task, server, model, tmp_path, open_gpu=FakeGpu, **settings)
    without_gpu = make_runner(mean_task, server, model, tmp_path, **settings)
    assert with_gpu._configuration().digest() != without_gpu._configuration().digest()


def test_sample_budget_counts_gpu_metrics(mean_task, server, tmp_path):
    # 900 s at 0.07 s is 12,857 rounds: 64,285 CPU records fit, 128,571 with the GPU do not.
    make_runner(
        mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path, sampling_interval_seconds=0.07
    )
    with pytest.raises(ValueError, match="sample budget"):
        make_runner(
            mean_task,
            server,
            ScriptedModel(SOLVE_MEAN),
            tmp_path,
            sampling_interval_seconds=0.07,
            open_gpu=FakeGpu,
        )


def test_model_calls_record_a_timing_breakdown(mean_task, server, tmp_path):
    # Durations far below any real request wall time, so the breakdown is consistent.
    reported = {
        "total_duration": 4,
        "load_duration": 1,
        "prompt_eval_duration": 1,
        "eval_duration": 1,
    }
    model = ScriptedModel([response | reported for response in SOLVE_MEAN])
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    calls = evidence(outcome)["model_calls"]
    assert len(calls) == len(SOLVE_MEAN)
    for call in calls:
        timing = call["timing"]
        assert timing["status"] == "reported"
        assert timing["client_wall_seconds"] == call["request_wall_seconds"]
        assert timing["observed_queue_seconds"] is None
        assert timing["observed_queue_availability"] == "unavailable"
        assert timing["server_unattributed_seconds"] == pytest.approx(1e-9)
        assert timing["client_outside_server_seconds"] > 0


def test_terminal_events_carry_the_timings_the_evidence_records(mean_task, server, tmp_path):
    """agent-runner-v8 (ADR 0024): each timed step's terminal event carries exactly what the
    shared evidence mapping gives for its evidence record, so a backfilled row matches."""
    reported = {
        "total_duration": 4,
        "load_duration": 1,
        "prompt_eval_count": 11,
        "prompt_eval_duration": 1,
        "eval_duration": 1,
    }
    model = ScriptedModel([response | reported for response in SOLVE_MEAN])
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    run, saved = server.only_run(), evidence(outcome)
    assert saved["configuration"]["runner_version"] == "agent-runner-v8"
    for call in saved["model_calls"]:
        timing = run.steps[call["step_id"]].model_call_timing
        assert timing == model_call_timing(call)
        assert (timing.prompt_tokens, timing.output_tokens) == (11, 7)
        assert timing.server_total_seconds == 4e-9
        assert timing.client_wall_seconds == call["request_wall_seconds"]
        assert timing.time_to_first_output_seconds is not None
    tools = {call["step_id"]: call for call in saved["tool_calls"]}
    search = run.steps["tool-1-search_docs"].retrieval_timing
    assert search == retrieval_timing(tools["tool-1-search_docs"]["evidence"])
    assert search.service_wall_seconds is not None
    tests = run.steps["tool-4-run_tests"].test_run_timing
    assert tests == project_test_run_timing(tools["tool-4-run_tests"]["evidence"])
    assert tests.subprocess_wall_seconds > 0 and tests.reported_test_seconds is not None
    verify = run.steps["verify-tests"].test_run_timing
    assert verify == project_test_run_timing(saved["verification"])
    for step_id in ("tool-2-read_file", "tool-3-apply_patch", "agent-run"):
        event = run.steps[step_id]
        assert (event.model_call_timing, event.test_run_timing, event.retrieval_timing) == (
            None,
            None,
            None,
        )


def test_a_failed_model_call_carries_only_the_runners_own_timing(mean_task, server, tmp_path):
    model = ScriptedModel([URLError("connection refused")])
    outcome = make_runner(mean_task, server, model, tmp_path).run()
    assert outcome.state == "failed"
    call = evidence(outcome)["model_calls"][0]
    timing = server.only_run().steps["model-call-1"].model_call_timing
    assert timing == model_call_timing(call)
    assert timing.client_wall_seconds == call["request_wall_seconds"]
    assert timing.server_total_seconds is None and timing.output_tokens is None


class UnreadableMetricsModel(ScriptedModel):
    """A model whose first reply's metrics cannot be read as a request timing (as a vLLM reply
    whose `metrics['vllm']` is not an object)."""

    def __init__(self, responses):
        super().__init__(responses)
        self.timings = 0

    def request_timing(self, metrics, client_wall_seconds):
        self.timings += 1
        if self.timings == 1:
            raise AttributeError("'str' object has no attribute 'get'")
        return super().request_timing(metrics, client_wall_seconds)


def test_a_model_call_whose_timing_cannot_be_built_still_completes(mean_task, server, tmp_path):
    """The request succeeded, so its step completes; the unreadable timing is noted in the
    evidence, never turned into a cancelled step or a failed run."""
    outcome = make_runner(mean_task, server, UnreadableMetricsModel(SOLVE_MEAN), tmp_path).run()
    assert outcome.state == "completed"
    first = evidence(outcome)["model_calls"][0]
    assert first["timing_error"].startswith("AttributeError")
    assert "timing" not in first
    event = server.only_run().steps[first["step_id"]]
    assert event.state == "completed"
    # The runner's own measurements still make the event's timing, as the evidence maps them.
    assert event.model_call_timing == model_call_timing(first)
    assert event.model_call_timing.client_wall_seconds == first["request_wall_seconds"]


def test_a_failed_test_run_tool_carries_its_measured_timing(mean_task, server, tmp_path):
    model = ScriptedModel([chat_response(tool_calls=[("run_tests", {})]), chat_response("Done.")])
    runner = make_runner(
        mean_task, server, model, tmp_path, limits=RunLimits(test_timeout_seconds=0.001)
    )
    outcome = runner.run()
    tool = evidence(outcome)["tool_calls"][0]
    event = server.only_run().steps["tool-1-run_tests"]
    assert (event.state, tool["status"]) == ("failed", "failed")
    assert event.test_run_timing == project_test_run_timing(tool["evidence"])
    assert event.test_run_timing.subprocess_wall_seconds is not None


def test_building_a_timing_does_not_lengthen_its_step(mean_task, server, tmp_path, monkeypatch):
    """The finish tick is taken before the timing is built, so the instrumentation added by
    agent-runner-v8 stays outside each step's execution window."""
    runner = make_runner(mean_task, server, ScriptedModel(SOLVE_MEAN), tmp_path)
    built: dict[str, list[int]] = {"model": [], "tool": [], "verify": []}

    def recorded(kind, build):
        def build_late(record, *args):
            built[kind].append(runner.clock.tick())
            return build(record, *args)

        return build_late

    monkeypatch.setattr(runner_module, "model_call_timing", recorded("model", model_call_timing))
    monkeypatch.setattr(runner_module, "tool_timing", recorded("tool", runner_module.tool_timing))
    monkeypatch.setattr(
        runner_module, "project_test_run_timing", recorded("verify", project_test_run_timing)
    )
    outcome = runner.run()
    assert outcome.state == "completed"
    steps = server.only_run().steps
    model_steps = sorted(
        (event for event in steps.values() if event.step_type == "model_call"),
        key=lambda event: event.finished_tick_ns,
    )
    tool_steps = sorted(
        (event for step_id, event in steps.items() if step_id.startswith("tool-")),
        key=lambda event: event.finished_tick_ns,
    )
    assert len(built["model"]) == len(model_steps) > 0
    assert len(built["tool"]) == len(tool_steps) > 0
    # Verification builds its timing directly; run_tests builds it through tool_timing too.
    assert len(built["verify"]) >= 1
    for event, tick in zip(model_steps, built["model"], strict=True):
        assert event.finished_tick_ns <= tick
    for event, tick in zip(tool_steps, built["tool"], strict=True):
        assert event.finished_tick_ns <= tick
    assert steps["verify-tests"].finished_tick_ns <= built["verify"][-1]
