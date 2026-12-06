"""The agent's model-call readings are the brackets step-features-v3 reads (ADR 0022).

The runner (`services/agent`) records the model server cgroup's PSI totals at each model call's
edges, and `packages/features` turns them into step-features-v3 inputs; neither imports the
other. This test runs the agent with its test doubles and a fake cgroup reader, reads the
journal back through the dataset pipeline's strict journal reader and computes v3 rows from it.
"""

import threading

import pytest
from agent_test_doubles import SOLVE_MEAN, FakeLiveServer
from agentwatch_agent import model_server_cgroup
from agentwatch_agent.config import RunLimits
from agentwatch_agent.delivery import RetryPolicy
from agentwatch_agent.model_server_cgroup import ModelServerCgroupSettings, PressureReading
from agentwatch_agent.runner import AgentRunner
from agentwatch_agent.tasks import load_task
from agentwatch_data.replay_journal import read_journal
from agentwatch_features import (
    FEATURE_NAMES_V2,
    compute_feature_rows_v2,
    compute_feature_rows_v3,
    live_v3,
)
from test_model_server_cgroup import PublishedModel, docker_runner


class GrowingReader:
    """Totals grow by 2,000 us (some) and 500 us (full) per request: synthetic, not evidence."""

    def __init__(self):
        self.requests = 0
        self.lock = threading.Lock()

    def __call__(self, url, container_id, timeout):
        with self.lock:
            self.requests += 1
            return PressureReading(7, 2_000.0 * self.requests, 500.0 * self.requests)


def recorded_run(tmp_path, settings):
    runner = AgentRunner(
        task=load_task("fix-mean-empty"),
        model=PublishedModel(SOLVE_MEAN),
        transport=FakeLiveServer(),
        output_dir=tmp_path / "run",
        limits=RunLimits(run_timeout_seconds=60),
        sampling_interval_seconds=0.05,
        flush_interval_seconds=0.05,
        retry=RetryPolicy(attempts=1, initial_backoff_seconds=0, max_backoff_seconds=0),
        proc=tmp_path / "no-procfs",
        model_server_cgroup=settings,
        docker_run=docker_runner()[0],
        fetch_cgroup_pressure=GrowingReader(),
    )
    outcome = runner.run()
    assert outcome.state == "completed"
    return read_journal(outcome.journal_path)


def test_every_model_call_gets_v3_model_server_inputs_and_nothing_else_does(tmp_path):
    settings = ModelServerCgroupSettings("http://127.0.0.1:18090", "agentwatch-ollama-1")
    journal = recorded_run(tmp_path, settings)
    result = compute_feature_rows_v3(journal.events, journal.samples, 0.05)
    assert result.invalid_step_ids == [] and result.open_bracket_step_ids == []
    calls = [row for row in result.rows if row.step_type == "model_call"]
    others = [row for row in result.rows if row.step_type != "model_call"]
    assert len(calls) == 5 and others
    for row in calls:
        some = row.features.model_server_psi_stall_fraction
        full = row.features.model_server_psi_full_stall_fraction
        # One request between the call's two reads: each gain over the same span in us.
        span_us = 2_000.0 / some
        assert 500.0 / full == pytest.approx(span_us)
        # Two readings per metric, then the two reads' durations.
        assert len(row.model_server_sample_ids) == 6
        # The bracket spans the call plus the reads around it.
        assert span_us >= row.timings.execution_seconds * 1e6
    for row in others:
        assert row.features.model_server_psi_stall_fraction is None
        assert row.features.model_server_psi_full_stall_fraction is None
    v2 = compute_feature_rows_v2(journal.events, journal.samples, 0.05).rows
    assert [row.features.model_dump() for row in v2] == [
        {name: getattr(row.features, name) for name in FEATURE_NAMES_V2} for row in result.rows
    ]


def test_a_run_without_a_reader_still_gets_v3_rows_with_missing_inputs(tmp_path):
    journal = recorded_run(tmp_path, None)
    rows = compute_feature_rows_v3(journal.events, journal.samples, 0.05).rows
    assert rows and all(row.model_server_sample_ids == [] for row in rows)
    assert {row.features.model_server_psi_stall_fraction for row in rows} == {None}


def test_the_runner_and_the_features_declare_the_same_bounds_and_metrics():
    # Neither package imports the other, so the declared values are compared here.
    assert model_server_cgroup.MAX_READ_SHARE_OF_SPAN == live_v3.MAX_READ_SHARE_OF_SPAN == 0.10
    assert model_server_cgroup.STALL_FRACTION_TOLERANCE == live_v3.STALL_FRACTION_TOLERANCE
    assert live_v3.STALL_FRACTION_TOLERANCE == 0.05
    counters = tuple(name for name, _unit in model_server_cgroup.MODEL_CALL_COUNTER_METRICS)
    assert counters == live_v3.SERVER_METRICS
    assert model_server_cgroup.READ_SECONDS_METRIC[0] == live_v3.SERVER_READ_SECONDS_METRIC
