import json
from dataclasses import replace
from urllib.error import URLError

import pytest
from agentwatch_agent import overhead as overhead_module
from agentwatch_agent.config import RUNNER_VERSION
from agentwatch_agent.overhead import (
    PROTOCOL,
    STEP_TIMINGS_PROTOCOL,
    OverheadCancelled,
    OverheadFailed,
    measure_overhead,
    protocol_digest,
)
from agentwatch_agent.sampling_limits import INTERVAL_FIELDS, judge_sampling
from agentwatch_agent.session import CancellationState
from agentwatch_agent.stats import summarize
from agentwatch_agent.steps import StepRecorder


def test_overhead_alternates_conditions_and_delivers_instrumented_steps(
    mean_task, server, tmp_path
):
    report = measure_overhead(
        mean_task,
        "return-none-for-empty",
        server,
        tmp_path,
        repetitions=2,
        warmup=1,
        sampling_interval_seconds=0.01,
        proc=tmp_path / "no-procfs",
    )
    walls = report["workload_wall_seconds"]
    assert walls["uninstrumented"]["count"] == walls["instrumented"]["count"] == 2
    assert report["protocol"] == PROTOCOL and report["protocol"]["threshold"] is None
    assert report["live_run_state"] == "completed"
    assert report["delivery"]["complete"]
    run = server.only_run()
    assert sorted(run.steps) == ["overhead-1", "overhead-3"]
    assert report["sampling"]["rounds"] >= 2
    # Each instrumented repetition's sampler took its final round when it stopped.
    assert report["sampling"]["final_rounds"] == 2
    assert report["workspace_removed"]
    json.dumps(report)


def test_every_repetition_is_recorded_in_alternating_order(mean_task, server, tmp_path):
    """Paired analysis needs each repetition's wall time, not only the summaries."""
    report = measure(mean_task, server, tmp_path)
    measurements = report["measurements"]
    assert [m["index"] for m in measurements] == [0, 1, 2, 3]
    assert [m["condition"] for m in measurements] == [
        "uninstrumented",
        "instrumented",
        "uninstrumented",
        "instrumented",
    ]
    for condition in ("uninstrumented", "instrumented"):
        walls = [m["wall_seconds"] for m in measurements if m["condition"] == condition]
        assert summarize(walls) == report["workload_wall_seconds"][condition]


def test_unknown_patch_is_rejected_before_any_run(mean_task, server, tmp_path):
    with pytest.raises(ValueError, match="no patch"):
        measure_overhead(mean_task, "nope", server, tmp_path)
    assert server.runs == {}


def test_summary_statistics():
    assert summarize([3.0, 1.0, 2.0, 4.0]) == {
        "count": 4,
        "median": 2.5,
        "p90": 4.0,
        "min": 1.0,
        "max": 4.0,
    }


# Review regressions (PR #27) --------------------------------------------------------------


def measure(mean_task, server, tmp_path, **overrides):
    settings = {
        "repetitions": 2,
        "warmup": 0,
        "sampling_interval_seconds": 0.01,
        "proc": tmp_path / "no-procfs",
    } | overrides
    return measure_overhead(mean_task, "return-none-for-empty", server, tmp_path, **settings)


def test_overhead_runs_keep_the_tasks_own_identity(mean_task, server, tmp_path):
    measure(mean_task, server, tmp_path)
    assert server.only_run().registration.task_id == mean_task.task_id


def test_availability_is_counted_across_every_repetition(mean_task, server, tmp_path):
    report = measure(mean_task, server, tmp_path, repetitions=3)
    counts = report["sampling"]["availability_counts"]["cpu.psi.some.avg10.v1"]
    assert counts == {"unsupported": report["sampling"]["rounds"]}
    assert report["sampling"]["rounds"] >= 3


def test_failed_workload_closes_the_overhead_run_as_failed(
    mean_task, server, tmp_path, monkeypatch
):
    real = overhead_module.run_project_tests
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(True)
        result = real(*args, **kwargs)
        return replace(result, outcome="failed") if len(calls) == 2 else result

    monkeypatch.setattr(overhead_module, "run_project_tests", fail_second)
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path)
    assert isinstance(failure.value.__cause__, RuntimeError)
    assert failure.value.closure == "closed"
    run = server.only_run()
    assert (run.state, run.reason) == ("failed", "Overhead measurement failed (RuntimeError)")
    failed = run.steps["overhead-1"]
    assert failed.state == "failed"
    # The step ended before its sampler stopped, so the final round follows its finish.
    entries = [json.loads(line) for line in failure.value.journal.read_text().splitlines()]
    sample_ticks = [
        entry["payload"]["tick_ns"]
        for entry in entries
        if entry["kind"] == "record" and entry["payload"]["record_type"] == "resource_sample"
    ]
    assert max(sample_ticks) >= failed.finished_tick_ns


def test_dead_flusher_ends_the_measurement_instead_of_understating_it(
    mean_task, server, tmp_path, monkeypatch
):
    # Flush often enough to run during a repetition, so the background flusher really dies.
    monkeypatch.setattr(overhead_module, "FLUSH_INTERVAL_SECONDS", 0.001)
    # A non-retryable delivery error kills the background flusher.
    original_ingest = server.ingest
    state = {"ingests": 0}

    def ingest(run_id, batch):
        state["ingests"] += 1
        if state["ingests"] == 1:
            raise ValueError("response violated the contract")
        return original_ingest(run_id, batch)

    server.ingest = ingest
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path)
    assert isinstance(failure.value.__cause__, ValueError)
    assert state["ingests"] >= 2, "the flusher must have died before the closing flush"
    assert server.only_run().state == "failed"


def test_refused_completion_closes_the_overhead_run_as_failed(mean_task, server, tmp_path):
    server.refuse_completion = True
    report = measure(mean_task, server, tmp_path)
    assert report["live_run_state"] == "failed_completion_refused"
    assert report["delivery"] == report["delivery"] | {
        "complete": False,
        "resend_needed": False,
        "completion_refused": True,
    }
    assert server.only_run().state == "failed"


def test_overhead_runs_use_their_own_service_identity(mean_task, server, tmp_path):
    measure(mean_task, server, tmp_path)
    services = {r.service_id for r in server.only_run().registration.resources}
    assert services == {"agentwatch-agent-overhead"}
    assert "agent-run" not in server.only_run().steps


def test_closing_flush_errors_fail_the_measurement_instead_of_being_swallowed(
    mean_task, server, tmp_path
):
    original_ingest = server.ingest
    state = {"ingests": 0}

    def ingest(run_id, batch):
        state["ingests"] += 1
        if state["ingests"] == 1:  # the closing flush: background flushes do not run
            raise ValueError("response violated the contract")
        return original_ingest(run_id, batch)

    server.ingest = ingest
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path)
    assert isinstance(failure.value.__cause__, ValueError)
    assert server.only_run().state == "failed"


def test_operator_cancellation_closes_the_overhead_run_as_cancelled(
    mean_task, server, tmp_path, monkeypatch
):
    cancel = CancellationState()
    real = overhead_module.run_project_tests

    def cancel_during_second(*args, **kwargs):
        result = real(*args, **kwargs)
        cancel.cancel_from_signal("signal", "Cancelled by operator signal SIGTERM")
        return result

    monkeypatch.setattr(overhead_module, "run_project_tests", cancel_during_second)
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path, cancel=cancel)
    assert isinstance(failure.value.__cause__, OverheadCancelled)
    run = server.only_run()
    assert (run.state, run.reason) == ("cancelled", "Cancelled by operator signal SIGTERM")
    assert all(step.state in {"completed", "cancelled"} for step in run.steps.values())


def test_transient_failure_on_completion_keeps_the_measurement(mean_task, server, tmp_path):
    original = server.change_state

    def completion_times_out(run_id, change):
        if change.state == "completed":
            raise URLError("timed out")
        return original(run_id, change)

    server.change_state = completion_times_out
    report = measure(mean_task, server, tmp_path)
    assert report["live_run_state"] == "completed_locally_undelivered"
    assert report["delivery"]["resend_needed"] is True
    assert report["workload_wall_seconds"]["instrumented"]["count"] == 2


def test_each_samplers_intervals_and_the_coverage_verdict_are_saved(mean_task, server, tmp_path):
    report = measure(mean_task, server, tmp_path)
    sampling = report["sampling_coverage"]
    # One sampler per instrumented repetition, saved so the verdict can be recomputed.
    assert len(sampling["samplers"]) == 2
    assert set(sampling["samplers"][0]) == set(INTERVAL_FIELDS)
    assert sampling["limits"] == judge_sampling(sampling["samplers"], 0.01)


def sample_ticks(journal_path):
    entries = [json.loads(line) for line in journal_path.read_text().splitlines()]
    return [
        entry["payload"]["tick_ns"]
        for entry in entries
        if entry["kind"] == "record" and entry["payload"]["record_type"] == "resource_sample"
    ]


def test_a_cancelled_repetition_stays_cancelled_when_its_step_cannot_be_ended(
    mean_task, server, tmp_path, monkeypatch
):
    cancel = CancellationState()
    real = overhead_module.run_project_tests

    calls = []

    def cancel_during_instrumented(*args, **kwargs):
        # The second call is the first instrumented repetition (no warm-up).
        calls.append(True)
        result = real(*args, **kwargs)
        if len(calls) == 2:
            cancel.cancel_from_signal("signal", "Cancelled by operator signal SIGTERM")
        return result

    class JournalFailsOnCancel(overhead_module.LiveDelivery):
        def emit(self, record):
            if getattr(record, "state", None) == "cancelled":
                raise OSError("journal disk full")
            super().emit(record)

    monkeypatch.setattr(overhead_module, "run_project_tests", cancel_during_instrumented)
    monkeypatch.setattr(overhead_module, "LiveDelivery", JournalFailsOnCancel)
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path, cancel=cancel, repetitions=1)
    cause = failure.value.__cause__
    # The secondary failure is attached to the cancellation, never put in its place.
    assert isinstance(cause, OverheadCancelled)
    assert str(failure.value) == "Cancelled by operator signal SIGTERM"
    notes = [note for note in cause.__notes__ if "could not be ended" in note]
    assert len(notes) == 1 and "journal disk full" in notes[0]


@pytest.mark.parametrize("failing", ["start", "complete"])
def test_a_step_that_fails_to_start_or_complete_ends_before_the_final_round(
    mean_task, server, tmp_path, monkeypatch, failing
):
    class Recorder(StepRecorder):
        def start(self, step):
            if failing == "start":
                raise RuntimeError("start failed")
            super().start(step)

        def complete(self, step, **kwargs):
            if failing == "complete":
                raise RuntimeError("complete failed")
            super().complete(step, **kwargs)

    monkeypatch.setattr(overhead_module, "StepRecorder", Recorder)
    with pytest.raises(OverheadFailed) as failure:
        measure(mean_task, server, tmp_path, repetitions=1)
    assert isinstance(failure.value.__cause__, RuntimeError)
    step = server.only_run().steps["overhead-1"]
    assert (step.state, step.reason) == ("failed", "Overhead measurement failed (RuntimeError)")
    # Ended inside the sampler's lifetime, so the sampler's final round follows it.
    assert max(sample_ticks(failure.value.journal)) >= step.finished_tick_ns


# agent-overhead-v3: agent-runner-v8's terminal-event step timings (ADR 0024) ---------------


def test_protocol_v3_ends_instrumented_steps_with_the_test_run_timing(mean_task, server, tmp_path):
    report = measure(mean_task, server, tmp_path, warmup=1, step_timings=True)
    assert report["protocol"] == STEP_TIMINGS_PROTOCOL
    assert report["protocol"]["version"] == "agent-overhead-v3"
    assert report["runner_version"] == RUNNER_VERSION == "agent-runner-v8"
    run = server.only_run()
    # Only instrumented repetitions record a step; each terminal event carries the timing the
    # runner's mapping builds, and the test run's CPU time, as a run's run_tests step does.
    assert sorted(run.steps) == ["overhead-1", "overhead-3"]
    for step in run.steps.values():
        assert step.state == "completed"
        assert step.test_run_timing is not None
        assert step.test_run_timing.subprocess_wall_seconds > 0
        # The fixture suite is unittest, so its own elapsed time is parsed from the output.
        assert step.test_run_timing.reported_test_seconds is not None
        assert step.cpu_scope == "process_and_children" and step.cpu_seconds is not None
    assert report["step_timings"] == {
        "steps": 2,
        "terminal_events": 2,
        "with_timing": {"model_call_timing": 0, "test_run_timing": 2, "retrieval_timing": 0},
        "reported_values": {
            "model_call_timing": {},
            "test_run_timing": {"subprocess_wall_seconds": 2, "reported_test_seconds": 2},
            "retrieval_timing": {},
        },
    }
    assert report["delivery"]["complete"]
    json.dumps(report)


def test_protocol_v3_times_the_step_through_its_terminal_event(mean_task, server, tmp_path):
    report = measure(mean_task, server, tmp_path, step_timings=True)
    steps = server.only_run().steps
    for measurement in report["measurements"]:
        # Each timed wall holds its test subprocess.
        assert measurement["wall_seconds"] >= measurement["test_wall_seconds"] > 0
        if measurement["condition"] == "instrumented":
            step = steps[f"overhead-{measurement['index']}"]
            window = (step.finished_tick_ns - step.started_tick_ns) / 1e9
            # The timed wall holds the step's whole execution window, and more: the timing is
            # built and the terminal event recorded after the finish tick, as in a run.
            assert measurement["wall_seconds"] > window
            assert step.test_run_timing.subprocess_wall_seconds == pytest.approx(
                measurement["test_wall_seconds"]
            )
    for condition in ("uninstrumented", "instrumented"):
        walls = [
            m["test_wall_seconds"] for m in report["measurements"] if m["condition"] == condition
        ]
        assert report["test_wall_seconds"][condition] == summarize(walls)
    assert any("terminal event was recorded" in text for text in report["limitations"])


def test_protocol_v1_carries_no_step_timing(mean_task, server, tmp_path):
    report = measure(mean_task, server, tmp_path)
    assert report["protocol"] == PROTOCOL and report["protocol"]["version"] == "agent-overhead-v1"
    assert report["step_timings"] is None
    for step in server.only_run().steps.values():
        assert step.test_run_timing is None and step.cpu_seconds is None
    # v1 times the test subprocess itself.
    assert all(m["wall_seconds"] == m["test_wall_seconds"] for m in report["measurements"])


def test_the_two_protocols_register_different_configuration_digests(mean_task):
    v1 = protocol_digest(mean_task, 0.25)
    assert v1 == protocol_digest(mean_task, 0.25, PROTOCOL)
    assert v1 != protocol_digest(mean_task, 0.25, STEP_TIMINGS_PROTOCOL)


def test_a_failed_v3_repetition_ends_its_step_failed_without_a_timing(
    mean_task, server, tmp_path, monkeypatch
):
    real = overhead_module.run_project_tests
    calls = []

    def fail_second(*args, **kwargs):
        calls.append(True)
        result = real(*args, **kwargs)
        return replace(result, outcome="failed") if len(calls) == 2 else result

    monkeypatch.setattr(overhead_module, "run_project_tests", fail_second)
    with pytest.raises(OverheadFailed):
        measure(mean_task, server, tmp_path, step_timings=True)
    step = server.only_run().steps["overhead-1"]
    # The measurement's failure is not a test run the runner would time.
    assert step.state == "failed" and step.test_run_timing is None
