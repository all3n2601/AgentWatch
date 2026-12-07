"""The runner's carried step timings, the dataset backfill and the worker's live rows agree
(ADR 0024, ADR 0025).

The runner (`services/agent`, agent-runner-v8) sends each timed step's timing on its terminal
event; the dataset builder backfills the same objects into older journals from
`agent-evidence.json` (`agentwatch_data.timing_backfill`); the worker computes live
step-features-v5 rows from what it stored. None of them imports another's code for this, so this
test runs the agent with its test doubles (a scripted model and a fake GPU, both synthetic, never
evidence) and checks that:

- stripping the timings from the journal and backfilling them from the run's evidence gives the
  journal's own v5 rows, through the dataset pipeline's code path;
- the worker, fed the same records, computes the same v5 rows and the same model inputs as the
  release rows the dataset builder writes from the journal.
"""

import json
import math
import os
from pathlib import Path
from uuid import UUID, uuid4

import psycopg
import pytest
from agent_test_doubles import SOLVE_MEAN, FakeGpu, FakeLiveServer, ScriptedModel
from agentwatch_agent.config import RunLimits
from agentwatch_agent.delivery import RetryPolicy
from agentwatch_agent.runner import AgentRunner
from agentwatch_agent.tasks import load_task
from agentwatch_attribution.inputs import MODEL_INPUTS_V5, feature_matrix
from agentwatch_data.replay_journal import read_journal
from agentwatch_data.replay_rows import feature_values, timed_feature_rows
from agentwatch_data.timing_backfill import backfill
from agentwatch_features import compute_feature_rows_v5
from agentwatch_sdk.live import TIMING_STEP_TYPES, StepEvent
from agentwatch_worker.app import app
from agentwatch_worker.attribution import NOT_LIVE_INPUTS, model_input_row
from agentwatch_worker.live_features import live_feature_rows
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

SAMPLING_INTERVAL_SECONDS = 0.05
BATCH_RECORDS = 256  # LiveBatch's bound
# Invented Ollama-style server metrics the scripted model reports with every response.
REPORTED_METRICS = {
    "total_duration": 40_000_000,
    "load_duration": 1_000_000,
    "prompt_eval_count": 120,
    "prompt_eval_duration": 8_000_000,
    "eval_count": 30,
    "eval_duration": 24_000_000,
}
V5 = "step-features-v5"
RUNNER_V7 = "agent-runner-v7"  # a runner before the timings (ADR 0024)


@pytest.fixture(scope="module")
def recorded(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, dict]:
    """One agent-runner-v8 run of fix-mean-empty: its journal path and its evidence."""
    tmp_path = tmp_path_factory.mktemp("timed-run")
    runner = AgentRunner(
        task=load_task("fix-mean-empty"),
        model=ScriptedModel([response | REPORTED_METRICS for response in SOLVE_MEAN]),
        transport=FakeLiveServer(),
        output_dir=tmp_path / "run",
        limits=RunLimits(run_timeout_seconds=60),
        sampling_interval_seconds=SAMPLING_INTERVAL_SECONDS,
        flush_interval_seconds=0.05,
        retry=RetryPolicy(attempts=1, initial_backoff_seconds=0, max_backoff_seconds=0),
        proc=tmp_path / "no-procfs",
        open_gpu=lambda: FakeGpu(utilization=(40, 20)),
    )
    outcome = runner.run()
    assert outcome.state == "completed"
    evidence = json.loads(Path(outcome.evidence_path).read_text())
    assert evidence["configuration"]["runner_version"] == "agent-runner-v8"
    return Path(outcome.journal_path), evidence


def without_timings(events: tuple[StepEvent, ...]) -> list[StepEvent]:
    """The events as a runner before agent-runner-v8 sent them."""
    stripped = []
    for event in events:
        payload = event.model_dump(mode="json")
        for field in TIMING_STEP_TYPES:
            payload.pop(field, None)
        stripped.append(StepEvent.model_validate(payload))
    return stripped


def test_backfilled_timings_give_the_carried_journals_v5_rows(recorded):
    journal_path, evidence = recorded
    journal = read_journal(journal_path)
    timed = sum(
        getattr(event, field) is not None for event in journal.events for field in TIMING_STEP_TYPES
    )
    # Five model calls, a retrieval, the run_tests call and the runner's verification.
    assert timed == 8

    carried = compute_feature_rows_v5(journal.events, journal.samples, SAMPLING_INTERVAL_SECONDS)
    stripped = without_timings(journal.events)
    # The same evidence as an earlier runner wrote it: the runner version decides the backfill.
    earlier = evidence | {
        "configuration": evidence["configuration"] | {"runner_version": RUNNER_V7}
    }
    filled = backfill(stripped, earlier)
    assert (filled.carried, filled.filled_events, filled.invalid_step_ids) == (
        False,
        timed,
        frozenset(),
    )
    assert list(filled.events) == list(journal.events)
    # Through the dataset builder's own path, the backfilled journal gives the same rows.
    backfilled, _ = timed_feature_rows(
        tuple(stripped), journal.samples, SAMPLING_INTERVAL_SECONDS, earlier
    )
    assert backfilled.rows == carried.rows
    assert backfilled.invalid_step_ids == carried.invalid_step_ids == []
    # An agent-runner-v8 journal is used as recorded, with or without timings.
    assert backfill(journal.events, evidence).carried is True
    assert backfill(stripped, evidence).events == tuple(stripped)
    assert backfill(stripped, evidence).filled_events == 0
    # Timings on a journal whose evidence names an earlier runner contradict it.
    with pytest.raises(ValueError, match="carries step timings"):
        backfill(journal.events, earlier)
    model_calls = [row for row in carried.rows if row.step_type == "model_call"]
    assert model_calls and all(row.features.model_output_tokens == 30 for row in model_calls)
    assert any(row.features.gpu_utilization_mean_percent is not None for row in carried.rows)


def as_earlier_runner(evidence: dict) -> dict:
    return evidence | {"configuration": evidence["configuration"] | {"runner_version": RUNNER_V7}}


def test_a_cancelled_step_gets_no_backfilled_timing(recorded):
    """agent-runner-v8 sends no timing on a cancelled step, even when its evidence recorded a
    partial request, so the backfill fills only completed and failed events."""
    journal_path, evidence = recorded
    journal = read_journal(journal_path)
    stripped = without_timings(journal.events)
    call = evidence["model_calls"][0]
    cancelled = []
    for event in stripped:
        if event.step_id == call["step_id"] and event.state == "completed":
            payload = event.model_dump(mode="json") | {"state": "cancelled", "reason": "stopped"}
            event = StepEvent.model_validate(payload | {"cpu_seconds": None, "cpu_scope": None})
        cancelled.append(event)
    filled = backfill(cancelled, as_earlier_runner(evidence))
    (terminal,) = [
        e for e in filled.events if e.step_id == call["step_id"] and e.state == "cancelled"
    ]
    assert terminal.model_call_timing is None
    assert filled.filled_events == 7 and filled.invalid_step_ids == frozenset()


def test_a_request_tick_from_another_clock_is_not_backfilled(recorded):
    """A model call's request tick is kept only when its stream timing names the event's clock;
    the call's other timings are still filled."""
    journal_path, evidence = recorded
    stripped = without_timings(read_journal(journal_path).events)
    calls = [dict(call) for call in evidence["model_calls"]]
    calls[0]["stream_timing"] = calls[0]["stream_timing"] | {"clock_id": "another-clock"}
    filled = backfill(stripped, as_earlier_runner(evidence) | {"model_calls": calls})
    timings = {
        e.step_id: e.model_call_timing for e in filled.events if e.model_call_timing is not None
    }
    other = timings[calls[0]["step_id"]]
    assert other.request_tick_ns is None
    assert other.client_wall_seconds == calls[0]["request_wall_seconds"]
    assert all(timings[call["step_id"]].request_tick_ns is not None for call in calls[1:])


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    """A worker on its own PostgreSQL schema, as the worker's API tests use."""
    dsn = os.environ.get("AGENTWATCH_TEST_DATABASE_URL")
    if not dsn:
        pytest.skip("Set AGENTWATCH_TEST_DATABASE_URL for isolated PostgreSQL API tests")
    monkeypatch.setenv("AGENTWATCH_AUTH_MODE", "open")
    monkeypatch.delenv("AGENTWATCH_SERVICE_TOKEN", raising=False)
    schema = "aw_test_" + uuid4().hex
    with psycopg.connect(dsn, autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
    monkeypatch.setenv("DATABASE_URL", make_conninfo(dsn, options=f"-csearch_path={schema}"))
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        with psycopg.connect(dsn, autocommit=True) as conn:
            conn.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))


def ingest(client: TestClient, journal_path: Path) -> UUID:
    """Register the journal's run with the worker and post its records; the run stays open."""
    lines = [json.loads(line) for line in journal_path.read_text().splitlines()]
    [registration] = [line["payload"] for line in lines if line["kind"] == "registration"]
    response = client.post("/v1/live/runs", json=registration | {"request_id": str(uuid4())})
    assert response.status_code == 201, response.text
    run_id = response.json()["run_id"]
    records = [line["payload"] | {"run_id": run_id} for line in lines if line["kind"] == "record"]
    for start in range(0, len(records), BATCH_RECORDS):
        batch = {"records": records[start : start + BATCH_RECORDS]}
        response = client.post(f"/v1/live/runs/{run_id}/records", json=batch)
        assert response.status_code == 200, response.text
    return UUID(run_id)


def model_inputs(values: dict[str, object]) -> list[float]:
    [row] = feature_matrix([values], MODEL_INPUTS_V5).tolist()
    return row


def same(left: list[float], right: list[float]) -> bool:
    return all(
        (math.isnan(a) and math.isnan(b)) or a == b for a, b in zip(left, right, strict=True)
    )


def test_the_worker_computes_the_release_rows_v5_inputs(client, recorded):
    journal_path, evidence = recorded
    run_id = ingest(client, journal_path)
    live = live_feature_rows(
        client.app.state.store, run_id, SAMPLING_INTERVAL_SECONDS, feature_version=V5
    )
    journal = read_journal(journal_path)
    offline, _ = timed_feature_rows(
        journal.events, journal.samples, SAMPLING_INTERVAL_SECONDS, evidence
    )

    assert [row.step_id for row in live.rows] == [row.step_id for row in offline.rows]
    assert live.open_bracket_step_ids == offline.open_bracket_step_ids
    for live_row, offline_row in zip(live.rows, offline.rows, strict=True):
        assert live_row.features == offline_row.features, live_row.step_id
        assert live_row.context_sample_ids == offline_row.context_sample_ids
        assert live_row.history_step_count == offline_row.history_step_count
        assert live_row.history_sha256 == offline_row.history_sha256
        # The model sees the same inputs, missing ones as NaN, whichever side built them.
        release_values = feature_values(offline_row) | dict.fromkeys(NOT_LIVE_INPUTS)
        assert same(model_inputs(model_input_row(live_row)), model_inputs(release_values))
