"""Counting the terminal step events that carry agent-runner-v8's timings (synthetic events)."""

from uuid import uuid4

import pytest
from agentwatch_agent.clock import MonotonicClock
from agentwatch_agent.step_timing_counts import StepTimingCounter
from agentwatch_agent.steps import StepRecorder, new_trace_id
from agentwatch_sdk.live import ProjectTestRunTiming


def recorder(emit):
    return StepRecorder(
        run_id=uuid4(), task_id="task", trace_id=new_trace_id(), clock=MonotonicClock(), emit=emit
    )


def test_only_terminal_events_with_a_timing_are_counted():
    sent = []
    counter = StepTimingCounter(sent.append)
    steps = recorder(counter)
    timed, plain = (steps.submit(name, "tool", parent=None, resource=None) for name in "ab")
    for step in (timed, plain):
        steps.start(step)
    steps.complete(
        timed, timing=ProjectTestRunTiming(subprocess_wall_seconds=0.05, reported_test_seconds=None)
    )
    steps.complete(plain)
    assert len(sent) == 6  # every event is forwarded
    assert counter.counts() == {
        "terminal_events": 2,
        "with_timing": {"model_call_timing": 0, "test_run_timing": 1, "retrieval_timing": 0},
        "reported_values": {
            "model_call_timing": {},
            "test_run_timing": {"subprocess_wall_seconds": 1, "reported_test_seconds": 0},
            "retrieval_timing": {},
        },
    }
    assert counter.finished_tick_ns("a") == sent[4].finished_tick_ns
    assert counter.finished_tick_ns("missing") is None


def test_a_refused_event_is_not_counted():
    def refuse(event):
        if event.state == "completed":
            raise RuntimeError("refused")

    counter = StepTimingCounter(refuse)
    steps = recorder(counter)
    step = steps.submit("a", "tool", parent=None, resource=None)
    steps.start(step)
    with pytest.raises(RuntimeError):
        steps.complete(
            step,
            timing=ProjectTestRunTiming(subprocess_wall_seconds=0.05, reported_test_seconds=0.01),
        )
    assert counter.counts()["terminal_events"] == 0
    assert counter.counts()["with_timing"]["test_run_timing"] == 0
